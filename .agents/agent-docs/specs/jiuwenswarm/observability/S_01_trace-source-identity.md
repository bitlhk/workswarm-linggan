---
id: S_01_trace-source-identity
title: Swarm Trace 来源、版本与请求根名称
type: S
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/observability
  - jiuwenswarm/common
files:
  - jiuwenswarm/common/config.py
  - jiuwenswarm/common/observability_config.py
  - jiuwenswarm/common/uag_identity.py
  - jiuwenswarm/observability/linggan_trace.py
  - jiuwenswarm/observability/swarmflow_trace_patch.py
  - jiuwenswarm/common/linggan_config.py
  - jiuwenswarm/resources/editions/linggan.yaml
  - jiuwenswarm/extensions/answer_copy/extension.py
---

# 当前契约

最近修订：2026-12-15。

单 Agent 和团队观测初始化后，通过同一个 SDK SpanProcessor 为该进程的观测
Span 写入以下生产者属性；重复安装在同一个 provider 上保持幂等：

| 属性 | 值与含义 |
|---|---|
| `agentops.source.name` | 固定为 `workswarm`，由 Swarm 声明应用来源 |
| `service.version` | `get_runtime_version()` 返回的运行包版本，包含实际安装包的构建后缀 |
| `agentops.source.schema_version` | 固定字符串 `1`，表示本应用的来源与身份上报契约版本 |

本契约版本独立于软件版本及 Core 的 trajectory schema；软件升级不自动提高协议版本。
当前 SDK 未公开自定义 Resource 配置，以上属性通过 Span 上报，由既有 OTLP
链路传输；不修改 SDK 的 provider、Resource 对象或进程环境变量。

在 `openjiuwen.harness.observability` 和 `openjiuwen.agent_teams.observability`
scope 内，SERVER Span 满足无父节点或显式 `openjiuwen.trace.root=true` 时，
视为应用请求根，其 `gen_ai.agent.name` 使用 UAG 和语义网关共用的工作台标识。
`JIUWENSWARM_UAG_AGENT_ID` 去除首尾空白后限 1 至 128 个可打印 ASCII 字符。
未设置或空白时默认 `WorkSwarm-Finance`，非法时处理器跳过名称覆盖，其他属性照常写入。
显式根标记允许请求根保留上游父节点；不改写 Trace ID、Span ID、父子键或 Span 名。
领导、专家、模型、工具和复制事件等非请求根保留各自的 Agent 名称。

来源、版本及请求根名称不依赖登录状态，CLI、定时任务同样上报。
`user.id` 继续仅从已验证的灵感账号上下文写入请求根与独立工作流根，不由来源或工作台名称推导。
本改动不改变团队根 Span 生命周期，也不回写旧 Trace。

## Swarmflow 执行与原始 Turn

启用观测时，Swarm 在当前进程挂接 Agent Core 的工作流入口和观测回调。带 Session 的顶层 `TeamWorkerBackend` 执行一律独立，包括原生 Swarmflow 和复用该入口的 RSI。预演、无 Session 调用及嵌套执行不额外开根。插件提前导入 `run_swarmflow` 仍生效。

每次执行或恢复创建独立 INTERNAL 根 `swarmflow.<工作流名>`，scope 为 `jiuwenswarm.observability.swarmflow`，`openjiuwen.trace.type=workflow`。工作流根沿用业务名称与当前已验证账号规则，不产生额外的用户请求根。模型回调取当前任务绑定的工作流根，允许沙箱切换临时 Session，显式请求其他 Session 时不借用该根。任务不覆盖会话级前台注册表，退出仅清理自身 Trace，恢复外层上下文。

| 字段 | 语义 |
|---|---|
| `openjiuwen.workflow.run.id` | 工作流逻辑运行标识，恢复沿用。调用方未提供时只在本次执行有效 |
| `openjiuwen.run.id` | 每次执行重新生成，恢复后也使用新值 |
| `openjiuwen.turn.id`、`openjiuwen.turn.number` | 沿用发起轮的可用信息，不取控制指令的轮次 |
| `openjiuwen.origin.trace.id`、`openjiuwen.origin.span.id`、`openjiuwen.origin.run.id` | 指向发起 Trace，Span Link 优先指向同 Trace 的工具，其次是 Agent 和请求根 |
| `openjiuwen.workflow.status` | 执行引擎退出状态，取 completed、paused、stopped、cancelled 或 failed，独立于任务质量判断 |

提供运行标识时，在该次运行日志旁独占创建 `journal-<run>.trace.json`，仅保存 Session 与运行标识的组合摘要和关联字段，随运行目录保留或清理。旧运行已有独立 journal 或 WAL 但缺少来源、关联文件损坏或标识不匹配时，保留独立 Trace，省略不可信关联。无持久运行标识时仅传递本次上下文。语义网关对正常采集的模型请求继续使用模型 Span 的 `traceparent` 与发起 Turn，Core 主动抑制观测的调用不补造模型 Span。

## 灵感默认配置与复制反馈

首次生成和每次原生桌面启动同步均以 `resources/editions/linggan.yaml` 明确声明的字段为准，按字段递归覆盖。其余字段沿用社区迁移与补缺规则，保留用户设置及同级扩展键。新增的灵感字段自动遵循同一优先级。旧观测段仍由社区转换器处理。非灵感构建、AgentOS 部署和无关模板沿用各自配置。

灵感发行配置启用 Agent/Team 问答 Trace、全采样和复制反馈，导出至 `https://trace.linggan.top:443`（OTLP gRPC + TLS）。`send_auth_headers: false` 使该导出器不使用配置文件中保存的 Langfuse 凭据。正文脱敏开关和长度限制按发行文件设置。

Gateway 的路由配置和 AgentServer 的对话采集配置分离。复制扩展优先接受显式观测配置；路由配置未提供观测段时，读取 Swarm 的有效对话配置，使用同一 exporter。复制事件继续只发送会话/消息标识和可关联的原 Trace 上下文，不发送复制正文；访问校验和仅本地方法注册保持有效。有效配置为 `record_answer_copies: false` 时不注册复制上报方法。灵感原生发行配置在启动同步时将该项设为 true。
