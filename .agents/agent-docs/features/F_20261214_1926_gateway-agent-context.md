---
id: F_20261214_1926_gateway-agent-context
title: Swarm 向语义网关传递调用 Agent 与链路上下文
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
modules: [jiuwenswarm/common]
files:
  - jiuwenswarm/common/semantic_gateway_identity.py
  - tests/unit_tests/common/test_semantic_gateway_identity.py
designs: []
design_note: 用户直接确认在 Swarm 的网关模型出口携带 Agent 信息，由 SR 识别和上报。
---

# Swarm 语义网关调用上下文

## 方案与范围

复用 [身份请求头契约](../specs/jiuwenswarm/common/S_01_semantic-gateway-identity.md) 的逐次请求钩子。通过 SDK 当前模型调用上下文取得实际调用者，不把固定的入口名称当作子 Agent。连接池可能并发复用，在客户端初始化时写入会导致串用身份。链路以模型 Span 为父节点，支持 Agent-Ops 对应到 Turn。缺上下文时不猜测。

## 验收

Windows 使用 linggan-0.2.10 工作树中与当前锁定版本一致的 SDK 和本仓源码，隔离临时用户目录，运行 pytest 的 test_semantic_gateway_identity.py、test_semantic_gateway_tls.py、test_linggan_model_vendor.py，共 37 项通过。覆盖流式、非流式、并发、重定向、非 ASCII 名称和无上下文情形。使用合成凭据和本机 MockTransport，SR 的接收与上报需对端配合。未修改原有 TLS 默认行为。
