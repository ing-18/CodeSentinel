"""CLI entry point for CodeSentinel PR review and stdio MCP server."""

from __future__ import annotations

import argparse
import json
import os
from typing import Dict

from codesentinel.agent.graph import CodeSentinelOrchestrator
from codesentinel.ast_engine.analyzer import ASTWorkspaceIndex
from codesentinel.mcp_server.server import CodeSentinelMCPServer


def _collect_repo_files(root_dir: str) -> Dict[str, str]:
    files: Dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(root_dir):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d != "__pycache__"]
        for fname in filenames:
            if fname.endswith(".py"):
                full = os.path.join(dirpath, fname)
                rel = os.path.relpath(full, root_dir).replace("\\", "/")
                with open(full, "r", encoding="utf-8", errors="ignore") as fp:
                    files[rel] = fp.read()
    return files


def main() -> None:
    parser = argparse.ArgumentParser(description="CodeSentinel: MCP & AST Code Review Agent")
    sub = parser.add_subparsers(dest="command", required=True)

    p_mcp = sub.add_parser("mcp-stdio", help="Start JSON-RPC 2.0 MCP tool server on stdio")
    p_mcp.add_argument("--repo", default=".", help="Repository root directory")

    p_rev = sub.add_parser("review", help="Analyze a unified git diff and print JSON report")
    p_rev.add_argument("--repo", default=".", help="Repository root directory")
    p_rev.add_argument("--diff-file", required=True, help="Path to unified git diff file")

    args = parser.parse_args()
    repo_files = _collect_repo_files(args.repo)

    if args.command == "mcp-stdio":
        idx = ASTWorkspaceIndex()
        idx.index_files(repo_files)
        CodeSentinelMCPServer(idx).serve_stdio()
    elif args.command == "review":
        with open(args.diff_file, "r", encoding="utf-8") as fp:
            diff_text = fp.read()
        orch = CodeSentinelOrchestrator(repo_files)
        final_state = orch.run(task_id="cli_review", diff_text=diff_text)
        print(
            json.dumps(
                {
                    "stage": final_state.stage,
                    "touched_symbols": [s["qualname"] for s in final_state.touched_symbols],
                    "upstream_callers": [
                        f"{c['file_path']}:{c['qualname']}" for c in final_state.upstream_callers
                    ],
                    "diagnostics_count": len(final_state.diagnostics),
                    "token_savings_pct": round(
                        (1.0 - min(final_state.lazy_context_chars, final_state.full_repo_chars) / max(final_state.full_repo_chars, 1))
                        * 100.0,
                        1,
                    ),
                },
                ensure_ascii=False,
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
