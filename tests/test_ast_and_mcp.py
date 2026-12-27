import json

from codesentinel.ast_engine import ASTWorkspaceIndex
from codesentinel.mcp_server import CodeSentinelMCPServer


WORKSPACE = {
    "core/calc.py": (
        "def compute_discount(price: float, tags=[]) -> float:\n"
        "    return price * 0.9\n\n"
        "def unsafe_runner(cmd: str):\n"
        "    return eval(cmd)\n"
    ),
    "api/checkout.py": (
        "from core.calc import compute_discount\n\n"
        "def checkout_order(total: float) -> float:\n"
        "    return compute_discount(total)\n"
    ),
}


def test_ast_call_graph_and_diagnostics():
    idx = ASTWorkspaceIndex()
    count = idx.index_files(WORKSPACE)
    assert count == 3

    defs = idx.find_definitions("compute_discount")
    assert len(defs) == 1
    assert defs[0]["file_path"] == "core/calc.py"

    callers = idx.trace_callers("compute_discount")
    assert len(callers) == 1
    assert callers[0]["file_path"] == "api/checkout.py"
    assert callers[0]["qualname"] == "checkout_order"

    issues = idx.scan_diagnostics()
    rule_ids = {i.rule_id for i in issues}
    assert "CS101_DANGEROUS_EVAL" in rule_ids
    assert "CS201_MUTABLE_DEFAULT" in rule_ids


def test_mcp_jsonrpc_protocol_lifecycle():
    idx = ASTWorkspaceIndex()
    idx.index_files(WORKSPACE)
    server = CodeSentinelMCPServer(idx)

    init_resp = server.handle_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert init_resp["result"]["serverInfo"]["name"] == "codesentinel-mcp"

    list_resp = server.handle_jsonrpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    tool_names = {t["name"] for t in list_resp["result"]["tools"]}
    assert "trace_symbol_callers" in tool_names

    call_resp = server.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "trace_symbol_callers", "arguments": {"symbol_name": "compute_discount"}},
        }
    )
    parsed = json.loads(call_resp["result"]["content"][0]["text"])
    assert parsed[0]["qualname"] == "checkout_order"
