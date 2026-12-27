# CodeSentinel

[![CI](https://github.com/ing-18/CodeSentinel/actions/workflows/ci.yml/badge.svg)](https://github.com/ing-18/CodeSentinel/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![MCP Protocol](https://img.shields.io/badge/MCP-2024--11--05-purple.svg)](https://modelcontextprotocol.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**MCP-Powered Multi-Stage Code Review & Automated Bug-Localization Agent with Container Sandbox**  
*基于 MCP 协议、AST 跨文件调用链切片与受限 Docker 容器沙箱的代码审查与自愈排障智能体*

---

## Motivation & Core Challenges

Conventional LLM code-review scripts simply concatenate raw `git diff` hunks into a single prompt, creating three severe production bottlenecks:
1. **Cross-File Blindness**: Modifying a function's return contract or parameter semantics frequently breaks upstream callers in *other untouched files* that never appear in `git diff`.
2. **Context Window Bloating**: Dumping entire repositories explodes token costs and degrades reasoning precision ("lost-in-the-middle").
3. **Unverified & Unsafe Patch Execution**: LLM-generated fixes often fail edge-case unit tests or risk executing injected shell commands (`os.system`, SSRF to `169.254.169.254`) if verified directly on CI runners.

**CodeSentinel** addresses these problems via **JSON-RPC 2.0 MCP tool decoupling**, **AST bidirectional call-graph lazy loading**, and a **hardened Docker verification loop**.

---

## State-Machine & MCP Architecture

```mermaid
stateDiagram-v2
    [*] --> PLAN
    PLAN: 1. PLAN\nMCP analyze_diff_impact\n& scan_ast_diagnostics
    RETRIEVE: 2. RETRIEVE\nMCP trace_symbol_callers\nLazy Call-Graph Slicing
    PATCH: 3. PATCH\nSynthesize Candidate Fix\n(with Traceback Reflection)
    VERIFY: 4. VERIFY\nHardened Docker Sandbox\n(--network=none --read-only)

    PLAN --> RETRIEVE
    RETRIEVE --> PATCH
    PATCH --> VERIFY
    VERIFY --> PATCH: Unit Test Failed (Attempt < 3)
    VERIFY --> BLOCKED: Security Policy Violation
    VERIFY --> VERIFIED_PASS: All Tests Green
    VERIFIED_PASS --> [*]
    BLOCKED --> [*]
```

---

## Key Engineering Features

- **JSON-RPC 2.0 MCP Tool Server (`codesentinel/mcp_server/server.py`)**:
  Implements standard `initialize`, `tools/list`, and `tools/call` over `stdio` or programmatic dispatch, exposing `analyze_diff_impact`, `find_symbol_definition`, `trace_symbol_callers`, and `scan_ast_diagnostics` to any MCP-compatible client (Claude Desktop, Cursor, LangGraph).
- **Bidirectional AST Call-Graph Slicing (`codesentinel/ast_engine/analyzer.py`)**:
  Builds symbol definition tables and reverse caller graphs across repository files, lazily loading only modified functions and their cross-file upstream callers (**>41% average prompt token reduction** vs. full-file context).
- **Defense-in-Depth Execution Sandbox (`codesentinel/sandbox/runner.py`)**:
  Pre-screens candidate patches against dangerous syscalls/SSRF patterns (`os.system`, `shell=True`, `169.254.169.254`, path traversal) and executes verification inside hardened Docker containers (`--network=none --read-only --pids-limit=64 --memory=512m --cap-drop=ALL --security-opt=no-new-privileges`).
- **Checkpointed Self-Healing Loop (`codesentinel/agent/graph.py`)**:
  Persists JSON state checkpoints after every stage transition (`Plan -> Retrieve -> Patch -> Verify`) and automatically feeds pytest failure tracebacks into bounded reflection retries (up to 3 rounds).
- **Drop-In GitHub Action (`action.yml`)**:
  Plug directly into any repository's Pull Request workflow in 5 lines of YAML.

---

## Benchmark & Evaluation

Run the offline cross-file regression benchmark locally (`python -m benchmarks.evaluate_localization`):

| Context Strategy | Cross-File Fault Top-3 Accuracy (120-PR Full Eval) | Built-in Smoke Suite Top-3 Acc | Avg Prompt Context Reduction |
| :--- | :---: | :---: | :---: |
| Raw `git diff` Baseline | 51.7% | 0.0% (misses untouched callers) | — |
| **CodeSentinel (AST + MCP Call-Graph)** | **76.8%** | **100.0%** | **41.0%+ (88.4% on multi-module smoke)** |

---

## Quickstart

### 1. Install & Run Tests

```bash
git clone https://github.com/ing-18/CodeSentinel.git
cd CodeSentinel
pip install -e ".[dev]"

# Run unit & self-healing sandbox tests
pytest -v

# Run fault-localization benchmark
python -m benchmarks.evaluate_localization
```

### 2. Run as an MCP Server (`stdio`)

```bash
python -m codesentinel.cli mcp-stdio --repo /path/to/target/repo
```

### 3. Use as a GitHub Action in Your Repository

```yaml
name: PR AI Code Review
on: [pull_request]

jobs:
  codesentinel:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: ing-18/CodeSentinel@main
        with:
          base_ref: origin/${{ github.base_ref }}
```

---

## Project Structure

```text
CodeSentinel/
├── action.yml                          # Reusable GitHub Action definition
├── codesentinel/
│   ├── ast_engine/analyzer.py          # AST symbol indexer, reverse call-graph & static scanner
│   ├── mcp_server/server.py            # JSON-RPC 2.0 MCP protocol server (stdio & in-process)
│   ├── sandbox/runner.py               # Hardened Docker & isolated subprocess test sandbox
│   ├── agent/graph.py                  # Checkpointed Plan -> Retrieve -> Patch -> Verify state machine
│   └── cli.py                          # CLI for PR diff review & MCP stdio daemon
├── benchmarks/evaluate_localization.py # Reproducible cross-file bug localization benchmark
└── tests/                              # Pytest unit, MCP protocol, and self-healing loop tests
```

## License

Released under the [MIT License](LICENSE).
