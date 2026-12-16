---
id: S_02_linggan-release
title: 灵感版发行身份与手动更新契约
type: S
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/channels/desktop
  - jiuwenswarm/common
  - jiuwenswarm/server/control
  - scripts
  - .github/workflows
  - jiuwenswarm/channels/web/frontend/src/components/UpdatePanel
files:
  - scripts/build-electron-exe.ps1
  - scripts/build-electron-exe.sh
  - scripts/installer-electron.iss
  - scripts/preserve-windows-cli.ps1
  - scripts/jiuwenswarm_exe_entry.py
  - jiuwenswarm/channels/desktop/electron/package.json
  - jiuwenswarm/channels/desktop/electron/main.cjs
  - scripts/build_config.py
  - scripts/linggan_release.py
  - jiuwenswarm/common/linggan_release.py
  - jiuwenswarm/common/linggan_updater.py
  - jiuwenswarm/server/control/config_service.py
  - jiuwenswarm/common/config_panel/config_set_handlers.py
  - jiuwenswarm/common/config_panel/tui_models_handlers.py
  - jiuwenswarm/channels/web/frontend/src/components/UpdatePanel/index.tsx
---

# 灵感版发行身份与手动更新契约

- Electron 桌面沿用上游 jiuwenswarm.channels.desktop.gateway_entry 的配置准备与启动流程；非 Electron 入口使用 jiuwenswarm.server.gateway_entry。灵感版在共享网关注册 updater.* 前绑定独立的 linggan_updater.UpdaterService；通用 common/updater.py 保持上游原样。源码桌面、统一 app、CLI 与冻结 dispatch 入口一致；非灵感版不替换依赖工厂。升级网关必须验证实际注册 handler 和 WebSocket 响应。

- 主线版本由 project.version 管理；灵感身份由 tool.jiuwenswarm.release 管理。RELEASE_VERSION 为主线号-linggan-灵感号，VERSION 仍是 Python 主线版本，合入主线不得重写灵感号。
- 无 edition 时保留原有主线产物命名和更新入口。灵感 edition 的更新入口是 browser：展示 GitCode 发行地址，允许查询元数据，禁止后台下载/自动安装。源码运行的灵感版也遵循此渠道。
- GitCode 发行仓为 hw_finance_cicd/WorkSwarm-linggan。客户端匿名或使用显式后端 GITCODE_RELEASE_READ_TOKEN 查询，不复用旧全局默认凭证。401/403/404 对应 browser_required；HTTP 400 且服务端明确 No latest release found 对应 no_release。两者清除旧最新版本缓存，不等于 up_to_date；不回退主线。
- 读取版本必须完整匹配三段主线号-linggan-三段灵感号，主线优先再比较灵感数字，不接受 prerelease/pre/draft。公开状态不含凭证。
- 更新面板通过 open_app_link 打开系统浏览器；网页使用新标签。浏览器 GitCode 登录不向 Swarm 后台提供授权。
- 灵感桌面的 `desktop_product_name` 为 `WorkSwarm-Linggan`，用于 Electron 的 `productName`、Windows 默认安装目录名、安装互斥锁和 macOS 应用包名。Windows 安装版与便携版均启动 `WorkSwarm-Linggan.exe`。安装器不自动沿用上次的安装目录。`desktop_display_name` 为「WorkSwarm 灵感版」，用于 Electron 的 `displayName`、窗口标题、托盘、快捷方式和 macOS 的 `CFBundleDisplayName`。
- Windows Electron 原位升级只在当前用户同一 AppId 的注册安装目录处理当前 Windows 会话的已知程序。保留主程序互斥锁和 CLI 保全检查。交互模式可请求主窗口正常退出，强制关闭前必须展示相对路径和 PID，经用户确认后复核路径、PID 和启动时间，重新扫描新增占用。取消、静默模式遇到占用或检查失败均停止升级，保留旧版文件。
- 正式包名包含发行版本和平台架构。应用显示为「WorkSwarm 灵感版」，macOS 使用独立 bundle identifier，Windows Electron 安装使用独立 AppId。默认工作区为 `~/.jiuwenswarm-linggan`，首次启动从发行模板初始化，原 `~/.jiuwenswarm` 保留原位。显式指定 `JIUWENSWARM_DATA_DIR` 时沿用指定目录。
- GitHub 两端构建仅生成 Artifact。统一发布入口校验 tag/源码，要求 Windows 安装包、便携包、Mac arm64 DMG 来自相同 SHA，摘要和大小一致才上传 GitCode pre。目标 GitCode tag 必须已同步到该 SHA。没有自动推广 latest；同版本禁止覆盖。
- CI 发行凭证只从受保护环境取得，不能嵌入安装包或日志；上传对象存储仅使用 API 返回的上传请求头，不能转发 GitCode 私人 Token；私人 API 不跟随重定向。

- Windows CI 便携 ZIP 使用显式 SevenZipPath 创建，强制 UTF-8 文件名；用 .NET ZIP 目录确认必需程序和资源，覆盖中文及超长依赖路径。

- 灵感版本状态额外提供 upstream_version、edition_version；面板显示“主线号 · 灵感版 灵感号”。最新版本仅在成功检查后显示，否则显示“请到 GitCode 查看”，不以当前版本代替。
- 自动读取失败保留准确内部原因 check_unavailable_reason：access、no_release、rate_limited、unavailable；429 和网络故障的 state 为 check_unavailable。所有失败清除旧最新版本及更新标记，error 不向界面透出服务端细节，checked_at 记录完成时间。
- retry_at 为 Unix 秒，后端执行冷却并串行检查，手动检查和页面重挂载不能绕过。失败默认按 60/300/900 秒退避，成功重置失败计数并冷却 10 秒；429 优先采用 Retry-After（秒数或 HTTP 日期），最短 10 秒。状态查询不触发外部请求；本机制约束后续检查入口，不额外创建自动重试线程，进程重启后冷却重置。
- 自动读取不可用使用中性登录查看提示；仅保留“登录 GitCode 查看最新包”入口，不显示手动检查按钮或冷却倒计时；后端查询退避仍有效。浏览器登录不改变 Swarm 的授权状态；浏览器打开失败单独显示本地化错误。

- config.get 的 app_version 在 AgentServer 控制面、旧 Web 配置入口及 TUI 配置入口统一采用 get_runtime_release_version()；灵感版返回组合发行号，不被本机旧 workswarm dist-info 版本覆盖。无 edition 的主线仍返回原 Python 运行时版本。
