---
id: F_20261123_2341_desktop-linggan-sso
title: 桌面灵感登录及 UAG 定向身份透传第一版
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/channels/desktop
  - jiuwenswarm/channels/web/frontend/src/components/SessionSidebar
  - jiuwenswarm/common
  - jiuwenswarm/observability
  - jiuwenswarm/server/runtime/agent_adapter
files:
  - jiuwenswarm/channels/desktop/electron/linggan_sso.cjs
  - jiuwenswarm/channels/desktop/electron/main.cjs
  - jiuwenswarm/channels/web/frontend/src/components/SessionSidebar/LingganAccount.tsx
  - jiuwenswarm/channels/web/frontend/src/types/electron.ts
  - tests/electron/linggan_sso.test.cjs
  - jiuwenswarm/channels/web/frontend/tests/lingganAccount.test.mjs
  - jiuwenswarm/common/uag_identity.py
  - jiuwenswarm/common/mcp_config.py
  - jiuwenswarm/common/utils.py
  - jiuwenswarm/observability/linggan_trace.py
  - jiuwenswarm/server/runtime/agent_adapter/interface.py
  - jiuwenswarm/server/runtime/agent_adapter/interface_deep.py
designs: []
design_note: 用户在会话中明确授权第一版直接透传登录凭据，并限定 UAG 域名，不另建独立设计。
---

# 实施记录

用户确认登录站点 www.linggan.top、UAG gateway.linggan.top 与身份头
X-UAG-USER-IDENTITY。使用现有 app_session_id，不增加 UAG 业务 token 授权流程。
本记录新增，不改变原 npm 插件安装功能的决定。

Electron 使用独立内存登录会话，以固定 issuer 校验 Cookie，再通过认证的本地
桥接交给后端。MCP 的实际 HTTP 请求钩子检查目标及重定向，避免静态配置泄露。
自定义 Python 工具提供显式客户端入口，不全局劫持 HTTP 库。新增身份头和 Cookie
字段脱敏。当前契约见 specs/jiuwenswarm/channels/desktop/S_01_linggan-sso.md。

第一版选择重启重新登录，避免保存原始凭据。WebUI 没有新增登录回调；当前主机无
图形会话，打开灵感网站仅可测网站登录，不等于桌面端到端测试通过。

## 验证证据（2026-11-23，提交前工作区）

- Python 3.12 环境 /tmp/finance-swarm-plugin-check：
  `python -m pytest -o addopts='' tests/unit_tests/common/test_uag_identity.py tests/unit_tests/common/test_mcp_dynamic_token_patch.py tests/unit_tests/agentserver/mcp/test_mcp_config_placeholder.py tests/unit_tests/test_desktop_electron_contract.py -q`
  185 passed。覆盖目标伪装、端口、HTTPS、重定向去头、凭据轮换、失败阻断、
  SDK 包装入口、脱敏以及已有动态认证/桌面契约回归。SDK 入口测试使用模拟传输。
- `node --test tests/electron/linggan_sso.test.cjs`：4 passed。
  模拟 Electron 窗口/issuer，实际 loopback HTTP 验证桥接认证、每次校验、退出和取消。
- 无 Cookie GET 灵感 /api/embed/auth-check 返回 401，仅证明未登录响应可达。
- 未运行格式化或静态检查。未完成真实 MCP 服务端、账号、UAG、打包与图形 UI 联调，
  未制作真实截图。虚拟桌面仅讨论，未安装。生产可用性不由上述单元证据保证。

## 交接

使用方式同步中英文 docs/*/desktop-sso.md。用户授权本次提交并推送现有功能分支。
后续需在有图形桌面的完整 Electron 环境登录，再使用已部署身份验证的 UAG MCP
检查接收凭据、授权、失效和长连接撤销；当前不能据此宣称生产验收完成。

## 2026-11-24 侧栏账号预览

用户确认在桌面侧栏底部添加灵感账号入口。通过现有登录校验后，主进程向官方同源的 `auth.me` 查询显示名，通过 IPC 向主界面提供姓名和登录状态。查询失败保留通用账号名称。入口支持重新登录及退出，重新登录先清理旧会话，退出清除内存中的显示名。

`node --test tests/electron/linggan_sso.test.cjs` 通过 5 项。姓名读取使用模拟接口响应验证，真实账号姓名需在重启桌面端后联调。

登录窗口复用主窗口的 WorkSwarm 图标，固定标题为“登录灵感 · WorkSwarm”。调整后上述 5 项 SSO 测试通过，窗口外观待桌面端验证。

## 2026-11-24 开发指南补充

在中英文原生插件运行时指南中新增自定义工具身份透传章节：公开客户端入口、
异步请求示例、桌面运行前提、精确目标匹配、错误处理与身份资料查询的区别。
未新增用户资料或原始凭据读取 API，未更改运行时代码与既有契约。
文档行为已与 common/uag_identity.py、桌面 SSO 配置及现有单元测试核对；
示例 /your-api 为明确占位地址，不代表已有业务接口或生产验证结果。
本次仅文档更新，不重复运行实现测试；真实登录与 UAG 联调仍待完成。

## 固定 WorkSwarm 0.2.9 发布基线（2026-11-25）

`feat/workswarm-0.2.9` 从官方 `v0.2.9` 标签（`453dce3054babf7f3a7000c8e57e068de01d8d2e`）
迁移原 `feat/npm-plugin-import` 的六个提交。版本号与依赖锁沿用正式发布。迁移时保留新版的文件上传提示、
会话使用按钮条件与窗口退出处理，补齐 Windows 和 macOS 安装包的 `linggan_sso.cjs` 文件并加入打包必需项。
插件导入与灵感广场的原实施记录见 [npm 插件导入](F_20261116_1248_npm-plugin-import.md)。
仍在评审的 UAG 审计 PR #1 另行处理。

使用发布锁定的 Python 3.12 依赖（openJiuwen 0.1.21、MCP SDK 1.30.0），
插件导入和安装、MCP 认证及桌面契约共 333 项 Python 测试通过，
其中 44 项桌面契约在补齐打包清单后重跑通过。Node 22 下 SSO 模块 5 项通过；
灵感广场、插件替换、连接器续跑和我的插件操作共 35 项前端测试通过。
打包配置解析为 0.2.9。Windows 和 macOS 安装包构建、真实账号登录及生产 UAG 未在本次联调。

## 合入审计面板并迁移到 0.2.9（2026-11-25）

GitCode PR #1 合入提交为 `b85220f73`。将合入结果迁到 `feat/workswarm-0.2.9`，
保留官方发布标签和依赖版本，以及两平台安装包的 SSO 模块清单。完整桌面版默认登录灵感，
账号开关独立于审计配置。内置右侧面板通过宿主查询当前会话的 UAG 回执，
过滤未请求的调用号与重复回执。旧内置查看器移出活动插件目录并保留备份。
会话恢复兼容 Windows 路径与文件句柄的时间戳差异，读取前后各自检测文件改动。

以 0.2.9 锁定依赖验证。383 项 Python 用例覆盖插件安装、UAG 采集与读取、MCP、
桌面打包契约和历史恢复，均通过。6 项 Electron SSO 测试和 39 项前端回归通过。
Chromium 使用模拟网关回执验证入口、当前会话查询、应用筛选、展开与关闭。
正式 UAG、真实账号和 Windows/macOS 安装包仍需实机验证。

## UAG 租户 Header（2026-11-25）

按确认的网关契约，现有受保护客户端发送 `X-UAG-TENANT-ID`。租户来自
`JIUWENSWARM_UAG_AUDIT_TENANT`，与审计请求体的 `tenantId` 共享校验和配置。
业务 MCP、使用该客户端的自定义工具、审计查询均通过同一请求钩子装配。
请求按目标地址检查并清除旧租户头，原有应用 ID 配置和业务路由保持原有语义。

在 0.2.9 锁定依赖下，152 项定向回归通过。模拟 HTTP 接收端验证了 SSE、
Streamable HTTP、自定义请求和审计读取的 Header，以及跨域重定向去头。
生产 UAG 未在本次联调。

## 桌面登录入口（2026-11-25）

完整桌面版的登录窗口原先打开灵感官网首页。默认地址改为 `https://www.linggan.top/login`，
从窗口直接进入登录表单。部署方仍可使用 `JIUWENSWARM_SSO_LOGIN_URL` 配置登录地址。

浏览器打开公开的 `/login` 后显示登录表单。`node --test tests/electron/linggan_sso.test.cjs`
通过 6 项，覆盖默认地址、配置覆盖及现有登录校验流程。本次未提交真实账号凭据。

## 灵感账号 ID 与问答 Trace（2026-11-26）

上线接口核对确认 `auth.me` 的正整数 `id` 是账号标识。桌面主进程复用登录后的资料查询，
仅通过鉴权回环 `/identity` 向后端提供字符串 ID。请求级上下文把该值绑定到桌面用户主动发起的问答，
共享 SDK provider 仅给单 Agent 和 Team 的根 Span 写入 `user.id`。复制事件沿用原有 Trace 关联。

以 0.2.9 锁定依赖验证，7 项 Electron 测试及 115 项 Python 定向测试通过。覆盖回环接口鉴权、
退出和延迟资料返回、隔离背景请求、两类根 Span、模型和复制子 Span。测试使用合成账号和本地导出。


## 2026-12-01 加密登录会话缓存

用户明确要求避免每次启动重新输入密码。本次替代第一版“关闭即丢弃、重启重新登录”的持久化决定，内存隔离、每次取凭据向固定 HTTPS 校验以及 UAG 透传契约保持有效。缓存会话而非密码；主进程通过 Electron 43.7.6 safeStorage 系统加密，文件位于 Electron userData/linggan-sso，以完整 login/check 地址的 SHA-256 分隔。缓存最多 7 天且不超过原 Cookie 的 expirationDate；不改变服务端有效期。

启动先读取、解密并还原内存 Cookie，要求服务端返回 204 后才恢复账号、加载姓名并启动后端；没有缓存、过期、损坏或失效时才显示登录窗口。正常 close 保留密文并清理内存；logout/relogin 清除密文。401/403 清除失效缓存，网络错误不视为鉴权成功；恢复过程沿用账号修订号防止 logout 被迟到响应覆盖。加密不可用或 Linux basic_text 时不落明文、删除旧缓存并退回交互登录，缓存读写异常不阻断正常交互登录。

没有新增文件依赖到打包入口：缓存实现随既有 linggan_sso.cjs 复制到两端构建。使用当前锁定 Electron 的同步 safeStorage API；未来升级 Electron 46 前需要迁移异步 API。官方说明：https://www.electronjs.org/docs/latest/api/safe-storage 。macOS 的 Keychain 授权与签名一致性仍需实机验证。

验证基线为 a8a260418 加本地更新面板改版，修改范围为 linggan_sso.cjs、main.cjs、Node 测试及中英文说明。Node 控制器/真实回环桥接 13 项及桌面跨端契约 44 项测试通过，覆盖关闭后第二个控制器无需创建窗口、主动退出、撤销、恢复与退出竞态、缓存失败回退、缓存删除失败时明确报错且禁用当前会话，以及密文文件的作用域、到期、损坏、无加密/弱加密路径。新增 tests/electron/linggan_sso_cache.integration.cjs 用独立 Electron userData 和合成凭证执行本机 safeStorage 加密、重新创建缓存读取与删除，Windows 实测通过，未使用真实用户凭据。当前用户桌面继续运行，未重启或干扰会话；当前已登录的旧实例没有该缓存写入逻辑，下次重启更新代码后仍需登录一次。尚未覆盖真实账号两次启动及 macOS/Linux 实机；不声称服务端会话一定维持 7 天。本轮未提交推送、重新打包或覆盖发行包。


## 2026-12-03 侧栏账号 ID 展示

PR #9 的会话缓存与目标分支 3173ec9d8 重复。用户授权评论并关闭 PR，账号 ID 展示由当前分支补齐。已在 PR 评论说明缓存重复及格式不兼容、ID 增量单独实现，API 回读确认 closed，评论 ID 为 8aa45ba7c81f21ec445e0fc09872aa070f660211。没有合并该 PR 的第二套缓存。

本轮复用已有 auth.me 请求和正整数账号身份，将字符串 id 加入宿主账号快照；侧栏姓名下展示 ID，完整值加入 title 与 aria-label。旧宿主缺字段、未登录及 ID 缺失不显示占位。退出或换号时清理旧值，签发端拒绝当前身份时移除展示 ID；没有增加资料接口请求，不改变缓存文件、TTL 或加密方式。该请求是现有 SSO 交互的小范围扩展，无新增独立设计。

14 项 Electron 控制器/回环桥接测试和 5 项前端组件测试通过，覆盖姓名为空仍有 ID、资料读取仅一次、签发端拒绝、退出、换号、旧快照晚到及中英文完整悬停/无障碍名称。新增 npm run test:linggan-account 可复验 UI 消费契约。

npm run build（TypeScript 与 Vite）通过，Vite 1m55s；隔离浏览器预览使用真实组件、主题和合成账号，截图确认姓名下的长 ID 省略且不溢出侧栏，无障碍树包含完整 ID。临时预览页面与服务已清理。未重启用户桌面；当前已运行的旧宿主须重启才能向渲染层提供新增字段。本轮基线 3173ec9d8，现有会话缓存测试仍通过，未改变原缓存格式。git diff --check 通过。
