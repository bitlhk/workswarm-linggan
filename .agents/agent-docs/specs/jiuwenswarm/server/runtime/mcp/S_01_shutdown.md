---
id: S_01_shutdown
title: MCP 连接关闭与取消契约
type: S
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/server/runtime/mcp
files:
  - jiuwenswarm/server/runtime/mcp/call_timeout_patch.py
  - jiuwenswarm/server/runtime/mcp/shutdown_compat.py
  - tests/unit_tests/agentserver/mcp/test_shutdown_patch.py
---

# 当前契约

最近一次修订日期：2026-12-11。

- 关闭保护实现集中在 `shutdown_compat.py`，复用调用方的幂等注册表；应用安装 `apply_mcp_call_timeout_patch()` 后，在既有 SDK 生命周期入口上执行关闭保护；同一进程重复安装不叠加包装。
- HTTP/SSE 客户端 `disconnect()` 未提供有效正数 timeout 时，向 SDK 传递 2.5 秒的断开阶段预算；显式有效 timeout 保留。SDK owner 队列中的等待不解释为整个关闭过程已有 2.5 秒墙钟上限。
- Streamable HTTP 结束会话的 DELETE 是尽力清理，最多等待 1.5 秒，随后继续本地资源释放，不以服务端响应作为本地 owner 退出的前提。
- 外层取消 `disconnect()` 时，禁用后续懒重连、标记停止、取消该客户端 owner，并向调用者继续传播取消；不因取消而重放工具请求。
- `ToolMgr.release()` 并行断开已注册的 MCP 客户端。单个客户端的普通关闭异常不阻止其他客户端释放；外层取消继续传播。
- 关闭保护和调用期恢复分工独立；同一 MCP 会话的在途计数、各等待者截止时间、身份校验以及仅对明确未转发请求重试一次的规则继续有效。

# 验证与维护

真实 SDK 配合进程内 HTTP 替身覆盖慢 DELETE、握手期间取消关闭和 owner 退出；资源管理器入口覆盖并行释放与单连接失败隔离，并覆盖 HTTP/SSE 显式超时。

0.2.10 迁移与目标依赖验证记录见 `F_20261208_1907_linggan-0210-migration`。冻结 Windows/macOS 安装包退出仍需在对应平台验收。
