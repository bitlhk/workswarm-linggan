---
id: F_20261208_2156_linggan-builtin-workbench
title: 灵感内置应用扩展首批迁移与时延对照
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
designs: []
design_note: 用户在本次会话确认先归档推送当前版本，再按内置应用扩展方案试改并观察时延；首批范围沿用已说明的账号、审计及宿主装配。
modules:
  - jiuwenswarm/extensions/linggan
  - jiuwenswarm/channels/web
files:
  - jiuwenswarm/extensions/linggan/extension.py
  - jiuwenswarm/extensions/linggan/extension.yaml
  - jiuwenswarm/extensions/linggan/web.py
  - jiuwenswarm/extensions/linggan/frontend/index.tsx
  - jiuwenswarm/extensions/linggan/frontend/LingganAccount.tsx
  - jiuwenswarm/extensions/linggan/frontend/UagAuditPanel.tsx
  - jiuwenswarm/channels/web/frontend/src/applicationPlugins/bundledModules.ts
  - jiuwenswarm/channels/web/frontend/src/applicationPlugins/hostContributions.tsx
  - jiuwenswarm/channels/web/frontend/src/App.tsx
  - jiuwenswarm/channels/web/frontend/src/components/SessionSidebar/index.tsx
  - jiuwenswarm/channels/web/frontend/src/components/ToolPanel/index.tsx
  - jiuwenswarm/channels/web/app_web.py
---

# 实施范围与基线

归档提交为 `fd91c280190dd19913c923f20a79ebb44ffc3e00`，已推送到 `origin/feat/linggan-0.2.10`。该提交包含此前 0.2.10 迁移累计 156 个文件；提交前排除运行数据库、日志、真实环境文件并核对凭证模式命中为上游既有测试数据。原始工作目录与其 memory.db 未修改。新改造尚未提交。

当前有效契约见 `S_01_bundled-workbench`。本批采用已有应用扩展加载器和生命周期，避免新增包管理特例，也没有额外建立注册中心。组件从原宿主目录移入内置扩展，保留交互、翻译和 DOM 标识。界面依赖 Gateway 的实际应用扩展声明；原生 `none` 记录可提供宿主组件但不生成导航页面。

审计数据涉及桌面凭据和同源检查，因此保留原 HTTP 边界，仅将实现抽取到扩展的 Web 适配器。未改成另一次 Gateway 转发或放宽 WebSocket 接口权限。Electron 登录窗口、缓存、IPC 以及模型、工具、Trace、装备版本记录链路不在首批搬迁范围。后续按模块迁移并逐项回归，不能以目录搬移代替跨进程装配。

# 验证记录

- 改造前在同机进行 3 次受管后端进程重启，每次经桌面代理发送 30 次配置 RPC 和 30 次受保护审计配置 HTTP 请求；不发送模型推理或业务工具调用。操作系统文件缓存已热，桌面 Web 进程、配置与账号保持一致。首份配置取得时间分别为 12.580、15.249、13.358 秒。
- 完整关闭桌面通过该进程的调试传输 `Browser.close` 生命周期命令发起，原生 before-quit 回收服务与 Worker；只发送进程关闭命令，不读取或操作页面。确认全部本实例端口释放后再启动，使 Web 适配器与 Gateway 均加载新源码。
- 后端定向回归 106 项通过，覆盖原生加载器、桌面审计权限边界、复制上报、语义网关身份、UAG 身份、装备版本与 Trace 工具归属。前端 27 项通过，覆盖账号、审计、宿主贡献装配及企业模式可见性。直接 Vite 生产构建通过，最终构建耗时约 64 秒；未运行格式化或静态检查。
- 完整桌面重启后，从真实后台接口确认 `linggan-workbench` 以 `enabled: true`、`render_mode: none` 注册，且不出现在“我的扩展”的包目录中。真实 HTTP 验证保留桌面凭据检查、同源检查和空会话回执隔离；没有发送业务工具或模型请求。

# 时延对照与限制

每轮测量 Gateway 操作系统进程创建到经桌面代理取回首份配置的耗时；随后通过同一连接测量 30 次配置 RPC，以及 30 次受保护审计配置 HTTP。表中请求数据是各轮 P50 的中位数，不是合并样本的 P50。采样处于启动后 Worker 预热期间，不能代表稳定运行时的模型或工具时延。

| 分组 | 轮数 | 首份配置中位数 / 范围（秒） | 配置请求轮内 P50 的中位数（毫秒） | 审计配置轮内 P50 的中位数（毫秒） |
| --- | --- | --- | --- | --- |
| 改造前 | 3 | 13.358 / 12.580–15.249 | 222.266 | 14.368 |
| 改造后第一组 | 3 | 15.487 / 13.240–23.931 | 195.381 | 12.504 |
| 改造后复测 | 3 | 22.976 / 22.160–26.531 | 341.994 | 2.796 |

复测没有与构建或测试并行，但启动和部分配置请求仍然偏慢，因此不能认定改造没有性能影响。复测各轮原生 `run_entered → extension_manager_created` 耗时为 5.56、6.28、6.56 秒，之后加载全部扩展为 1.56、2.61、1.53 秒；Gateway 原生计时开始前的进程导入阶段也占据明显时间。慢等待有较大部分发生在灵感扩展加载之前；这说明需要区分进程导入、原生管理器构建、全部扩展加载以及请求预热，尚不足以定位最终根因或证明与改造无关。灵感扩展初始化自身不发起网络请求，但该事实不能代替完整性能归因。

当前实验保留在本地，未覆盖远程归档提交。下一步若继续扩大迁移，应先在同一时段交错复测归档基线与候选，定位启动回归后再作为可发布方案。当前阶段未测真实模型推理、MCP 或 Trace 上报的外网耗时，也没有页面首屏渲染或交互性能证据。
