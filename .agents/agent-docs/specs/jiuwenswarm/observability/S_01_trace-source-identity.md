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
  - jiuwenswarm/observability/linggan_trace.py
  - jiuwenswarm/common/linggan_config.py
  - jiuwenswarm/resources/editions/linggan.yaml
  - jiuwenswarm/extensions/answer_copy/extension.py
---

# 当前契约

最近修订：2026-12-11。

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
视为应用请求根，其 `gen_ai.agent.name` 固定为 `WorkSwarm-Finance`。
显式根标记允许请求根保留上游父节点；不改写 Trace ID、Span ID、父子键或 Span 名。
领导、专家、模型、工具和复制事件等非请求根保留各自的 Agent 名称。

来源、版本及请求根名称不依赖登录状态，CLI、定时任务同样上报。
`user.id` 继续仅从已验证的灵感账号上下文写入请求根，不由来源或固定名称推导。
本改动不改变团队根 Span 生命周期，也不回写旧 Trace。

## 灵感默认配置与复制反馈

共用 `resources/config.yaml` 保持上游模板。灵感构建在全新初始化和原生模板迁移入口，通过 `resources/editions/linggan.yaml` 合成模板默认值。用户自定义字段优先，缺失项由模板补齐；灵感适配先恢复匹配历史模板的混合段，再由上游转换器执行统一迁移。非灵感构建、AgentOS 部署和无关模板不应用此覆盖层。

迁移识别旧通用模板的完整组合：Team 开启、Agent 关闭、file 导出、localhost:4317 端点，且已知共享字段均保持旧模板值。该组合与旧分段并存时，以旧分段的实际观测配置为准；旧分段已被删除时，灵感原生升级恢复 Agent/Team 开启、OTLP gRPC 公网端点和灵感长度默认值。自定义端点、导出器、采样率、轨迹目录或明确改变的运行开关不匹配此组合，继续保留；复制反馈的独立关闭始终保留。重复迁移保持幂等。指纹识别与恢复仅位于 common/linggan_config.py；通用 observability_config.py 保持上游的新版字段优先规则。

灵感默认启用 Agent/Team 的 OTLP gRPC 导出，端点 `https://trace.linggan.top:443`；保留此前正文与长度策略，并默认启用复制反馈。没有借此覆盖用户显式关闭或自定义 Collector 的设置。

Gateway 的路由配置和 AgentServer 的对话采集配置分离。复制扩展优先接受显式观测配置；路由配置未提供观测段时，读取 Swarm 的有效对话配置，使用同一 exporter。复制事件继续只发送会话/消息标识和可关联的原 Trace 上下文，不发送复制正文；访问校验和仅本地方法注册保持有效。用户显式 `record_answer_copies: false` 时不注册复制上报方法。
