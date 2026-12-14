---
id: F_20261208_1907_linggan-0210-migration
title: 灵感能力迁移到 WorkSwarm 0.2.10
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/agents/harness/common/rails
  - jiuwenswarm/channels/desktop
  - jiuwenswarm/channels/web
  - jiuwenswarm/common
  - jiuwenswarm/observability
  - jiuwenswarm/server/runtime
  - scripts
files:
  - jiuwenswarm/agents/harness/common/rails/browser_task_prompt_rail.py
  - tests/unit_tests/agentserver/test_browser_search_fallback_prompt.py
  - tests/unit_tests/agentserver/test_system_prompt_restructure.py
  - scripts/build-electron-exe.ps1
  - scripts/build-electron-exe.sh
  - scripts/installer-electron.iss
  - jiuwenswarm/channels/desktop/electron/package.json
  - pyproject.toml
  - scripts/build_config.py
  - jiuwenswarm/channels/desktop/gateway_entry.py
  - jiuwenswarm/channels/desktop/gateway_startup.py
  - jiuwenswarm/channels/desktop/electron/main.cjs
  - jiuwenswarm/channels/desktop/electron/preload.cjs
  - jiuwenswarm/common/linggan_updater.py
  - jiuwenswarm/common/linggan_config.py
  - jiuwenswarm/common/linggan_model_vendor.py
  - jiuwenswarm/resources/editions/linggan.yaml
  - scripts/jiuwenswarm_exe_entry.py
  - jiuwenswarm/server/runtime/marketplace/npm_plugin_source.py
  - jiuwenswarm/server/runtime/extension_package_manager.py
  - jiuwenswarm/observability/equipment.py
  - jiuwenswarm/server/runtime/session/session_history.py
designs: []
design_note: 用户在本次会话确认从指定上游提交建立独立分支，逐模块迁移、复用上游能力和测试；不建立额外审批门槛。
---

# 灵感 0.2.10 迁移实施与验收

## 1. 范围与维护

分支 `feat/linggan-0.2.10` 从上游 `22f9c64a985baa1f3b2f31ddd3fde987364009b2`
建立，Python 分发版本保持 0.2.10。迁移来源为原 `release-linggan`
`a0a9b56082fb56c92a131dabda12c6e543ff6c6d`，并纳入 PR #12 的装备可追溯能力。
原版 0.2.9 `0216a09017d2fadd0df8326bab07d91dfb495316` 仅用来识别下游净改动，
不把旧版文件树或全部历史修复覆盖到新版。

独立 worktree、独立 `.venv`，不改写用户现有会话与桌面运行环境；本阶段不发布安装包，
不修改 `release-linggan`，不自动推送。现有灵感发行号暂保留 0.0.2；下一次实际发布
的灵感编号单独确定，不冒用现有 0.2.9 安装包作为升级验证结果。

## 2. 能力与验收边界

| ID | 能力 | 迁移和复用决策 | 验收 |
|---|---|---|---|
| LG-01 | SSO、账号姓名/ID、凭证缓存 | 保留独立 `linggan_sso.cjs`；主进程/preload 最小接入，同时保留上游 presentation、应用市场窗口和 launch ID | 登录/缓存/登出隔离、IPC 拒绝非主窗口、账号前端测试 |
| LG-02 | 语义网关、UAG 请求身份、审计、会话恢复 | 独立 common 适配；保留目的地址逐跳校验，不修改依赖仓源码 | 工号、用户/Agent/租户请求头、重定向、审计归属及受控会话恢复测试 |
| LG-03 | 灵感广场、npm 导入、安装/更新状态 | 灵感目录与下载在独立数据源；复用上游安装、连接器检查、失败回滚和系统插件冲突提示 | 固定版本下载、来源记录、安装/升级/回滚和卡片状态测试 |
| LG-04 | 扩展开关与默认值 | 用户明确选用 0.2.10 原生 `default_enabled`、`draftDisabledPlugins` 机制；移除旧版安装即默认开启逻辑 | 原生默认插件/显式禁用/发送参数一致性回归 |
| LG-05 | Trace、装备版本、本地历史、复制反馈 | 复用上游统一 observability 配置和 Core Rail；本地审计经新版历史提交链路 | 真实插件/工具/MCP/OTLP；关闭导出仍记版本；审计不计消息 |
| LG-06 | 独立版本、GitCode 更新入口、CI 发布、双端打包 | 复用新版 build_config、桌面 Gateway 配置准备、POSIX helper；只补灵感元数据与资源 | 版本一致、更新来源、发行资产校验、macOS/Windows 入口契约 |
| LG-07 | 启动等待、透明骨架、会话回复展示 | 保留新版客户端上下文/epoch 和配置初始化；启动等待包装器与独立视图接入 | 配置就绪才挂载业务，错误可重试；聊天历史恢复与复制反馈测试 |

## 3. 依赖与上游复用

LG-01 提供 LG-02 的账号桥接；LG-02 与 LG-03 可独立测试；LG-04 使用上游装备状态。
LG-05 需要 LG-03 的真实加载入口，LG-06 汇合桌面资源，LG-07 保留主线初始化时序。
当前由同一实现者顺序推进，不启动并行代理。

直接使用上游版本，不搬回旧补丁的范围：

- 历史恢复统计/分页与 Worker 进程身份校验。
- 冻结 Python 启动语义和 POSIX shell helper 的既有修复。
- 新版插件默认值、会话开关、内置记忆插件的 `memory_context` 生命周期。
- 统一 `observability` 配置；旧 `team_observability` / `agent_observability` 不重新引入。
- 客户端声明与上下文 epoch、应用市场和 presentation 桥接接口。

拒绝直接合并旧版整棵树，因为共同祖先过早会重新引入大量回补与已退役入口；
拒绝仅把旧代码搬到独立目录却仍覆盖新版生命周期。没有稳定公开接口的 HTTP
传输适配保留在命名明确的模块并通过目标依赖版本测试，不声称已完全消除补丁。

## 4. 开发进展与证据

| ID | 状态 | 已验证事实与剩余项 |
|---|---|---|
| LG-01 | 已迁移、实机待验 | Electron SSO/编辑菜单与账号 UI 回归通过；真实登录和 macOS 实机不在本次自动化证据内 |
| LG-02 | 已迁移 | 目标依赖环境 94 项身份/审计/恢复/语义网关测试通过；未向真实业务 MCP 发送调用 |
| LG-03 | 已迁移 | 安装来源、目录、版本和 TLS 综合回归 97 项通过；npm/发行等集中回归 127 项通过 |
| LG-04 | 复用上游 | 原生会话扩展挂载 47 项、TTSE 前端 4 项通过；旧版全开代码已移除 |
| LG-05 | 已迁移 | 真实 Core 插件/工具/MCP/OTLP 等 57 项通过；新历史提交路径已适配；按用户要求不迁移自定义 Trace RSI |
| LG-06 | 已迁移、安装包待验 | 当前为 0.2.10-linggan-0.0.2；更新器隔离后发行/更新 135 项通过；未执行 CI 或生成新安装包 |
| LG-07 | 已迁移 | 保留原生初始化；配置 callback 7 项通过；最终 Vite 生产构建通过；中英文测试数据预览已核对 |


环境：Windows / CPython 3.11.16；`uv sync --group test` 使用上游锁定的
Core Git 提交 `405f42082e971f22eaa0dce205c5a25693e28dcc`。
测试记录不得使用旧 Conda 环境 0.2.9 的结果冒充新版；未运行格式化、静态检查。


## 5. 功能必要性判别

用户补充要求迁移时重新判断功能必要性。迁移标准是当前需求与上游缺口，不能以旧版存在作为理由。

| 范围 | 判定 | 理由及处理 |
|---|---|---|
| 旧版默认全开插件 | 不迁移 | 上游已有包默认启用和会话开关；用户明确选择上游策略 |
| 旧聊天布局、响应式宽度补丁 | 不迁移 | 不属于灵感能力，保留新版 UI |
| 旧历史恢复、Worker 身份、冻结启动、POSIX helper 修复 | 不迁移 | 复用新基线已有实现，避免覆盖新生命周期 |
| SSO/账号与 UAG、语义网关身份 | 保留 | 指定登录服务、网关和身份协议仍是灵感集成需求 |
| 灵感广场/npm 来源记录 | 保留适配 | 上游安装器已有检查和回滚；只补平台目录与来源，不另建安装器 |
| 版本与 GitCode 发布渠道 | 保留独立适配 | 上游渠道不能代表受限的灵感发行仓；独立 linggan_updater 继承上游服务，在 Gateway 组合入口接入；通用 updater.py 原样保留 |
| 装备 Trace/本地版本历史 | 保留 | 实际加载版本和工具归属仍用于集中分析；复用 Core Span，不重复创建工具 Span |
| UAG 审计面板 | 条件保留 | 展示网关回执而非重复本地轨迹；只有允许的身份/审计配置就绪时显示 |
| 自定义 Trace RSI | 不迁移 | 用户明确不需要该优化能力；移除扩展、Skill、候选验证器、专用打包/真实模型评测脚本和集成测试。Trace 上报、插件/连接器版本和工具归属继续保留，上游内置 RSI 不修改 |
| 启动等待 | 最小补充 | 原生能力声明/epoch 重试保留；只补本地服务 warming/超时短期重试和静态透明骨架，不提前挂载业务 |
| MCP 关闭保护 | 保留、受依赖约束 | 当前 Core 默认 disconnect 可无限等待，需保留有界 DELETE/取消退出保护；升级依赖时重新验证，不能永久照搬 |

## 6. 验证限制与交付状态

- 自动化使用独立测试目录及合成输入；浏览器使用 fixture 数据，不代表真实 SSO、网关、GitCode 权限或用户会话的联调。
- Windows 原生包管理器的 5 项路径断言在原始 HEAD 模块上同样失败（扩展路径 `\\?\` 与普通路径比较）；没有改动产品路径语义来迎合测试。
- 最终针对 MCP 关闭、历史准备/提交、装备元数据/分叉、流式响应、插件管理的综合回归为 397 passed、1 skipped、6 deselected（67.01 秒），进程正常退出。排除项为上述 5 项路径断言与 Windows 元数据并发 replace 用例；本地/npm/灵感三种导入来源均覆盖未知连接器失败后的目录与市场记录回滚。
- 早期混合入口回归虽有 141 项断言通过，进程退出清理曾出现安装报告锁占用，因此不记作整组成功；最终重跑未复现，根因未确认，不以此增加无关生命周期补丁。
- 设置面板已有测试拒绝源码中的 enterprise 字样，上游未修改的注释也触发该断言；不删除产品注释来制造通过结果。
- 未运行格式化和静态检查；Vite 验证是实际打包，不含 TypeScript 静态检查。
- 未推送、未创建迁移 PR、未修改原工作区或现有桌面。双端安装包与真实账号验收在发布前完成。


## 7. 按用户要求排除自定义 Trace RSI

本轮用户明确要求不向新版迁移自定义 Trace RSI，并再次确认保留 Trace 上报与插件版本记录。
已删除本次迁入且未提交的 `jiuwenswarm/extensions/trace_rsi/`、
`scripts/package_trace_rsi.py`、`scripts/evaluate_trace_rsi.py` 和
`tests/integration/test_trace_rsi.py`。旧分支中的原始提交保持不变。

Trace 来源/身份、复制反馈、实际启用组件版本、工具归属、本地装备事件与快照仍保留。
上游内置 Harness RSI 及其加载版本采集不属于此次删除范围。
删除前后对保留的观测与历史核心文件计算摘要，确认未改变；重新执行装备与来源回归，19 项通过（8.86 秒），覆盖真实 Core 插件、工具、MCP、OTLP 及本地版本记录。全仓受管源码与脚本未剩余自定义 Trace RSI 引用，仅本记录保留排除说明。
此前自定义 Trace RSI 的 17 项测试结果只属于已撤出的迁移候选，不作为当前交付能力。

## 8. 四项收敛修复与复制反馈保留

用户确认修复复查中的四项问题，并明确复制反馈上报是重要能力、必须保留。

1. macOS TLS：原迁移遗漏了真实启动调用。现在冻结入口在业务/HTTP 初始化前调用 TLS 配置；验证器在冻结模式只检查初始化结果，不替应用补做注入。实际入口测试用受控 TLS 初始化替身检查调用和失败传播；Windows 无法代替 macOS 原生信任链与安装包验收。
2. 语义网关：预设移到 `linggan_model_vendor.py`，在 Gateway 和模型客户端组合入口注册。前端只消费 `vendors.list` 的数据，保留“其他”分组和简化表单，不再自带地址/模型预设。Gateway 0.1.1 没有公开注册 API，索引适配集中于一个模块；不修改依赖源码，版本升级需复验。
3. 启动重试：桌面声明等待和 backend warming 使用同一 30 秒预算，单次请求最多 10 秒；上下文变化停止重试并丢弃迟到结果。Web 沿用上游逻辑，桌面不再嵌套进入该递归循环。
4. 采集默认值：恢复上游 `resources/config.yaml` 原样，灵感值置于 `resources/editions/linggan.yaml`。只在初始化和原生迁移模板合成时应用；旧段先迁移、用户值始终优先，AgentOS 与无关模板不覆盖。

复制反馈适配 Gateway/AgentServer 配置拆分，路由配置没有观测段时读取实际 Swarm 对话配置。通过真实 WebChannel、应用扩展加载器和本地 gRPC Collector 验证发送、Trace 关联及访问拒绝；测试关闭 WebChannel 以释放原生扩展宿主的报告锁，不再在断言通过后清理失败。显式关闭复制反馈仍有效。

本轮验证（Windows / Python 3.11.16，目标依赖未变）：

| 范围 | 结果 |
|---|---|
| 实际冻结入口 TLS 与证书配置 | 8 passed |
| 灵感配置初始化/用户优先级、原生厂商目录与两种 Gateway 入口 | 10 passed |
| 复制反馈真实 Collector、装备版本、Trace 来源 | 23 passed，进程正常退出 |
| 原生配置迁移/初始化/观测映射/POSIX 入口 | 29 passed、9 skipped（Windows 平台跳过） |
| 启动预算、上下文失效与 App callback | 11 passed |
| 模型设置/通道适配与名称 | 37 + 6 passed |
| Vite 生产构建 | 通过，1 分 14 秒；未运行静态检查 |
| 完整设置面板套件 | 75 passed、1 failed；上游未修改的 usePluginSettings.tsx 注释含 enterprise，触发既存命名断言 |

浏览器加载原生后端厂商目录生成的测试数据，核对中英文简化模型表单、“其他”分组、上下文选择及保存结果（Auto-sr、指定接口、512K）。这是本地预览，未使用真实 API Key，也未发送模型请求。真实 macOS 打包/信任链和真实 SSO/业务接口仍需实机验收。

## 9. 桌面启动等待的后台排查与修复

本节记录上一轮修复与验证，飞书后台预加载策略已被第 10 节的按需初始化替代。

用户要求停止界面操作，从后台解决读取配置等待过久。本节仅使用进程、日志、调用栈和真实 WebSocket 查询取证。

- 原启动日志中，Gateway 连接 AgentServer 后至 runtime_config_loaded 相隔约 37.6 秒。启动代码无条件发送 `gateway-cron-migration` 的 `models.list`，该方法经过 Runtime admission，必须等待 Worker 完整加载，即使文件定时任务库没有需要迁移的旧引用。
- 消除上述等待后，实测首次配置仍可能超时。两份 py-spy 调用栈确认 Gateway 主线程位于 `OptionalChannels._apply_channel_config` → `feishu_connect` → `lark_oapi` 全量 API 导入；此前一轮后台渠道配置耗时约 34 秒。原生代码在遍历应用 enabled 开关前导入 SDK，存在关闭的应用配置也会触发加载。AgentServer 已生成配置响应，但 Gateway 事件循环无法及时转发。
- 新增独立 `channels/desktop/gateway_startup.py`，只在桌面组合入口针对发行包 `openjiuwen-agent-gateway==0.1.1` 安装适配。复用原生文件任务库与迁移器，没有旧模型引用时返回仅供该次空迁移消费的空目录；旧任务需要迁移、存储不可读及正常模型请求仍调用原生远端目录查询。飞书首次导入用 `asyncio.to_thread`，配置、渠道实例及启停仍由原事件循环和原生 OptionalChannels 维护。无依赖源码修改，无用户配置覆写，也不改变 Worker readiness。
- 实机重启首轮暴露了新增适配中错误的发行包名称，已修正为实际包名，并测试无发行元数据时保持原生启动；后续依赖版本不自动套用本兼容层，升级时重新复查。

验证：新增适配行为 11 项通过；与已有桌面启动诊断、macOS 入口一起定向回归共 43 passed（8.01 秒）。覆盖真实文件库空迁移、旧任务模型 ID 迁移、已迁移任务、存储损坏、非文件库、普通模型查询、重复装配、版本/元数据边界、后台慢导入期间事件循环可响应，以及无飞书配置不导入。

通过 Electron 现有恢复信号触发受管后端重启，保留桌面窗口。最终一轮从新 Gateway 进程创建至监听为 10.19 秒，首份配置经桌面代理取得为 11.06 秒；之后 5 次交替经过桌面代理与直连 Gateway 的真实 config.get 全部成功，往返 0.235–0.875 秒，版本均为 `0.2.10-linggan-0.0.2`。这是同机文件缓存已热的进程重启结果，并非新机器冷启动保证；原生日志 process_elapsed 的起点也不同于进程创建时间，不能将两个计时直接相减作为性能结论。完整智能体加载仍在后台继续，本次未执行模型推理或操作界面。

## 10. 未启用的消息渠道不加载 SDK

用户明确该版本不需要启动飞书等外部 SDK。删除上一轮飞书线程池预加载，在桌面适配的原生渠道变更判断处跳过关闭或空配置的消息渠道，包括飞书及企业飞书、钉钉、小艺、WeLink、Telegram、WhatsApp、Discord、Slack、企业微信和微信。用户已有配置不改写，多应用以应用开关为准，旧的父级开关不能阻止已开启应用。保持主动开启后的原生按需初始化，以及已启用到关闭时的原生清理；SSH/Web Proxy 和插件、连接器、MCP 路径不变。没有复制渠道生命周期或修改依赖包源码。

新增测试通过真实 OptionalChannels 配置入口和导入拦截器，验证全关闭配置及关闭渠道的设置变更不会导入任何消息平台模块；覆盖 11 类渠道的开启、关闭、移除，以及多应用旧父级开关。适配测试共 25 项；连同桌面启动诊断、macOS 入口定向回归为 57 passed（9.95 秒）。

后台实机重启日志确认 11 类渠道均出现跳过 SDK 的记录；5 次桌面代理/直连配置查询全部成功，首份配置约在新 Gateway 进程创建后 13.2 秒取得。结果是本机热缓存重启，不将小幅时间差作为普遍性能承诺。全程不操作界面、不发送模型推理请求。

## 11. 实验功能默认关闭 RSI 和逆向工程

用户要求实验功能中默认关闭 RSI 和逆向工程。仅在灵感版独立默认值中增加 `rsi.enabled: false` 与 `rea.enabled: false`，保留上游模板、开关写入接口和用户手动开启能力；自动迁移只填缺失值，不覆盖已有明确选择。当前桌面配置通过原生 `config.set` 将两个开关关闭，随后的真实 `config.get` 确认为 `rsi_enabled=false`、`rea_enabled=false`。不改变 Trace 上报及版本记录能力。

初始化、缺失配置迁移、用户显式开启保留、其他发行版隔离等配置回归共 7 项通过。同步中英文桌面说明与当前 spec；未操作界面、未提交代码。


## 桌面应用与工作区隔离

灵感包使用「WorkSwarm 灵感版」显示名及独立的 Windows AppId、macOS bundle identifier 和 Electron 用户资料。发行产物沿用既有版本命名以便更新器识别。新装或首次从旧包切换时，在 `~/.jiuwenswarm-linggan` 初始化配置和历史。按确认的交付口径保留原目录，启动时不自动导入。后续同版启动合并该工作区的配置，以发行文件中声明的字段为准。

Windows 临时用户目录实测覆盖首次初始化、再次同步和旧目录内容校验。真实 Electron 进程为社区及灵感清单解析出不同的用户资料路径。两种发行身份均通过小载荷 Inno Setup 编译。macOS 安装验证需使用 Mac。


### PR #18 本地 Gateway 与 WeLink 工作区

本地启动器向 Gateway 子进程传入 Swarm 当前工作区，支持默认目录及显式设置的 `JIUWENSWARM_DATA_DIR`。AgentOS 继续使用原有部署环境。官方 Gateway 0.1.1 的 WeLink 扫码处理器在请求期间从 facts 模块取目录函数，其默认值绕过了工作区设置。灵感版在 Swarm 的源码和桌面 Gateway 启动入口连接已有的 Swarm 凭据目录函数，供临时扫码目录、共享阅读账号与同事绑定使用。该适配随 Swarm 分发，依赖锁仍使用官方包。升级 Gateway 时需复核此路径。

Windows 上 93 项定向用例通过。使用官方 Gateway 的扫码 RPC 和模拟 CLI 验证源码、桌面两个入口与默认、自定义两种目录组合，检查临时目录、共享阅读目录和实际附件复制。覆盖现有越界附件拒绝与打包入口回归。本轮未使用真实 WeLink 账号或重建安装包。

复用已有登录时，Gateway 将附件下载到配置中阅读目录的 `incoming/` 下。Swarm 在私聊和群聊共用的接收入口按已匹配的绑定确定该目录，继续复用原有附件复制和正文路径改写逻辑。Windows 回归在自定义工作区读取旧阅读目录，两个场景在修复前失败，修复后通过，并确认其他阅读目录和阅读凭据文件均未复制。WeLink 与本地 Gateway 启动定向测试共 58 项通过。

上一轮附件回归从 AgentServer 的事件开始，遗漏 Gateway 0.1.1 的转发序列化。实际 WeLink 渠道下载成功后，私聊和群聊各转发一份附件时，接收请求中的文件数均从 1 变为 0。灵感版本地 Gateway 在现有 0.1.1 适配处复用 Swarm 事件序列化，填写 JSON 数组 `local_files`。回归从渠道生成事件开始，经过原生转发方法、E2A 信封 JSON 往返和 AgentServer 入站处理，检查同事收到的相对路径与附件字节。模拟外部下载和网络传输，相关定向回归 80 项通过。

### 2026-12-14 桌面路径与显示名分离

用户确认程序路径改用英文，不迁移旧安装目录和 Electron 资料。按 S_02_linggan-release 与 S_01_linggan-sso 分离技术名称和中文显示名，避免本地化文案决定程序和缓存路径。保留原有应用标识、发行文件名和后端工作区。此前的登录跳转异常尚无证据指向中文路径。

Windows 使用实际构建片段生成清单和安装器参数。小载荷 Inno Setup 6 编译通过。隔离的 Electron 进程报告打包模式为真，程序为 `WorkSwarm-Linggan.exe`，userData 和 sessionData 的目录名均为 `WorkSwarm-Linggan`，显示名为「WorkSwarm 灵感版」。在独立临时目录使用合成凭据完成加密缓存写入、重读和清除。macOS 构建脚本的清单片段经 Bash 验证。未执行完整安装、真实登录或 Mac 实机验收。

Windows 定向测试 181 通过、8 跳过，其中 7 项需 macOS，1 项需 7-Zip。Electron 登录、启停和更新测试 53 通过。

### 2026-12-14 灵感版浏览器检索提示

关闭浏览器子智能体会同时影响网页操作。灵感版本机运行时在 Work 和默认 Code 共用的提示词生成处移除未配置搜索引擎时的代搜指引，保留显式网页操作和指定站点检索。社区版和 AgentOS 沿用原有策略。当前契约见 `S_02_web-retrieval`。

Windows 定向测试 137 项通过，覆盖中英文提示、运行中切换搜索配置、浏览器挂载及同步调用。英文指引置于段尾时，提示词构建器会清理末尾换行，测试按正文检查指引仅出现一次。未调用真实模型或外部网站。
