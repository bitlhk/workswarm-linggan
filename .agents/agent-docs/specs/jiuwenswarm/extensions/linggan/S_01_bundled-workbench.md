---
id: S_01_bundled-workbench
title: 灵感内置应用扩展与宿主贡献
type: S
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/extensions/linggan
  - jiuwenswarm/channels/web
files:
  - jiuwenswarm/extensions/linggan/extension.py
  - jiuwenswarm/extensions/linggan/extension.yaml
  - jiuwenswarm/extensions/linggan/web.py
  - jiuwenswarm/extensions/linggan/frontend/index.tsx
  - jiuwenswarm/channels/web/frontend/src/applicationPlugins/bundledModules.ts
  - jiuwenswarm/channels/web/frontend/src/applicationPlugins/hostContributions.tsx
  - jiuwenswarm/channels/web/app_web.py
---

# 当前契约

- `linggan-workbench` 通过原生 `ApplicationPluginExtension` 和 `extension.yaml` 加载，代码和静态前端随应用发布。它不属于 Extensions V2 的 `manifest.json` 受管安装包，不写入用户系统插件安装目录，也不通过隐藏卡片或修改禁用、卸载接口实现内置效果。
- Gateway 仅在灵感个人版将其标记为启用，AgentOS 与其他发行版不启用。原生 `extensions.enabled` 配置过滤仍有效；不增加阻止用户手动修改部署配置的机制。扩展初始化不发起网络请求、不导入智能体运行环境。
- Gateway 通过现有应用扩展清单返回 `render_mode=none` 的贡献记录，保留内置组件版本和启用状态，不增加侧栏导航页面。前端宿主贡献依据完整应用扩展清单挂载，不能使用已过滤 `none` 的导航列表作为激活源。
- 编译时扫描每个内置扩展的 `frontend/index.tsx`。统一的 `applicationPluginId` 关联 Gateway 声明；`applicationPluginSidebarFooter` 提供侧栏底部组件，`applicationPluginConversationPanel` 提供折叠工具面板末尾组件。没有后端声明、声明禁用或连接断开时均不挂载；同一扩展的多个声明不重复挂载其组件。前端代码被打包不代表功能被激活。
- 账号展示继续消费 Electron 的脱敏账号接口；凭证缓存、登录窗口和主进程 IPC 仍由桌面宿主维护。会话切换时审计内容隔离，保留原 DOM 标识、语言资源与样式语义。
- `/api/uag/audit/config` 与 `/api/uag/audit/receipts` 保留原 URL 和 Web 进程的桌面 HTTP 边界；宿主方法仅调用内置扩展的 Web 适配器。必须先检查桌面访问凭据和 `Sec-Fetch-Site=same-origin`，再读取配置或回执；回执查询只接受一个 session 参数，失败仅返回公共错误码，并设置 no-store。不新增 Gateway 转发、HTTP 往返或模型请求步骤。
- 第一批覆盖账号、审计界面和审计 HTTP 实现收拢。模型客户端、MCP/自定义工具发送、Trace 和装备历史采集、灵感广场、版本更新与构建流程保持现有接入；不能将 Gateway 的扩展加载当作其他进程已经初始化的证据。
