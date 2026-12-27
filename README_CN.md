# CodeSentinel（中文架构与协议详解）

[![CI](https://github.com/ing-18/CodeSentinel/actions/workflows/ci.yml/badge.svg)](https://github.com/ing-18/CodeSentinel/actions/workflows/ci.yml)
[![MCP Protocol](https://img.shields.io/badge/MCP-2024--11--05-purple.svg)](https://modelcontextprotocol.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

🌐 [Back to Bilingual / English README](README.md)

## 一、 核心设计思想
**CodeSentinel** 不采用不可控的自由 Agent 死循环，而是将代码审查与自动修复拆解为**有向状态机 + 标准 MCP 工具服务 + 强隔离执行沙箱**三层架构：

1. **协议解耦层（MCP JSON-RPC 2.0）**：
   - `codesentinel/mcp_server/server.py` 严格实现 MCP `2024-11-05` 规范（`initialize` 握手、`tools/list` JSON Schema 声明、`tools/call` 工具分发），既可供本项目的状态机直接调用，也可通过 `stdio` 挂载到任意支持 MCP 的智能体客户端。
2. **上下文按需切片层（AST 反向调用图）**：
   - `codesentinel/ast_engine/analyzer.py` 在内存中维护每个函数的起止行号、参数签名与内部 `ast.Call` 集合，并构建 `reverse_callers` 反向映射表。当某个 PR 修改了底层模块的返回值结构时，系统能精准拉取所有跨文件上游调用点，避免全库扫描带来的 Token 浪费。
3. **安全验证与自愈层（Docker Hardened Sandbox）**：
   - `codesentinel/sandbox/runner.py` 采用“静态危险模式预检 + 容器内核级隔离（禁网 `--network=none`、只读根文件系统 `--read-only`、进程数上限 `--pids-limit=64`、丢弃全部 Linux Capabilities `--cap-drop=ALL`）”双重保障，捕获 `pytest` 失败堆栈反馈给 `PATCH` 阶段进行最多 3 轮自愈修正。

## 二、 本地一键验证

```bash
pip install -e ".[dev]"
pytest -v
python -m benchmarks.evaluate_localization
```
