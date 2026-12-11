---
id: B_20261211_2307_linggan-migration-host-boundaries
title: 灵感配置迁移持久化与宿主边界收敛
type: B
author: EagleZhou
author_email: zhousai5@huawei.com
designs: []
design_note: 用户明确要求修复并全局审查新旧混合，沿用已确认的灵感独立适配与最小宿主接入方案，无独立 D。
modules:
  - jiuwenswarm/common
  - jiuwenswarm/extensions/linggan
  - jiuwenswarm/server/runtime/marketplace
  - jiuwenswarm/server/runtime/mcp
  - docker
files:
  - jiuwenswarm/common/config.py
  - jiuwenswarm/common/linggan_config.py
  - jiuwenswarm/common/observability_config.py
  - jiuwenswarm/extensions/linggan/legacy_packages.py
  - jiuwenswarm/server/runtime/marketplace/linggan_plugin_update.py
  - jiuwenswarm/server/runtime/plugin_package_replacement.py
  - jiuwenswarm/server/runtime/extension_package_manager.py
  - jiuwenswarm/server/runtime/mcp/call_timeout_patch.py
  - jiuwenswarm/server/runtime/mcp/shutdown_compat.py
  - docker/Dockerfile.claw
  - docker/openshift/Dockerfile.claw
  - tests/unit_tests/common/test_config_migration_persistence.py
---

# 候选、范围与设计依据

候选为 `feat/linggan-0.2.10` 的 `8a6fb5a0e` 加本轮工作区修复；全局比较基线为迁移记录指定的上游 `22f9c64a985baa1f3b2f31ddd3fde987364009b2`。旧版 `a0a9b56082fb56c92a131dabda12c6e543ff6c6d` 仅用于识别下游代码，不作为新版底座。

沿用 `F_20261208_1907_linggan-0210-migration` 与 `F_20261209_1510_equipment-observer-isolation`：独立产品适配，复用原生插件、安装回滚、Core Rail、会话历史及发行器；不把旧文件树覆盖到新基线。此记录补充并局部修订 `B_20261211_2006_linggan-observability-default-recovery` 的实现边界；不改写该记录此前通过和失败的历史事实。

# 已确认问题与修复

1. **P2：结构转换未计入保存。** 旧记忆和 KV 配置的转换函数返回 None，若版本与模板均未变化，入口不写文件。临时完整配置验证修复前后上一提交均可复现；旧记忆开启可实际读成关闭，KV 暂有旧字段读取兼容。现返回 bool 并计入写回，重复迁移不写。
2. **P2：旧记忆开关与新版开关长期并存。** 仅移除已识别并转换的 enabled，清理空节点；新版明确选择优先，未知用户字段保留。复制待清理子节点，防止 YAML 锚点让旧节点清理误改新版节点。
3. **P2：灵感恢复规则越过产品边界。** 上一提交将旧模板指纹处理放在通用 observability 迁移器，社区版混合配置也会被改变。现通用文件与上游逐字一致；只在灵感原生迁移入口识别历史指纹，调用原生转换器解析旧段，再执行普通统一迁移。不新增另一套运行时配置来源。
4. **P2：Windows AgentOS 写配置依赖 POSIX API。** 无 fchmod 的平台保持原子写入；POSIX 继续保留文件 mode。POSIX mode 测试明确跳过 Windows，并另测无 fchmod 时实际写入和读回。
5. **边界偏差：专用流程直接写在宿主。** 灵感获取/更新移到 `marketplace/linggan_plugin_update.py`，旧审计插件退役移到 `extensions/linggan/legacy_packages.py`；原入口保留薄转发。MCP 关闭兼容移到 `mcp/shutdown_compat.py`，复用原幂等集合、预算、SDK owner 和资源管理器；不复制安装器或重建连接生命周期。
6. **依赖漂移：容器默认 Core 与当前锁不同。** 两份 Dockerfile 默认 SHA 分别仍是 296c5d54 / d9f8032f，现对齐项目实际使用的 `405f42082e971f22eaa0dce205c5a25693e28dcc`。其他可配置部署来源不在此伪装为桌面已验证依赖。
7. **测试适配残留。** 配置版本测试改为替换发行版本 API；文件路径用 samefile/Path 分量验证实际身份；文档读取显式 UTF-8；无输入的初始化使用管道而非 Windows 会被判为 TTY 的 NUL。Core 锁契约同时识别直接 Git requirement；发布元数据逐条对照声明的 optional marker，SDK/Gateway/E2A 分别核验实际 Git 或 PyPI 来源、锁定 revision 与 extras，不再假设它们必须共用旧 sources/override 结构。没有修改产品路径或版本值迎合断言。清理市场页面同一 localizedText 的重复导入。

# 全局审查结果

初始净差异共 214 文件：35 文档、50 测试、16 构建/CI、48 新增独立产品文件、65 已有产品文件。不是 214 处宿主执行逻辑。对全部差异清单分类，按身份/传输、生命周期/观测、历史/复制、市场/编辑/发布、桌面/前端、配置/发行逐组核对实现及消费入口，并运行对应行为回归。

- `8f86731ba` 相对第一父提交 `4097eef2e` 没有文件树差异，属于协调历史，不是把旧版代码树重新合并进来。
- 整文件匹配旧下游的三处额外核验：version 和 MCP 超时文件的上游底座在两版本间未变化；UpdatePanel 保留了 0.2.10 的 useSyncExternalStore、跨挂载安装状态等新增逻辑。不能仅因匹配旧分支就断言旧实现覆盖了新实现。
- 通用 `resources/config.yaml`、`common/updater.py`、团队 `agent_adapter/team_helpers.py` 与上游一致；未找回旧版安装即默认全开、旧聊天布局整树、Trace RSI 执行模块。旧字段名仅保留在迁移/历史兼容与上游注释中，旧审计包名只用于单向退役。
- 最终已有产品文件由 65 减至 64，新增差异行由 1361 降至 1218；其中已有 Python 文件 29 个，+514/-140。前端文案、样式和技能模板计入前者，不把它们误称为后端生命周期代码。独立文件因拆分会增加，不用总文件数减少冒充耦合消失。
- 仍非零侵入。没有公共 API 的 MCP SDK 适配、进程级 root processor、加载版本绑定和回复历史关联仍需宿主接入；保留这些点有真实调用链与现存设计依据。UI 市场/发行元数据亦是明确需求，不能为减行数删除能力。

## 保留的 Python 宿主接入及必要性

| 文件/范围 | 必要性 |
|---|---|
| agents/harness/agent_observability、team/team_manager | provider 初始化后装入根处理器；请求上下文供本地装备历史使用，子 Agent 装配调用门面 |
| agents/swarm/assembly、providers/member_rails | 实际连接绑定及成员观察器装配，不经只在 Gateway 运行的 UI 插件代替 |
| agents/harness/common/session_ops_service | 分叉替换装备时使旧版本快照失效 |
| agents/harness/common/tools/command_tools | 新 Gateway 组合入口的受管进程识别 |
| app、desktop_app、desktop/gateway_entry | 将运行入口指向独立组合器，保留上游启动顺序 |
| channels/web/app_web | 保留桌面访问检查边界，委派独立 HTTP 适配；退役入口薄转发 |
| common/config、utils | 只在初始化/结构迁移组合灵感默认值，通用字段转换计数与写锁；凭据键脱敏补充 |
| common/_build_config、version、config_panel、server/control/config_service | Python 分发版本与灵感发行版本分开，展示消费口径一致 |
| common/llm_provider_compat_patch、mcp_config | 在实际模型/连接构建点委派身份适配，沿用原传输与所有权 |
| agent_adapter/interface | 路由到独立来源模块、请求级身份作用域；现有 final 持久化只补关联字段 |
| agent_adapter/interface_deep、plugin_runtime | 实际成功加载/绑定门面和根 Trace 字段，保留上游全部流式 final 分支 |
| extension_package_manager、plugin_package_replacement | 通用校验、来源元数据、共享事务/回滚；灵感下载和退役主体已移出 |
| mcp/apps、call_timeout_patch | 对指定 UAG 连接委派受控恢复，UI 重连后重新验证工具可见性；关闭主体单独维护 |
| session_history、session_metadata | 装备事件不计聊天消息，选择变更使旧快照失效；存储层规范化公开字段 |
| plugin-creator/register_plugin | 复用原注册路径，保存来源和创建/更新区别，非另建发布器 |

# 决策与取舍

保留一次性兼容读取和单向数据迁移，拒绝直接删除所有出现 legacy/旧字段名的代码，否则会破坏历史兼容。拒绝全量覆盖真实配置，避免模型、MCP、渠道和凭据回退。拒绝将执行观察器注册放到只在 Gateway 运行的界面插件，也拒绝用全局事件总线替代进程所有者。没有用跨平台断言失败作为改变产品路径语义的理由。

最初是谁首次写入混合配置，现有备份和提交不能证明。能证实的是现场已混合，而早期适配与用例漏掉此场景；不归咎用户操作，也不据此把来源完全归给上游。

# 行为验证与环境

Windows / 目标 .venv，执行前激活环境并设置 PYTHONPATH；未运行格式化、静态检查或修改依赖源码。

| 范围 | 结果 |
|---|---|
| 修复前新增关键迁移/产品隔离回归 | 8 failed；旧字段退役回归另有 4 failed |
| 配置、模型、Symphony、原生安装及开放字段综合 | 603 passed、3 skipped；随后 YAML 锚点补充后受影响迁移组 51 passed |
| 身份、审计、恢复、Trace 来源、装备、流式、Gateway | 209 passed |
| 发布、编辑、授权、打包/发行入口 | 181 passed、1 skipped，另有 4 subtests passed |
| 安装/Hub/npm 兼容组首次 | 271 passed、1 skipped、4 路径断言失败；改为真实路径身份后纳入上述 603 项通过 |
| MCP 拆分后的真实 SDK 受影响组 | 64 passed |
| 补查发布依赖与实际构建元数据 | 初次 103 passed、2 failed、2 skipped；更新旧结构断言后 105 passed、2 skipped |
| 前端市场/替换/导入/账号/发行/启动/流式/历史/宿主插槽 | 134 passed |
| Electron SSO 与原生菜单 | 16 passed |
| 最终 Vite 生产构建 | 通过，1m3s；保留已有大 chunk 提示 |

本轮命令与原始输出在系统 Temp 的 swarm-*-review/final 日志，不提交运行日志。组间有重叠，不将这些数量相加伪装成独立测试总量。部署镜像、macOS 实机/安装包以及外部真实 MCP 未在本轮执行，不将契约测试记为这些环境通过。

# 真实本机验证

桌面正常退出后从本机修复工作树启动，登录保持。启动前快照 `swarm-final-migration-before-20261211-225220.yaml` 与启动后配置比较：仅移除 modes.agent.plan.memory.enabled 和 modes.agent.fast.memory.enabled；已有值无修改，模型/MCP/渠道相同，无旧观测两段，Agent/Team gRPC TLS 公网与复制反馈开启。

真实输入标记 `WS-FIX-AUDIT-20261211`，收到并实际点击复制。历史消息 `req_mxj45zzh_39:assistant`，Trace `689271f97741c9091f6cfd1c30dacbe8`、根 Span `ec765cf1097b4426`。独立 SSH 查询 AgentOps DWD：8 Span，仅根有灵感 ID；复制 Span `d2c63cb99dcb2610` 的父节点为原根，Trace 内复制数/去重采纳数均为 1。相同平台 SQL 对当日窗口返回采纳回复 2 条（含本轮之前的测试），不把当天所有流量当作本轮增量。

服务器仅只读核验 AgentOps；服务器 WorkSwarm 进程保持原启动时间，没有重启、部署或编辑。

后续决定：删除旧审计查看器的退役兼容。桌面启动时不再按该包名移动目录或改写插件目录索引；上文的退役流程描述仅对应当时的提交。

PR #18 后续决定：开发工作区的历史模板组合没有随安装包发布。本文记录的专项恢复与相应用例已删除；现行行为见观测规约 S_01_trace-source-identity。
