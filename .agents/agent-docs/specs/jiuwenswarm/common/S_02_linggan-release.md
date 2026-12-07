---
id: S_02_linggan-release
title: 灵感版发行身份与手动更新契约
type: S
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/common
  - jiuwenswarm/server/control
  - scripts
  - .github/workflows
  - jiuwenswarm/channels/web/frontend/src/components/UpdatePanel
files:
  - scripts/build_config.py
  - scripts/linggan_release.py
  - jiuwenswarm/common/linggan_release.py
  - jiuwenswarm/common/updater.py
  - jiuwenswarm/server/control/config_service.py
  - jiuwenswarm/common/config_panel/config_set_handlers.py
  - jiuwenswarm/common/config_panel/tui_models_handlers.py
  - jiuwenswarm/channels/web/frontend/src/components/UpdatePanel/index.tsx
---

# 灵感版发行身份与手动更新契约

- 应用管理的网关经 jiuwenswarm.server.gateway_entry 启动；灵感版在共享网关注册 updater.* 前绑定应用 UpdaterService。源码桌面、统一 app、CLI 与冻结 dispatch 入口一致；非灵感版不替换依赖工厂。升级网关必须验证实际注册 handler 和 WebSocket 响应。

- 主线版本由 project.version 管理；灵感身份由 tool.jiuwenswarm.release 管理。RELEASE_VERSION 为主线号-linggan-灵感号，VERSION 仍是 Python 主线版本，合入主线不得重写灵感号。
- 无 edition 时保留原有主线产物命名和更新入口。灵感 edition 的更新入口是 browser：展示 GitCode 发行地址，允许查询元数据，禁止后台下载/自动安装。源码运行的灵感版也遵循此渠道。
- GitCode 发行仓为 hw_finance_cicd/WorkSwarm-linggan。客户端匿名或使用显式后端 GITCODE_RELEASE_READ_TOKEN 查询，不复用旧全局默认凭证。401/403/404 对应 browser_required；HTTP 400 且服务端明确 No latest release found 对应 no_release。两者清除旧最新版本缓存，不等于 up_to_date；不回退主线。
- 读取版本必须完整匹配三段主线号-linggan-三段灵感号，主线优先再比较灵感数字，不接受 prerelease/pre/draft。公开状态不含凭证。
- 更新面板通过 open_app_link 打开系统浏览器；网页使用新标签。浏览器 GitCode 登录不向 Swarm 后台提供授权。
- 正式包名包含独立发行版本和平台架构，内部程序名、bundle identifier 和数据路径不变；原生数字版本保持平台合法格式。
- GitHub 单端构建生成 Artifact；统一发布工作流在版本 tag 的 push 事件中自动构建、汇总并上传，在手动入口中由 publish 输入控制上传。目标 GitCode tag 必须先同步到同一 SHA。要求 Windows 安装包、便携包、Mac arm64 DMG 的版本、源码 SHA、摘要及大小一致才上传 GitCode pre。没有自动推广 latest；同版本禁止覆盖。标签中的工作流是执行来源，不要求更改默认分支。
- 已注册的 Windows 工作流支持从 release-linggan 分支以 verify_gitcode=true 验证发布 Secret；此时跳过 Windows 打包，仅执行 Ubuntu 上的 probe-publish。该命令读取当前版本已有 Release，原样 PATCH 元数据并再次读取核对标题、正文、源码、状态和附件名/大小，不创建 Release 或替换附件。验证通过仅证明 Release API 读写能力，不代表已执行新的包上传。
- CI 发行凭证只从受保护环境取得，不能嵌入安装包或日志；上传对象存储仅使用 API 返回的上传请求头，不能转发 GitCode 私人 Token；私人 API 不跟随重定向。

- Windows CI 便携 ZIP 使用显式 SevenZipPath 创建，强制 UTF-8 文件名；用 .NET ZIP 目录确认必需程序和资源，覆盖中文及超长依赖路径。

- 灵感版本状态额外提供 upstream_version、edition_version；面板显示“主线号 · 灵感版 灵感号”。最新版本仅在成功检查后显示，否则显示“请到 GitCode 查看”，不以当前版本代替。
- 自动读取失败保留准确内部原因 check_unavailable_reason：access、no_release、rate_limited、unavailable；429 和网络故障的 state 为 check_unavailable。所有失败清除旧最新版本及更新标记，error 不向界面透出服务端细节，checked_at 记录完成时间。
- retry_at 为 Unix 秒，后端执行冷却并串行检查，手动检查和页面重挂载不能绕过。失败默认按 60/300/900 秒退避，成功重置失败计数并冷却 10 秒；429 优先采用 Retry-After（秒数或 HTTP 日期），最短 10 秒。状态查询不触发外部请求；本机制约束后续检查入口，不额外创建自动重试线程，进程重启后冷却重置。
- 自动读取不可用使用中性登录查看提示；仅保留“登录 GitCode 查看最新包”入口，不显示手动检查按钮或冷却倒计时；后端查询退避仍有效。浏览器登录不改变 Swarm 的授权状态；浏览器打开失败单独显示本地化错误。

- config.get 的 app_version 在 AgentServer 控制面、旧 Web 配置入口及 TUI 配置入口统一采用 get_runtime_release_version()；灵感版返回组合发行号，不被本机旧 workswarm dist-info 版本覆盖。无 edition 的主线仍返回原 Python 运行时版本。
