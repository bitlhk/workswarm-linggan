# WorkSwarm 0.2.9 · 灵感版 0.0.2

本次更新基于灵感版 0.0.1，重点改善桌面登录、应用更新、MCP 长连接恢复及跨平台安装包运行体验。

## 新增与改进

- 灵感登录支持本机安全保存登录状态，重新启动时优先恢复并校验已有凭据，减少重复输入密码。
- 侧边栏账号信息增加灵感用户 ID，便于核对当前登录身份。
- 应用更新统一使用灵感版发行渠道，区分主线版本与灵感版版本号；受限仓库引导用户登录 GitCode 查看和下载更新。

## 问题修复

- 修复旧安装元数据导致当前版本显示错误，以及网关更新接口仍使用主线更新源的问题。
- 修复长时间使用后 CRM/MCP 已验证会话过期无法恢复的问题；恢复与重试受原调用截止时间约束。
- 修复 MCP 连接恢复、超时取消与桌面退出时的连接清理问题，限制关闭等待时间。
- 修复 macOS 安装包的 TLS 信任、原生编辑菜单及 Shell 工作目录问题。
- 修复冻结 Python 的运行路径、模块分发和入口语义问题，改善桌面包内工具与子进程的运行兼容性。

## 下载

| 平台 | 文件 |
| --- | --- |
| Windows x64 安装版 | `WorkSwarm-0.2.9-linggan-0.0.2-windows-x64.exe` |
| Windows x64 便携版 | `WorkSwarm-0.2.9-linggan-0.0.2-windows-x64-portable.zip` |
| macOS Apple Silicon / ARM64 | `WorkSwarm-0.2.9-linggan-0.0.2-macos-arm64.dmg` |

发行仓：[WorkSwarm-linggan Releases](https://gitcode.com/hw_finance_cicd/WorkSwarm-linggan/releases)。
请使用 `SHA256SUMS.txt` 核对下载文件；源码提交和各包大小、摘要见 `release-manifest.json`。

本次仍沿用测试包签名方式：Windows 未签名，macOS 临时签名且未公证。
macOS 本次仅提供 ARM64 包。应用更新采用发行页手动下载安装。

## 构建与验证

- 源码提交：`400a64d61461d7acf7139297497fd95e05eabce9`。
- [Windows 流水线](https://github.com/bitlhk/workswarm-linggan/actions/runs/47824873165)：安装包、便携 ZIP 及包收据生成成功。
- [macOS 流水线](https://github.com/bitlhk/workswarm-linggan/actions/runs/47824879654)：ARM64 DMG、SSO 测试、TLS 与冻结 Python / Shell 验证通过。
- 两端产物版本、源码提交与 SHA-256 校验一致；发行页已包含三个安装包和两份校验文件。
