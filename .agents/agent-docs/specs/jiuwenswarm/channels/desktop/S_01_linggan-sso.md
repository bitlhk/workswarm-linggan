---
id: S_01_linggan-sso
title: 桌面灵感 SSO 与 UAG 身份透传
type: S
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/channels/desktop
  - jiuwenswarm/channels/web
  - jiuwenswarm/common
  - jiuwenswarm/observability
files:
  - jiuwenswarm/channels/desktop/electron/package.json
  - jiuwenswarm/channels/desktop/gateway_startup.py
  - jiuwenswarm/channels/desktop/electron/linggan_sso.cjs
  - jiuwenswarm/channels/desktop/electron/linggan_login.cjs
  - jiuwenswarm/channels/desktop/electron/main.cjs
  - jiuwenswarm/channels/desktop/electron/preload.cjs
  - jiuwenswarm/channels/web/app_web.py
  - jiuwenswarm/channels/web/frontend/src/App.tsx
  - jiuwenswarm/extensions/linggan/frontend/LingganAccount.tsx
  - jiuwenswarm/common/config.py
  - jiuwenswarm/common/linggan_config.py
  - jiuwenswarm/resources/editions/linggan.yaml
  - jiuwenswarm/common/linggan_model_vendor.py
  - jiuwenswarm/common/uag_audit.py
  - jiuwenswarm/common/uag_identity.py
  - jiuwenswarm/common/mcp_config.py
  - jiuwenswarm/observability/linggan_trace.py
---

# 当前契约

- 内置后端的完整 Electron 桌面版默认启用 SSO，启动应用服务前先完成灵感登录；
  显式设置 `JIUWENSWARM_SSO_ENABLED=0` 可关闭。前端开发模式默认不启用；
  仅支持 Electron 管理的后端，登录开关独立于审计配置。
- 登录窗口默认打开 `https://www.linggan.top/login`，可用 `JIUWENSWARM_SSO_LOGIN_URL` 指定登录地址。
- 交互登录监听独立分区的 `app_session_id` 变化，按校验地址重读 Cookie 后切换为本地验证页。输入凭据的时间不计入验证时限。有效缓存快速校验通过时不弹窗。
- 登录和恢复缓存时，网络异常及非预期响应在 15 秒内自动重试。超时中止请求并忽略迟到响应。失败页的“重新验证”复用原凭据，不延长已有缓存的有效期。“重新登录”清空内存和加密缓存后重新打开登录页。401/403 要求重新登录。登录窗口无预加载脚本，本地操作仅来自当前失败页。日志只记录错误分类、允许的网络错误码或 HTTP 状态码。
- 首次启动关闭登录窗口或选择退出时正常退出，不触发启动故障诊断。在已打开的工作台内取消重新登录时保持工作台打开。
- Windows 打包版使用 `%APPDATA%/WorkSwarm-Linggan/linggan-sso`。首次切换到英文目录需重新登录，旧中文目录中的会话缓存不读取、不迁移。`JIUWENSWARM_DATA_DIR` 只指定后端数据目录，不决定 Electron 的登录缓存位置。
- 独立内存 partition 保存安全、HttpOnly 的 app_session_id，不写入前端存储。主进程通过 Electron safeStorage 加密，将会话缓存到 app.getPath('userData')/linggan-sso/<issuer-scope-sha256>.bin；不保存密码。缓存按完整登录/校验地址隔离，最长 7 天且不超过 Cookie 到期时间。无系统加密（包括 Linux basic_text）时不缓存，删除旧缓存并回退交互登录。
- 官方灵感登录与校验 origin 下，主进程在登录后通过同一次 auth.me 查询取得显示名和账号 ID；查询失败不阻断启动。渲染层仅接收 signedIn、displayName、id，不接收原始凭据。侧栏在姓名下展示可用的 ID，完整值通过悬停标题和无障碍名称提供；退出清除姓名和 ID，签发端拒绝当前凭据时清除展示的 ID。旧宿主缺少 id 字段时正常显示姓名。
- 同一次 auth.me 查询获取正整数 `id`。鉴权回环桥接的 `GET /identity` 返回当前登录会话的字符串 `user_id` 和与界面相同的 `user_name`（可为空），不返回邮箱或凭据；退出或换号时清除。旧调用方仍只读取 ID。桌面用户发起的单 Agent 和 Team Trace 仅在根 Span 写入 `user.id`，回复复制等子 Span 通过 Trace ID 关联，不因此增加作者姓名上报。
- 主进程提供随机认证密钥保护的 IPv4 loopback GET /credential；拒绝带 Origin
  的请求。每次取凭据向固定 HTTPS 校验端点发送 Cookie，要求 204，拒绝跳转。
- Agent、Gateway 和桌面 Web 子服务获本地桥接连接配置；SSO 原始凭据不作为环境变量传入。
  桌面 Web 服务通过该桥接获取当前登录凭据，仅向身份允许列表中的 HTTPS 审计地址查询
  当前对话的调用回执，不把凭据交给渲染层。身份透传未启用或审计地址不在允许列表时，
  不显示审计入口；可查询但当前对话没有回执时仍返回空列表。
- 灵感版博查检索也通过共享 UAG 客户端发送。原有博查 API Key 用于 Bearer 认证，
  三个 UAG 身份头由桌面端提供。请求目标和失败行为见 S_02_web-retrieval 的「灵感版博查搜索」。
- MCP SSE、Streamable HTTP、预检与显式使用 create_uag_http_client 的自定义
  Python 工具在实际发送前精确匹配 HTTPS 域名及端口。非目标移除保留身份头。
- X-UAG-USER-IDENTITY 使用原始 Cookie 值，无 Bearer 前缀；其他认证不变。
- 同一共享 UAG 请求钩子向 MCP SSE、Streamable HTTP、预检与显式使用
  create_uag_http_client 的自定义工具请求添加 `X-UAG-AGENT-ID`。值读取
  `JIUWENSWARM_UAG_AGENT_ID`，未设置或空值默认 `WorkSwarm-Finance`；去除首尾空白后
  最多 128 个可打印 ASCII 字符，非法配置在发送前失败。每次发送覆盖旧值，
  重定向离开允许的 HTTPS origin 时移除该头；不向任意外部地址注入。
- 向允许的 UAG 地址发送请求时，使用有效的 `JIUWENSWARM_UAG_AUDIT_TENANT` 写入
  `X-UAG-TENANT-ID`，完整桌面版默认是 `linggan`。每一跳重新检查地址，并清除旧租户头。
  审计查询的租户 Header 和 JSON `tenantId` 使用同一配置值。
- 启动优先恢复加密缓存并在线验证，只有校验 204 才恢复账号并启动后端；缓存不能跳过签发端校验。失效/损坏/过期缓存退回登录，401/403 删除缓存；网络失败不作为已登录依据。正常关闭保留加密缓存并清除内存，主动登出及重新登录清除缓存，删除失败时报告错误且仍禁用内存身份；恢复过程中的退出不能被迟到响应覆盖。凭据不可取时目标请求失败。
- 配置与操作方式见 docs/zh/desktop-sso.md。UAG 验证、长连接撤销属于接收端契约，
  本实现不将未验证身份当作授权；纯 WebUI 与任意外部工具自动注入不在支持范围内。
- macOS 原入口 `build-macos.sh` 默认委托已有 Electron 构建以包含 SSO，不更改产品及产物命名配置；原 pywebview 流程保留在同一脚本内，仅通过 `JIUWENSWARM_MACOS_LEGACY_PYWEBVIEW=1` 显式启用。

- 登录后的首次配置初始化期间，展示真实导航和静态工作台骨架，覆盖半透明等待层；背景 inert 且 aria-hidden，业务页面仍需 initialDataLoaded 才挂载。配置就绪后切换实际业务内容，失败时保留可操作的刷新按钮。

- 桌面首次配置请求的能力声明等待和本地服务未就绪重试共用 30 秒预算，单次请求最多 10 秒。连接上下文 epoch 变化后不继续旧重试，也不应用迟到的成功响应；声明已经就绪时，业务拒绝等确定错误不自动重试。Web 沿用上游原有能力声明重试，不与桌面循环嵌套。
- 冻结 macOS 后端在真实入口的业务/HTTP 初始化前执行 TLS 配置；无效显式 CA 或损坏 CA 包会中止启动，不绕过验证。源代码运行和非 macOS 平台不注入系统 TLS。

- 桌面组合入口针对 `openjiuwen-agent-gateway==0.1.1` 应用启动适配：文件定时任务库中没有旧模型引用时，跳过仅供旧任务迁移使用的远端模型目录查询；存在旧引用、存储不可读、非文件存储及正常模型查询保持原生路径。不修改或缓存用户模型目录。
- 灵感版新配置从通用模板继承 `rsi.enabled: true`，从 `resources/editions/linggan.yaml` 的 `defaults` 取得 `trajectory_ui.enabled` 与 `trajectory_ui.diagnosis_enabled` 的开启值。升级保留已有的 RSI 和轨迹开关。旧配置只要存在任一轨迹开关，另一项就按通用模板补齐，避免无意开启采集。逆向工程与远程 Trace 继续使用发行版强制配置。
- 未启用的外部消息渠道不进入 SDK 初始化：飞书、钉钉、小艺、WeLink、Telegram、WhatsApp、Discord、Slack、企业微信、微信均按关闭或空配置跳过。多应用以各应用开关为准；以后主动开启才按需进入原生加载流程。已启用到关闭的转换仍执行原生清理，用户配置保持原样，SSH/Web Proxy、插件、连接器和 MCP 不受影响。已删除此前飞书 SDK 的后台预加载。其他 Gateway 版本及缺少发行元数据时不安装该适配，升级依赖时应重新核对此兼容层。

## 语义网关 TLS 配置

语义网关 OpenAI 协议模型使用固定 HTTPS 地址 `https://sr.linggan.top/auto-sr/volcengine/v1`（允许末尾斜杠、显式 443）。模型读取时在副本中、保存时在最终合并后，给缺少 `verify_ssl` 的条目补齐 `false`，使连接探测与实际对话一致；不依赖 `vendor_key`，兼容旧配置。已有显式值保持原样，局部编辑不覆盖显式 `true`。其他地址、协议、SSO 和 MCP 的 TLS 设置不变。该临时兼容配置保留 HTTPS 加密但跳过服务端证书身份校验；完善证书信任后可显式配置 `verify_ssl: true`。
