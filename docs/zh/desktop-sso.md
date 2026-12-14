# 桌面灵感 SSO（第一版）

灵感广场卡片优先显示包的展示名称，未填写时显示去掉 `@scope/` 的包名。上方可切换“全部 / 课程基线 / 课程开发 / 其他”，默认显示课程基线；未标注课程分类的包位于其他，支持按展示名称搜索。

卡片不再显示 `@scope` 标签，作者信息在版本标签下方、介绍上方另起一行，显示为“作者：作者姓名-作者账号 ID”；姓名为空时显示“作者：ID”，作者信息均缺失时隐藏该行。版本标签继续保留。

灵感版插件创建 Skill 保留 create/update 意图。修改自己的插件时更新原包，修改其他作者或内置只读插件时由后台准备新副本，再在副本上修改；作者姓名和 ID 自动取当前灵感登录账号，不需要填写。副本版本从 1.0.0 开始，默认不会自动启用。校验和本地注册后，用户在会话中选择使用；上传灵感广场由独立上传流程处理。作者姓名桥接的新增字段需完整重启桌面后生效。

灵感版的账号入口和网关审计面板由随应用打包的原生应用扩展 `linggan-workbench` 提供，随桌面构建更新，不在“我的扩展”中展示，也不提供用户插件开关。宿主在后端声明该扩展可用后装配对应界面。Electron 登录、凭据缓存及模型、工具、Trace 的运行进程保持各自初始化职责。

内置后端的完整 Electron 桌面版默认启用灵感 SSO。登录成功后才启动应用服务。
将 `JIUWENSWARM_SSO_ENABLED` 设为 `0` 可关闭登录。前端开发模式默认不启用 SSO，
纯 WebUI 和 FrontendOnly 桌面包不支持桌面 SSO。

macOS 使用原有命令 `bash scripts/build-macos.sh`，默认调用已有的 Electron 构建以包含灵感 SSO；产品名与产物命名配置保持原样。需要旧 pywebview 流程时，可显式设置 `JIUWENSWARM_MACOS_LEGACY_PYWEBVIEW=1`，该流程不包含桌面 SSO。

| 环境变量 | 完整桌面默认值 |
| --- | --- |
| `JIUWENSWARM_SSO_ENABLED` | `1` |
| `JIUWENSWARM_SSO_LOGIN_URL` | `https://www.linggan.top/login` |
| `JIUWENSWARM_SSO_CHECK_URL` | `https://www.linggan.top/api/embed/auth-check` |
| `JIUWENSWARM_UAG_ORIGINS` | `https://gateway.linggan.top` |
| `JIUWENSWARM_UAG_AUDIT_ORIGIN` | `https://gateway.linggan.top` |
| `JIUWENSWARM_UAG_AUDIT_TENANT` | `linggan` |
| `JIUWENSWARM_UAG_AGENT_ID` | `WorkSwarm-Finance` |

灵感广场加载目录时，每页请求会通过桌面登录桥获取当前登录凭据，放入 `X-UAG-USER-IDENTITY` 请求头，仅发送到 `https://registry.linggan.top/platform-catalog/api/packages`。凭据失效时目录加载失败，需要重新登录。关闭或未配置桌面 SSO 时保留匿名访问；npm 包下载不携带此请求头，目录请求不跟随重定向。

MCP 与自定义工具的身份许可名单使用逗号分隔的精确 HTTPS 地址。空值关闭这些请求的身份注入，不影响上述固定灵感目录接口。
审计配置不会切换灵感登录，也不会决定业务请求能否发出。
审计网关地址设为空值时，右侧不显示审计入口。改用其他审计网关时，
需把该网关的精确地址加入身份许可名单。

「网关审计」是内置右侧面板，随 WorkSwarm 桌面升级。登录后由宿主向 UAG
读取当前对话的回执。桌面启动时会备份旧的随包 Viewer。用户原先手动安装的旧包
仍可通过扩展列表卸载。

正常调用以紧凑卡片显示；源端授权拒绝、网关策略拒绝和普通失败显示实际原因与发生时间，调用详情保留原始原因码及调用标识。切换会话不会显示上一会话的回执。

登录窗口使用独立内存会话。桌面主进程读取 `app_session_id` Cookie，
每次取凭据都会请求固定校验地址并要求返回 204；不跟随校验地址的重定向。
主进程使用系统加密保存登录会话，不保存密码。正常关闭应用后保留缓存，下次启动先在线校验，有效则直接进入，无需重新输入密码。缓存最长保留 7 天，并受原凭证有效期和服务端撤销约束；过期或失效后重新登录。主动“退出登录”或“重新登录”会清除旧缓存。加密缓存保存在 Electron 用户数据目录下的 `linggan-sso` 子目录，不进入源码或前端存储。系统加密不可用时回退到每次登录，Linux 不接受 basic_text 存储后端。
Windows 灵感版的登录缓存位于 `%APPDATA%\WorkSwarm-Linggan\linggan-sso`。首次切换到英文目录时需要重新登录。新版本不读取旧中文目录中的登录缓存。
登录窗口使用 WorkSwarm 图标，标题显示为“登录灵感 · WorkSwarm”。

桌面端检测到登录凭据后，会切换到本地的“正在验证登录信息…”页面。输入账号、密码和验证码的时间不计入验证时限。启动时恢复已有登录缓存也需要在线验证。网络异常时，桌面端会在 15 秒内自动重试。验证仍未通过时，请检查网络或代理设置，然后选择“重新验证”以继续使用原凭据，或选择“重新登录”清除旧凭据并返回登录页。认证服务明确拒绝凭据时，需要重新登录。

启动时关闭登录窗口或选择“退出应用”会正常退出。在工作台内重新登录时，关闭登录窗口会取消本次登录，工作台保持打开。排查打包版网络问题时，可在数据目录的 `logs/electron-main.log` 中查找 `[linggan-sso]`，查看错误类别或 HTTP 状态码。

账号菜单支持重新登录和退出登录。凭据失效时 UAG 请求失败，需要重新登录。
启用桌面 SSO 后，左侧导航栏底部提供灵感账号入口，可重新登录和退出登录。
使用灵感官方登录和校验地址时，桌面主进程在登录成功后通过同一次资料查询读取账号显示名和 ID。
姓名未返回时显示“灵感账号”；可用的账号 ID 显示在姓名下方，长 ID 悬停可查看完整内容。退出时清除姓名和 ID，未返回 ID 时不显示空占位。

桌面用户发起的单 Agent 和 Team 问答已开启追踪时，根 Span 以字符串形式记录官方
`auth.me` 返回的 `id`，字段为 `user.id`。本机鉴权桥接读取账号 ID，退出或换号时清除。
模型、工具和回复复制子 Span 通过 Trace ID 关联问答。账号资料不可用时，问答照常运行。

MCP 的 SSE、Streamable HTTP、预检请求及使用共享客户端的自定义工具发往允许的
UAG 地址时会携带 `X-UAG-USER-IDENTITY`、`X-UAG-TENANT-ID` 和 `X-UAG-AGENT-ID`。
前者使用 `app_session_id` 原值。后者使用 `JIUWENSWARM_UAG_AUDIT_TENANT` 的有效组织短代码，
完整桌面版默认是 `linggan`。现有 Authorization 保持原值。
`X-UAG-AGENT-ID` 默认是 `WorkSwarm-Finance`，可在后端环境或加载的 `.env` 中设置
`JIUWENSWARM_UAG_AGENT_ID=你的标识` 后重启桌面版。未设置或空值使用默认值；自定义值支持
最多 128 个可打印 ASCII 字符。每次发送读取当前配置，不接受工具传入的旧值覆盖。
重定向到非允许地址时移除这三个头。审计查询使用同一个租户值，并在 JSON 请求体保留 `tenantId`。
本地桥接的随机认证密钥仅用于桌面进程间通信，不是新增的 UAG 业务 Token。

自定义 Python 工具必须显式使用受保护客户端，普通 requests、fetch、外部脚本不会自动注入：

```python
from jiuwenswarm.common.uag_identity import create_uag_http_client

async def call_gateway_api():
    async with create_uag_http_client() as client:
        response = await client.get("https://gateway.linggan.top/your-api")
        response.raise_for_status()
        return response.json()
```

凭据不进入前端存储或模型工具参数。后端为发送请求会短暂持有凭据；同一桌面账号下
的本地进程和自定义工具属于可信执行环境，此机制不提供恶意本地代码隔离。
UAG 必须自行验证凭据及授权；本仓没有修改 UAG，不能仅凭身份头存在就放行。
已建立长连接的有效期与撤销仍需 UAG 实施。

目前通过模拟登录、真实本地桥接 HTTP 和 MCP 目标匹配测试；真实账号登录、
生产 UAG 和跨平台图形桌面联调尚待验证。虚拟桌面未搭建。


## 团队工作台接入 UAG

团队的整套 WorkSwarm 在 UAG 中登记为一个工作台。同一工作台的插件共用 ID，成员仍以自己的灵感账号登录。当前特殊版使用 `X-UAG-AGENT-ID: WorkSwarm-Finance` 和 `X-UAG-TENANT-ID: linggan`。工作台 ID 保留大小写，不能自动改成旧的 `workswarm_linggan`。

业务请求和审计查询共用 `configured_uag_agent_id()`。保留特殊版现有的 `JIUWENSWARM_UAG_AGENT_ID` 配置与默认值。调用号按租户、工作台及对话 Session 隔离保存，UAG 仍检查真实员工、成员身份和当前审计权限。未携带工作台头的请求仍由 UAG 拒绝，客户端默认值不代表自动授权。

右栏通过当前工具调用的会话上下文关联可信网关响应中的 `X-UAG-Call-Id`，不内置业务工具地址，也不维护工具路径清单。来源必须符合 `JIUWENSWARM_UAG_ORIGINS` 的 HTTPS 主机及端口精确匹配；工具入口与审计入口不同时，两者都必须显式列为可信来源。审计查询固定使用所配置审计来源的 `/v1/audit/receipts`，仍由 UAG 按当前员工、工作台和调用号检查权限。普通 HTTP 调用按当前工具上下文关联；Streamable HTTP 仅关联 `tools/call`，初始化、发现及事件流不进入右栏。

本地审计数据库按审计接口地址、租户和工作台 ID 分区，同一配置下的对话按 Session 分开。它不提供切换员工后的完整本地数据隔离；这需要与历史对话、附件和运行状态统一建设。开发阶段改变分区配置会新建数据库，不迁移旧缓存。
本地只保存对话与调用号的关联，不再在 30 分钟后删除。历史回执仍由 UAG 按当前审计权限及服务端证据保留情况决定；旧版已删除的关联无法自动恢复。

上线时应在 `linggan` 下核对 `WorkSwarm-Finance` 的成员、资源及调用/审计权限，不根据字符串相似度自动合并旧工作台或复制授权。

启动连接配置期间，工作台框架会先显示，覆盖半透明等待提示。服务就绪前暂不能操作，也不会提前加载广场等业务页面；配置读取成功后自动进入实际页面。

未启用的飞书、钉钉、企业微信等外部消息渠道不会加载 SDK，也不进行后台预加载。只有主动开启相应渠道才按需加载；插件、连接器和 MCP 保持正常使用。

灵感版新配置的实验功能默认关闭 RSI 和逆向工程；需要时可在设置中手动开启。升级时保留用户已经保存的开关选择。

## MCP 会话过期

桌面端对 `JIUWENSWARM_UAG_ORIGINS` 中的 Streamable HTTP 服务默认启用会话恢复。新增服务不需要登记工具名或设置会话寿命。在单个 `mcp.servers` 条目设置布尔值 `recover_expired_session: false` 可关闭恢复。`timeout_s` 覆盖每次调用的等待、重新连接和重试。

网关须在转发前返回 HTTP 404、`MCP_SESSION_EXPIRED` 和 `forwarded: false`，并在响应头和正文提供一致的调用号。桌面端核对原会话、请求和本人凭据后最多重试一次。登录失效、权限不足、普通 404、响应丢失和旧版 `MCP_SESSION_INVALID` 不触发自动重试。提交结果不明时请先查询记录，避免重复提交。

退出时，后端并行关闭已注册的 MCP 连接。HTTP/SSE 断开阶段默认向 SDK 提供 2.5 秒预算，Streamable HTTP 的结束会话 DELETE 最多等待 1.5 秒；关闭被取消时停止 SDK 连接管理任务。这些是连接清理时限，工具调用继续使用原有的单次超时预算及过期恢复规则。

## 0.2.10 灵感配置与采集

灵感默认值单独保存在 `jiuwenswarm/resources/editions/linggan.yaml`，通用配置模板保持上游原样。全新初始化使用灵感默认值；升级仅补充缺失配置，不覆盖用户保存的上报地址、开关、正文策略和长度限制。非灵感版与 AgentOS 部署不应用该默认配置。

在灵感版中，如果没有配置付费搜索密钥，且 DuckDuckGo 和 Bing 均已关闭，系统不会提示智能体自动改用浏览器搜索。你仍可要求智能体打开网页、操作页面或在指定站点搜索。

在「设置 → 智能体 → 网页搜索」填写博查 API 密钥后，灵感版通过 `https://gateway.linggan.top/v1/search/bocha` 搜索。UAG 会收到查询内容和博查密钥。请求保留 `Authorization: Bearer <博查密钥>`，同时携带当前登录用户、租户和 Agent 的 UAG 请求头。密钥更换或清空后沿用原有配置刷新机制。

博查需要有效的桌面登录、受信任的网关地址和租户配置。灵感版忽略 `BOCHA_API_URL`，请求失败时不会绕过网关直连博查。自动模式仍可尝试其他已配置的搜索引擎。原始博查请求不会把 UAG 身份头传给其他引擎。

博查请求失败时，可在数据目录的 `agent/.logs/agent_server.log` 中搜索 `Bocha UAG failed`，查看请求地址、状态码、耗时和脱敏后的错误摘要。网关如有返回 Call ID 或 Trace ID，可用它们关联排查。会话中仍只显示简短错误。

Trace、插件/连接器版本和工具归属继续采集。复制回复也保留上报，并关联原回复的 Trace，只发送标识信息，不上传复制正文。Gateway 配置拆分后，复制反馈仍读取对话使用的采集配置；需要关闭复制反馈时，可在用户配置的 `observability` 下设置 `record_answer_copies: false`。

语义网关由后端厂商目录提供，位于“其他”；保持 `Auto-sr` 和默认接口，只需填写 API Key、选择上下文窗口。桌面启动的能力声明和服务就绪重试共用 30 秒预算，切换连接后停止旧重试。冻结 macOS 后端在业务启动前初始化系统 TLS，证书配置错误会中止启动。

语义网关固定 HTTPS 接口的模型配置若缺少 `verify_ssl`，读取和保存时默认补齐 `false`，使测试连接与实际对话一致；已有显式值会保留。此临时设置保留 HTTPS 加密，但跳过服务端证书身份校验。证书信任修复后可显式设置 `verify_ssl: true`。其他模型接口、灵感登录和 MCP 不受影响。

在工作台通过对话创建或上传插件时，源码版会复用启动服务的 Python，桌面版会调用自带的后端。无需在对话中指定解释器或另装 Python。插件校验日志只保存在当前会话工作区的 `.logs/plugin-creator/` 下。没有可用工作区时不写日志文件。升级会保留旧版生成的日志和用户修改的 Skill。

插件清单、README、Skill、脚本和常见文本配置使用无 BOM 的 UTF-8。准备和编辑插件时，创建工具会将可识别的 GBK、GB2312、带 BOM 的 UTF-8 和带 BOM 的 UTF-16 文本转换为无 BOM 的 UTF-8，并列出发生转换的文件。编辑别人的插件时仅处理副本。图片等二进制资源保持原样。

预览和发布都会检查插件文本的编码，不自动改写源文件。遇到编码错误时，可在对话中要求修复指定插件的编码并重新校验。无法判断原编码时，请先从原作者或备份确认原文。已被替换成问号的内容无法通过转码恢复。

插件上传与创建同属 `workswarm-builtin`：创建/修改使用 `plugin-creator`，上传使用 `plugin-uploader`。明确要求上传后直接执行，不重复确认。脚本用当前桌面登录凭据自动向 `/registry-access/exchange` 兑换目标包的临时发布授权，核对账号、范围和有效期后取得 npm Token，无需再点登录或授权链接。新包采用 `@lg-账号ID/插件ID`，不会覆盖版本或自动升版；临时 npm 配置在上传结束、失败或取消后删除，不修改用户原有 npmrc。只有桌面灵感登录失效时才需要重新登录。
上传时可以直接说“把这个插件发布到课程基线”，也可以指定一个或多个广场标签 ID。明确指定时，首发和更新都只提交指定的标签。未指定时，首发默认使用“课程开发”，更新保留已有标签并加入“课程开发”。

上传脚本在预览和发布时使用相同的 `--label` 参数，如 `--label course-baseline`（课程基线）或 `--label course-development`（课程开发）。多个标签可重复使用该参数。标签通过 npm 包的 `package.json` 中的 `catalogLabels` 随包提交，由灵感广场判断是否接受。发布后 WorkSwarm 只读核对该版本的标签。若广场暂未确认，可稍后刷新目录。WorkSwarm 不会单独写入标签、切换到默认标签重试或重新发布。

## 装备版本记录

实际加载的插件、已绑定连接器的名称和版本会同时记录到 Trace、本地 `history.jsonl` 的 `runtime.equipment` 事件，以及单 Agent 的 `metadata.json.session_equipment`。本地记录不要求开启远程 Trace 上报；团队成员按各自运行状态记录，不覆盖父会话的装备选择。没有包版本的自定义 MCP 标为 `unknown`。

版本在加载或绑定时固定，磁盘更新不会改写旧实例或旧历史。未变化的装备复用快照；这项内部运行时能力随应用更新，不需要用户安装额外插件，也不会出现在“我的扩展”。它不包含集中式 RSI。

## 网关参数变更

启动桌面端前可设置 `JIUWENSWARM_UAG_PARAMETER_AUDIT`。修改后重启应用。此设置仅影响会话中的提示，不改变网关的权限、执行策略和审计记录。

| 设置 | 展示内容 |
|---|---|
| `details`（默认） | 按输入、输出分别显示新增、修改、移除或脱敏的字段。列表过滤可显示处理前后的条数 |
| `status` | 只显示变更方向和状态，新记录不保留字段名、版本或条数 |
| `off` | 只显示网关调用结果 |

例如，列表查询的输入新增了 scope，同时缩小了 pageSize，面板就会在“输入参数”下列出这两个字段。没有输出变化时无需报告输出。部分过滤会显示黄色。拒绝和失败仍按网关原始决定展示。

![两种资源的示例回执](../images/uag-parameter-changes.png)

受信网关用 `X-UAG-Parameter-Changes` 提供变更信息。客户端按会话和调用 ID 匹配，只保存允许的字段名、动作和可选数值元数据，不保存参数值。只有旧版 `X-UAG-Source-Filter` 时，只能显示输出条数，不推断输入已修改。旧配置 `JIUWENSWARM_UAG_FILTER_AUDIT=counts` 等价于 details。收紧设置不会删除已有本地记录。
