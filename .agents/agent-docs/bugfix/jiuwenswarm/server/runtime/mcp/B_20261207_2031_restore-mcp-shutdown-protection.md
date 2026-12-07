---
id: B_20261207_2031_restore-mcp-shutdown-protection
title: 恢复回退时移除的 MCP 关闭保护
type: B
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/server/runtime/mcp
files:
  - jiuwenswarm/server/runtime/mcp/call_timeout_patch.py
  - tests/unit_tests/agentserver/mcp/test_shutdown_patch.py
  - docs/zh/desktop-sso.md
  - docs/en/desktop-sso.md
designs: []
design_note: 用户确认恢复既有独立关闭保护，不新增特性方案或恢复 FlashRSI 集成。
---

# 现象与影响

PR #11 复审确认源提交 `96c342c5e` 缺少 PR #10 受审提交 `58089d539` 中的 MCP 关闭保护。用户明确要求恢复。

在修复前候选上，真实 SDK 的慢 DELETE 使关闭超出测试等待上限；关闭在等待握手时被取消，SDK owner 没有随调用者及时停止；多个 MCP 客户端按顺序释放，后续客户端需等待前一连接。这些是新增回归复现结果，未宣称已观察到整包桌面退出故障。

# 关联契约与根因

当前约束见 `specs/jiuwenswarm/server/runtime/mcp/S_01_shutdown.md`。

关闭保护原先包含在 `3357dc638` 中，`85fe7cb4d` 整体回退 FlashRSI 时也移除了它们。PR #10 分支仍保留这些代码，但最终合并提交 `96c342c5e` 延续了目标分支的删除。此前关于两条并发 P2 的修复仍在；本修复恢复的是另一组关闭逻辑。

# 修复决策与范围

- 恢复 HTTP/SSE 默认 2.5 秒断开阶段预算，显式有效 timeout 保留；不把 SDK owner 队列等待错误描述为整个关闭过程的严格时限。
- 恢复 Streamable HTTP DELETE 的 1.5 秒尽力清理上限，继续通过 SDK 本地释放资源。
- 关闭被取消时停止 owner、禁用懒重连并继续传播取消；恢复资源管理器并行断开连接及普通异常隔离。
- 保留现有会话代次、在途计数、各等待者独立截止时间与请求重放约束。

未恢复整个 FlashRSI 提交：该提交包含大量无关代码，且已被用户要求回退。未修改 SDK 安装目录或新建并行连接生命周期；保护继续安装在既有 disconnect、terminate_session、ToolMgr.release 入口。

# 回归证据与适用范围

2026-12-07，Linux / Python 3.12.3，基于 `96c342c5e` 的工作区修改；使用项目锁定 openJiuwen 0.1.21 与 MCP 1.30.0。已激活仓库虚拟环境，通过已有依赖缓存装配，未重新解析依赖。

- 将同一新增测试文件放在隔离临时目录，以未修改的 `96c342c5e` 为导入源：3 failed、2 passed，失败分别对应慢 DELETE、取消关闭后 owner 退出、并行释放。
- 修复后单独运行新增关闭回归：5 passed。
- 联合运行 `test_shutdown_patch.py`、`test_call_timeout_patch.py`、`test_uag_session_recovery.py`、`test_mcp_apps.py`、`test_uag_identity.py`：78 passed、6 skipped。跳过为可选桌面依赖相关用例；原有 MCP 恢复、取消等待者、独立截止时间、身份切换及卡片资源路径通过。
- pytest 使用 `-o addopts='' -o log_cli=false -p no:cacheprovider --asyncio-mode=auto`，避免覆盖率产物；测试 HTTP 只使用 MockTransport，未调用真实业务网关。
- 未运行格式化或静态检查，未重建 Windows/macOS 安装包，也未用实机 GUI 验收退出。

# 防错与资料同步

关闭保护保持独立契约与行为回归，后续功能整体回退时需逐项核对独立修复及其消费者；源分支通过不自动代表合并候选保留了相同生命周期逻辑。当前契约与中英文桌面说明已同步。

# 遗留与后续

正式发布前，以包含本修复的同一源码版本重建 Windows/macOS 安装包，验收存在 MCP 连接时的正常退出、慢服务端响应及外层取消。当前结果仅覆盖源码中的真实 SDK 调用链。
