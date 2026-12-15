---
id: F_20261214_1926_gateway-agent-context
title: Swarm 向语义网关传递调用 Agent 与链路上下文
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
modules: [jiuwenswarm/common, jiuwenswarm/observability]
files:
  - jiuwenswarm/common/semantic_gateway_identity.py
  - jiuwenswarm/common/uag_identity.py
  - jiuwenswarm/observability/linggan_trace.py
  - tests/unit_tests/common/test_semantic_gateway_identity.py
  - tests/unit_tests/observability/test_trace_source_identity.py
designs: []
design_note: 用户直接确认在 Swarm 的网关模型出口携带 Agent 信息，由 SR 识别和上报。
---

# Swarm 语义网关调用上下文

## 2026-12-15 业务 Agent 名称统一

按执行 Agent 名称分组会把同一业务的主智能体、子智能体和无观测请求拆开。网关名称改用 UAG 已有的工作台标识，与 [应用请求根](../specs/jiuwenswarm/observability/S_01_trace-source-identity.md) 共用取值。原方案中用 SDK 名称填充网关名称的决定到此为止。保留执行实例 ID、Turn ID 和模型调用父链路，内部 Agent Span 名称不变。

验收覆盖无观测、并发成员、流式、非流式、配置覆盖、非法配置和跨域重定向。当时线上 AgentOps 的任务关联仍限定默认根名称，后续已在[网关任务关联](F_20261215_1020_gateway-turn-correlation.md)中解除。SR 对父链路的信任校验独立于业务名称。

### 2026-12-15 验证

Windows 临时 Python 3.12 环境使用锁定的 SDK 和本仓源码。首轮测试中 SDK 的显式代理优先于模拟传输，两次合成请求到达网关并返回 401。已按模拟身份和两个请求键确认、备份并清除 AgentOps 中对应的 10 条 Span。测试客户端禁用代理并阻止真实 HTTP 传输后，限制进程只能连接本机回环，使用 pytest 运行网关身份、TLS、厂商注册、UAG 身份、审计绑定和 Trace 来源六组用例，106 项通过。另用真实 SDK 配合模拟 HTTP 验证流式与非流式发送，应用根和网关业务名一致，内部仍为 `main_agent`，父 Span 与模型调用一致。未验证 SR 修复后的线上关联。

## 2026-12-14 初始方案与范围

复用 [身份请求头契约](../specs/jiuwenswarm/common/S_01_semantic-gateway-identity.md) 的逐次请求钩子。通过 SDK 当前模型调用上下文取得实际调用者，不把固定的入口名称当作子 Agent。连接池可能并发复用，在客户端初始化时写入会导致串用身份。链路以模型 Span 为父节点，支持 Agent-Ops 对应到 Turn。缺上下文时不猜测。

## 2026-12-14 验收

Windows 使用 linggan-0.2.10 工作树中与当前锁定版本一致的 SDK 和本仓源码，隔离临时用户目录，运行 pytest 的 test_semantic_gateway_identity.py、test_semantic_gateway_tls.py、test_linggan_model_vendor.py，共 37 项通过。覆盖流式、非流式、并发、重定向、非 ASCII 名称和无上下文情形。使用合成凭据和本机 MockTransport，SR 的接收与上报需对端配合。未修改原有 TLS 默认行为。
