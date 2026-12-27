"""JSON-RPC 2.0 Model Context Protocol (MCP) server exposing AST & Git inspection tools."""

from __future__ import annotations

import json
import sys
from dataclasses import asdict
from typing import Any, Dict, List, Optional

from codesentinel.ast_engine.analyzer import ASTWorkspaceIndex


class CodeSentinelMCPServer:
    """
    Standards-compliant MCP Tool Server supporting `initialize`, `tools/list`, and `tools/call`.
    Decouples repository AST analysis from the Agent orchestrator for lazy on-demand context loading.
    """

    PROTOCOL_VERSION = "2024-11-05"

    def __init__(self, index: ASTWorkspaceIndex) -> None:
        self.index = index

    def list_tools(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": "analyze_diff_impact",
                "description": "Map a unified Git diff to affected AST functions and their immediate callees.",
                "inputSchema": {
                    "type": "object",
                    "properties": {"diff_text": {"type": "string"}},
                    "required": ["diff_text"],
                },
            },
            {
                "name": "find_symbol_definition",
                "description": "Retrieve exact file path, line span, and source code of a function or method.",
                "inputSchema": {
                    "type": "object",
                    "properties": {"symbol_name": {"type": "string"}},
                    "required": ["symbol_name"],
                },
            },
            {
                "name": "trace_symbol_callers",
                "description": "Trace cross-file upstream callers of a modified function to detect breaking changes.",
                "inputSchema": {
                    "type": "object",
                    "properties": {"symbol_name": {"type": "string"}},
                    "required": ["symbol_name"],
                },
            },
            {
                "name": "scan_ast_diagnostics",
                "description": "Run deterministic AST static security & bug pattern diagnostics.",
                "inputSchema": {
                    "type": "object",
                    "properties": {"file_path": {"type": "string"}},
                },
            },
        ]

    def call_tool(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        if name == "analyze_diff_impact":
            nodes = self.index.symbols_touched_by_diff(arguments["diff_text"])
            payload = [asdict(n) for n in nodes]
        elif name == "find_symbol_definition":
            payload = self.index.find_definitions(arguments["symbol_name"])
        elif name == "trace_symbol_callers":
            payload = self.index.trace_callers(arguments["symbol_name"])
        elif name == "scan_ast_diagnostics":
            issues = self.index.scan_diagnostics(arguments.get("file_path"))
            payload = [asdict(i) for i in issues]
        else:
            raise ValueError(f"Unknown MCP tool: {name}")

        return {
            "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
            "isError": False,
        }

    def handle_jsonrpc(self, request: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        req_id = request.get("id")
        method = request.get("method", "")
        params = request.get("params") or {}

        if method == "notifications/initialized":
            return None

        try:
            if method == "initialize":
                result: Any = {
                    "protocolVersion": self.PROTOCOL_VERSION,
                    "serverInfo": {"name": "codesentinel-mcp", "version": "0.2.0"},
                    "capabilities": {"tools": {}},
                }
            elif method == "tools/list":
                result = {"tools": self.list_tools()}
            elif method == "tools/call":
                result = self.call_tool(params["name"], params.get("arguments") or {})
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }
            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32000, "message": str(exc)},
            }

    def serve_stdio(self) -> None:  # pragma: no cover
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            resp = self.handle_jsonrpc(json.loads(line))
            if resp is not None:
                sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                sys.stdout.flush()
