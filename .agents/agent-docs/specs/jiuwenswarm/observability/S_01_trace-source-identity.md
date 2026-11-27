---
id: S_01_trace-source-identity
title: Swarm Trace 来源、版本与请求根名称
type: S
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/observability
files:
  - jiuwenswarm/observability/linggan_trace.py
---

# 当前契约

最近修订：2026-11-27。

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
