---
id: S_02_equipment-trace
title: 运行时组件快照与工具归属上报
type: S
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/observability
  - jiuwenswarm/server/runtime/agent_adapter
  - jiuwenswarm/agents/swarm
  - jiuwenswarm/server/runtime/session
  - jiuwenswarm/agents/harness/common
files:
  - jiuwenswarm/observability/equipment.py
  - jiuwenswarm/server/runtime/agent_adapter/interface_deep.py
  - jiuwenswarm/server/runtime/agent_adapter/plugin_runtime.py
  - jiuwenswarm/agents/swarm/assembly.py
  - jiuwenswarm/agents/swarm/providers/member_rails.py
  - jiuwenswarm/agents/harness/agent_observability.py
  - jiuwenswarm/server/runtime/session/session_metadata.py
  - jiuwenswarm/server/runtime/session/session_history.py
  - jiuwenswarm/agents/harness/common/session_ops_service.py
---

# 当前契约

最近修订：2026-12-08。

`EquipmentTraceRail` 装饰 Core 已有的 Agent / tool Span，不创建第二份工具执行
Span，不修改 Trace ID、父子关系或 OTLP exporter。单 Agent / Code 挂载于 adapter
的公共 rails，Team 挂载于成员 provider；子 Agent 使用独立 rail 实例。

## 有效状态和版本

- 插件元数据在应用调用 `load_traced_plugin()` 时从待加载包读取，成功后关联
  Core 的 `load_id`。采集仅遍历该 DeepAgent 当前 `_load_records`；卸载或替换的
 记录不再纳入清单。普通插件、原生 runtime 插件、RSI 激活和回滚走同一入口。
- 内部 ReActAgent 的工具钩子通过 rail 初始化时绑定的弱引用访问所属 DeepAgent，
  不使用进程级“当前插件”变量，也不继承主 Agent 的清单冒充成员状态。
- 连接器取当前 AbilityManager 中实际绑定的 MCP 配置，包括启用但未调用的连接器。
  连接器包版本在配置构建时固定，SDK 共享传输的 `model_copy` 保留该元数据。
  若 Runner 复用旧连接，优先使用该 server_id 的实际传输配置所固定的版本，
  不把新构建配置对应的磁盘包版本冒充运行中连接的版本。
  CLI / skill 连接器在会话选择对应的 skill roots 成功刷新后记录包版本。
- `version_source=package` 表示本地实际加载/挂载的包版本；远端 MCP 自身的
  服务版本不是该字段的含义。当前 SDK 丢弃 initialize 返回的 serverInfo，
  自定义远端 MCP 没有包版本时记录 `unknown`，不得借用 Swarm 或其他插件版本。
- 未经应用采集入口挂载的 Core 扩展保留 `extension` / 未知版本，避免在磁盘
  升级后把新文件版本声明成旧运行态的版本。无 source_uri 的匿名能力不冒充包。
- 摘要为加载时包文件相对路径与文件 SHA-256 的组合摘要，排除 Git、虚拟环境、
  node_modules、Python 缓存、`.env*`、凭据文件及 `.db` / `.log` 运行数据。
  该摘要不是源材料归档引用，也不是完整运行环境或远端服务配置摘要。

## 上报属性

Agent Span 写入：

| 字段 | 含义 |
|---|---|
| `workswarm.equipment.schema_version` | 固定字符串 `1` |
| `workswarm.equipment.snapshot_id` | 排序后组件描述清单的 SHA-256 |
| `workswarm.equipment.component_count` | 组件数，空清单为 0 |
| `workswarm.equipment.components` | JSON 字符串数组，元素为 kind/id/name/version/digest/version_source |
| `workswarm.equipment.encoding` | `json` 或 `events` |

JSON 超过 12000 字符时改发 `workswarm.equipment.component` 事件，避免发送
半截 JSON；使用方应同时核对组件数和 OTLP 的 dropped_events_count，不能把
Collector/SDK 丢弃后的不完整清单当作完整快照。采集配置需允许足够的属性长度和事件数。

请求根通过 `workswarm.equipment.snapshot` 事件携带快照和 `gen_ai.agent.id`，
区分各成员；不把第一个成员的状态写成团队全局状态。快照变化时保留新事件，
同一个 rail 对同一 Span、Agent 和快照去重。

工具 Span 写 `workswarm.equipment.snapshot_id` 和
`workswarm.tool.owner.{kind,id,name,version,digest,version_source}`。
同一 Span 内不重复完整清单（缺少有效 Agent Span 时才在工具 Span 补全）。
工具归属优先取成功加载记录的资源 ID，包括 rail 初始化期间注册的新能力；
MCP 工具通过 Core AbilityManager 的实际 MCP scope 关联配置。插件提供的 MCP
工具归属插件，同时完整清单保留相应连接器。无法证明归属时 kind 为 `unknown`。

Core priority-10 observer 先打开 Span，应用 priority-9 rail 后补充属性。
Agent scope 使用 `AgentSpanScope.current(ctx)`；工具 scope 只读 Core
`ToolSpanScope._CTX_KEY` 中以 `id(ctx)` 索引的实例，兼容当前 SDK 的回调上下文隔离。
不 detach/close Core scope；依赖升级必须重跑真实回调及 OTLP 测试。

不采集 headers、认证参数、环境变量值或源文件正文；本契约不改变已有问答/工具
正文采集和脱敏策略。历史 Trace 不回填；使用新源码的进程生成的新 Trace 生效。

## 本地会话装备与历史

本地采集与 OTLP 是否启用无关，复用相同的 `collect_equipment()` 结果，不另读
安装目录推测运行版本。Agent 调用、任务迭代和工具调用前检查快照。

- `metadata.json.session_equipment` 保留 `agent_template_name`、`plugin_names`、
  `mcp` 选择字段；单 Agent 在运行入口补充 `components` 和
  `equipment_snapshot_id`，表示最近捕获的实际加载状态。
- `components` 是数组，每项只有 `kind/id/name/version/digest/version_source`。
  `kind` 支持 `plugin/connector/extension`；名称与版本取成功加载时固定的包信息。
  自定义 MCP 没有包版本时为 `unknown`。不保存认证头、环境变量、URL 或包正文。
- `equipment_snapshot_id` 与 Trace 使用同一组件数组 SHA-256；`components=[]`
  是明确捕获到的空装备，不等于旧记录缺少该字段。
- 选择发生变化时，选择写入会清除过时快照，等下一次真实运行重新捕获；重复保存
  相同选择保留最近运行快照。分叉显式覆盖装备时同样清除版本快照。
- `history.jsonl` 增加 `runtime.equipment` 审计事件，携带 `request_id`、`agent_id`、
  `run_session_id`、`equipment_snapshot_id` 和完整 `components`。
  同一 rail 的连续同请求、同 Agent、同状态去重；新请求或运行状态变化再次记录。
  A→B→A 会保留三次状态，事件 ID 独立，历史不因包升级被改写。
- 历史事件使用现有写入队列，内容为空；不更新聊天计数、标题、最后消息时间或
  投递路由。上下文回放和 Web/TUI 聊天恢复不会把它当作对话正文。
- 成员和子 Agent 的快照按实际 Agent / run session 写入父会话历史，不能把单个
  成员清单覆盖成父会话全局装备。团队成员版本以历史事件为准；不合成团队全局快照。
- 请求归属沿用 `set_parent_request_context()` 的会话绑定；无法找到归属时不
  臆造请求或写入其他会话。采集/持久化异常记录告警，不中断模型或工具执行。

已有 metadata/history 不回填版本；恢复旧会话后的新运行才捕获当时加载的版本。
本次不增加历史工具行的快照引用或工具归属字段，也不增加 UI 展示。

## 验证入口

`tests/unit_tests/agentserver/test_equipment_trace.py` 使用真实 DeepAgent 热加载、
内层 ReActAgent 工具回调、本地 stdio MCP 和 HTTP OTLP protobuf 接收器验证。
集中式 RSI 的源材料归档、评测集、质量标签与优化范围管理不属于本契约。
