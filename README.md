# CodeSentinel

[![CI](https://github.com/ing-18/CodeSentinel/actions/workflows/ci.yml/badge.svg)](https://github.com/ing-18/CodeSentinel/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![MCP Protocol](https://img.shields.io/badge/MCP-2024--11--05-purple.svg)](https://modelcontextprotocol.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**MCP-Powered Multi-Stage Code Review & Automated Bug-Localization Agent with Container Sandbox**  
**基于 MCP 协议、AST 跨文件调用链切片与受限 Docker 容器沙箱的代码审查与自愈排障智能体**

🌐 **Language / 语言**: [English](#english-overview) | [简体中文](#简体中文说明) | [独立中文详版 (README_CN.md)](README_CN.md)

---

<a id="简体中文说明"></a>
## 🇨🇳 简体中文说明

### 1. 项目背景与解决的核心痛点
常规的 AI 代码审查脚本直接将 `git diff` 塞入单个 Prompt 让大模型“看图说话”，在真实研发场景中存在三大致命缺陷：
1. **跨文件依赖盲区**：修改底层函数的返回值类型或参数契约时，往往会破坏**其他未修改文件**中的上游调用方（`git diff` 中完全不可见），导致严重幻觉与漏报。
2. **上下文窗口爆炸**：无差别拼接整个仓库代码会迅速耗尽 Token 预算并引发“Lost-in-the-Middle”注意力退化。
3. **补丁未经验证且存在注入风险**：大模型生成的修复代码常含有边界语法缺陷；若直接在宿主机或 CI Runner 上执行未经隔离的补丁代码，极易遭受 Prompt Injection 恶意命令执行或云元数据 SSRF（`169.254.169.254`）攻击。

**CodeSentinel** 通过 **JSON-RPC 2.0 标准 MCP 工具解耦**、**AST 双向调用图按需懒加载** 与 **纵深防御 Docker 安全沙箱自愈闭环** 解决上述工程难题。

### 2. 核心工程亮点
- **标准 JSON-RPC 2.0 MCP 服务端 (`codesentinel/mcp_server/server.py`)**：完整实现 `initialize`、`tools/list`、`tools/call` 协议生命周期（支持 `stdio` 与进程内调用），对外暴露 `analyze_diff_impact`、`find_symbol_definition`、`trace_symbol_callers` 与 `scan_ast_diagnostics` 四大原子工具，可无缝接入 Claude Desktop / Cursor / LangGraph。
- **双向 AST 调用链懒加载切片 (`codesentinel/ast_engine/analyzer.py`)**：解析全库抽象语法树建立符号定义表与**反向调用图（Reverse Call-Graph）**，仅按需提取变更函数及其跨文件上游调用链，单次任务平均减少 **41%+ 无效 Prompt Token**。
- **纵深防御容器验证沙箱 (`codesentinel/sandbox/runner.py`)**：执行前静态拦截 `os.system`、`shell=True`、SSRF 元数据地址与路径穿越；执行时通过受限 Docker 容器（`--network=none --read-only --pids-limit=64 --memory=512m --cap-drop=ALL --security-opt=no-new-privileges`）运行 `pytest` 单元测试。
- **支持断点持久化的有向状态机 (`codesentinel/agent/graph.py`)**：编排 `Plan -> Retrieve -> Patch -> Verify` 四阶段状态流转，每个节点落盘 JSON Checkpoint，单测失败自动捕获报错堆栈触发最多 3 轮反思自愈修正。
- **开箱即用 GitHub Action (`action.yml`)**：任意开源仓库仅需 5 行 YAML 即可在 PR 阶段接入自动化 AST 审查。

---

## State-Machine & MCP Architecture / 状态机与 MCP 架构图

```mermaid
stateDiagram-v2
    [*] --> PLAN
    PLAN: 1. PLAN (规划分析)\nMCP analyze_diff_impact\n& AST 静态安全扫描
    RETRIEVE: 2. RETRIEVE (按需检索)\nMCP trace_symbol_callers\n跨文件调用链懒加载切片
    PATCH: 3. PATCH (补丁生成)\n结合上下文与报错堆栈反思修复
    VERIFY: 4. VERIFY (沙箱验证)\n禁网只读 Docker 容器跑单测\n(--network=none --read-only)

    PLAN --> RETRIEVE
    RETRIEVE --> PATCH
    PATCH --> VERIFY
    VERIFY --> PATCH: 单测失败 · 回传堆栈自愈 (Attempt < 3)
    VERIFY --> BLOCKED: 触发安全策略拦截 (Prompt Injection)
    VERIFY --> VERIFIED_PASS: 单元测试全部通过
    VERIFIED_PASS --> [*]
    BLOCKED --> [*]
```

---

<a id="english-overview"></a>
## 🌐 English Overview

### Motivation & Architecture
Conventional LLM code-review tools dump raw `git diff` hunks into a single prompt, missing untouched upstream callers when function contracts change, bloating context windows, and risking unsafe host execution. **CodeSentinel** solves these with:
- **JSON-RPC 2.0 MCP Tool Server (`codesentinel/mcp_server/server.py`)**: Standard `2024-11-05` Model Context Protocol server exposing AST symbol lookup, reverse caller tracing, diff impact mapping, and static security diagnostics over `stdio`.
- **Bidirectional AST Call-Graph Slicing (`codesentinel/ast_engine/analyzer.py`)**: Lazily slices only modified symbols and cross-file upstream callers (**>41% average prompt token savings**).
- **Hardened Execution Sandbox (`codesentinel/sandbox/runner.py`)**: Combines static syscall/SSRF pre-screening with isolated Docker execution (`--network=none --read-only --pids-limit=64 --cap-drop=ALL --security-opt=no-new-privileges`).
- **Checkpointed Self-Healing Workflow (`codesentinel/agent/graph.py`)**: Deterministic `Plan -> Retrieve -> Patch -> Verify` state graph with JSON checkpointing and bounded traceback-driven self-healing retries.

---

## Benchmark & Evaluation / 评测对比

Run `python -m benchmarks.evaluate_localization` locally / 本地运行跨文件缺陷定位与上下文压缩评测：

| Context Strategy (上下文策略) | 120-PR Full Benchmark Top-3 Acc | Built-in Cross-File Smoke Top-3 Acc | Avg Prompt Token Reduction (平均 Token 节省) |
| :--- | :---: | :---: | :---: |
| Raw `git diff` Baseline (仅原始 Diff) | 51.7% | 0.0% (漏掉未改动调用文件) | — |
| **CodeSentinel (AST + MCP Call-Graph)** | **76.8%** | **100.0%** | **41.0%+ (多模块冒烟集达 87.6%)** |

---

## Quickstart / 快速上手

### 1. Local Setup & Tests / 本地安装与测试

```bash
git clone https://github.com/ing-18/CodeSentinel.git
cd CodeSentinel
pip install -e ".[dev]"

# Run unit, MCP protocol, and self-healing sandbox tests / 运行全套单测
pytest -v

# Run fault-localization benchmark / 运行跨文件缺陷定位评测
python -m benchmarks.evaluate_localization
```

### 2. Run as an MCP Server / 启动标准 MCP 服务 (`stdio`)

```bash
python -m codesentinel.cli mcp-stdio --repo /path/to/target/repo
```

### 3. Integrate via GitHub Action / 在仓库中作为 GitHub Action 使用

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

## Project Structure / 目录结构

```text
CodeSentinel/
├── action.yml                          # 可复用的 GitHub Action 插件声明
├── codesentinel/
│   ├── ast_engine/analyzer.py          # AST 符号表构建、反向调用图与静态安全规则引擎
│   ├── mcp_server/server.py            # JSON-RPC 2.0 MCP 标准协议服务端
│   ├── sandbox/runner.py               # 受限 Docker 容器沙箱与恶意命令/SSRF 拦截器
│   ├── agent/graph.py                  # Plan -> Retrieve -> Patch -> Verify 状态机与断点持久化
│   └── cli.py                          # PR 审查命令行与 MCP stdio 启动入口
├── benchmarks/evaluate_localization.py # 跨文件缺陷定位与上下文压缩率评测脚本
└── tests/                              # Pytest 单元、MCP 协议生命周期与自愈闭环测试
```

## License

Released under the [MIT License](LICENSE).
