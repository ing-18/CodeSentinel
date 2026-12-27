"""Directed State-Machine Agent (`Plan -> Retrieve -> Patch -> Verify`) with Checkpointing & Self-Healing."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from typing import Callable, Dict, List, Optional

from codesentinel.ast_engine.analyzer import ASTWorkspaceIndex
from codesentinel.mcp_server.server import CodeSentinelMCPServer
from codesentinel.sandbox.runner import IsolatedSandboxRunner, SandboxResult


@dataclass
class AgentState:
    task_id: str
    diff_text: str
    stage: str = "INIT"
    touched_symbols: List[dict] = field(default_factory=list)
    upstream_callers: List[dict] = field(default_factory=list)
    diagnostics: List[dict] = field(default_factory=list)
    lazy_context_chars: int = 0
    full_repo_chars: int = 0
    attempt: int = 0
    max_attempts: int = 3
    last_error_trace: str = ""
    verified: bool = False
    history: List[str] = field(default_factory=list)


PatchGeneratorFn = Callable[[AgentState, Dict[str, str]], Dict[str, str]]


class CodeSentinelOrchestrator:
    """
    Stateful multi-stage code review & self-healing repair workflow:
      1. PLAN: Parse unified Git diff via MCP `analyze_diff_impact` & static AST diagnostics.
      2. RETRIEVE: Lazily fetch only touched symbols + cross-file callers via MCP `trace_symbol_callers`
         (avoiding full-repository context overflow).
      3. PATCH: Invoke pluggable LLM / rule repair generator with lazy AST context + prior failure traceback.
      4. VERIFY: Execute unit tests inside `IsolatedSandboxRunner`; loop back to PATCH up to `max_attempts`
         on test failure or terminate early on security block / pass.
    """

    def __init__(
        self,
        workspace_files: Dict[str, str],
        sandbox: Optional[IsolatedSandboxRunner] = None,
        checkpoint_dir: Optional[str] = None,
    ) -> None:
        self.workspace_files = dict(workspace_files)
        self.index = ASTWorkspaceIndex()
        self.index.index_files(self.workspace_files)
        self.mcp = CodeSentinelMCPServer(self.index)
        self.sandbox = sandbox or IsolatedSandboxRunner(prefer_docker=False)
        self.checkpoint_dir = checkpoint_dir

    def _call_mcp_json(self, tool_name: str, arguments: dict) -> list:
        resp = self.mcp.handle_jsonrpc(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": tool_name, "arguments": arguments},
            }
        )
        assert resp is not None and "result" in resp
        text_payload = resp["result"]["content"][0]["text"]
        return json.loads(text_payload)

    def _save_checkpoint(self, state: AgentState) -> None:
        if not self.checkpoint_dir:
            return
        os.makedirs(self.checkpoint_dir, exist_ok=True)
        path = os.path.join(self.checkpoint_dir, f"{state.task_id}.json")
        with open(path, "w", encoding="utf-8") as fp:
            json.dump(asdict(state), fp, ensure_ascii=False, indent=2)

    def run(
        self,
        task_id: str,
        diff_text: str,
        patch_generator: Optional[PatchGeneratorFn] = None,
    ) -> AgentState:
        state = AgentState(
            task_id=task_id,
            diff_text=diff_text,
            full_repo_chars=sum(len(v) for v in self.workspace_files.values()),
        )

        # Stage 1: PLAN
        state.stage = "PLAN"
        state.history.append("PLAN")
        state.touched_symbols = self._call_mcp_json("analyze_diff_impact", {"diff_text": diff_text})
        state.diagnostics = self._call_mcp_json("scan_ast_diagnostics", {})
        self._save_checkpoint(state)

        # Stage 2: RETRIEVE (Lazy AST Call-Graph Context Slicing)
        state.stage = "RETRIEVE"
        state.history.append("RETRIEVE")
        seen_callers = set()
        for sym in state.touched_symbols:
            for caller in self._call_mcp_json("trace_symbol_callers", {"symbol_name": sym["name"]}):
                key = (caller["file_path"], caller["qualname"])
                if key not in seen_callers:
                    seen_callers.add(key)
                    state.upstream_callers.append(caller)

        context_blobs = [s["source"] for s in state.touched_symbols] + [c["source"] for c in state.upstream_callers]
        state.lazy_context_chars = sum(len(b) for b in context_blobs) + len(diff_text)
        self._save_checkpoint(state)

        if patch_generator is None:
            state.stage = "REVIEW_COMPLETE"
            state.history.append("REVIEW_COMPLETE")
            self._save_checkpoint(state)
            return state

        # Stages 3 & 4: PATCH <-> VERIFY Bounded Self-Healing Loop
        candidate_files = dict(self.workspace_files)
        while state.attempt < state.max_attempts:
            state.attempt += 1
            state.stage = "PATCH"
            state.history.append(f"PATCH#{state.attempt}")
            candidate_files = patch_generator(state, candidate_files)
            self._save_checkpoint(state)

            state.stage = "VERIFY"
            state.history.append(f"VERIFY#{state.attempt}")
            sbx_res: SandboxResult = self.sandbox.verify_workspace(candidate_files)

            if sbx_res.blocked_reason:
                state.last_error_trace = sbx_res.stderr
                state.stage = "BLOCKED_UNSAFE_PATCH"
                state.history.append("BLOCKED_UNSAFE_PATCH")
                self._save_checkpoint(state)
                return state

            if sbx_res.passed:
                state.verified = True
                state.last_error_trace = ""
                state.stage = "VERIFIED_PASS"
                state.history.append("VERIFIED_PASS")
                self.workspace_files = candidate_files
                self._save_checkpoint(state)
                return state

            state.last_error_trace = (sbx_res.stdout + "\n" + sbx_res.stderr).strip()
            self._save_checkpoint(state)

        state.stage = "ABORTED_MAX_RETRIES"
        state.history.append("ABORTED_MAX_RETRIES")
        self._save_checkpoint(state)
        return state
