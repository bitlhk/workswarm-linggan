---
id: S_01_semantic-gateway-identity
title: 语义网关模型调用身份请求头
type: S
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/common
files:
  - jiuwenswarm/common/semantic_gateway_identity.py
  - jiuwenswarm/common/linggan_model_vendor.py
  - jiuwenswarm/common/llm_provider_compat_patch.py
  - jiuwenswarm/common/uag_identity.py
---

# 语义网关模型调用身份请求头

用户约定工号就是灵感用户 ID，模型请求头名为 X-Employee-Id。当前语义网关固定使用 HTTPS 端点 https://sr.linggan.top/auto-sr/volcengine/v1，OpenAI Chat Completions 协议，模型 Auto-sr。

语义网关由应用启动组合层注册到 Gateway 原生厂商目录；`vendors.list`、预设查询与原生模型处理共享该条目，重复注册保持幂等。前端不再自行拼接地址、模型和厂商记录，只按稳定 vendor key 将目录中的条目展示在“其他”，并保留 API Key/上下文窗口简化表单。非灵感构建不注册。Gateway 0.1.1 未提供公开注册 API，当前注册表索引适配集中于 `linggan_model_vendor.py`，升级依赖必须复验原生列表与查询的一致性。

应用的 provider 兼容补丁安装阶段为原生 OpenAI 客户端工厂注册 HTTP 请求钩子，仅在客户端指向上述网关路径时挂载。工厂仍由 SDK 管理认证、连接池、超时和关闭；流式和非流式共用该传输。不更改模型的 OpenAI provider 标识或配置文件。

每次实际 HTTP 发送通过现有受保护 loopback /identity 入口获取当前登录用户 ID；沿用 get_linggan_account_id 的格式校验。既不请求原始登录凭证，也不把用户 ID 写入模型配置或缓存客户端默认请求头。共享客户端、账号切换后的新请求和重定向发送均重新执行钩子。

在该客户端上发送前先移除既有 X-Employee-Id，网关目标使用当前身份覆盖；缺少有效身份则中止发送并提示登录。目标检查限定 HTTPS、主机、有效端口和路径段，重定向离开该范围后不转发此请求头。API Key Authorization 与其他请求头保留。其他模型客户端不挂载此钩子。

本契约适用于当前 OpenAI Chat Completions 路径；不声明额外的 Responses 或第三方协议适配。真实外部网关是否接受该身份由网关实现决定。

## 调用 Agent 与任务关联

网关请求钩子在取得登录身份后设置 `X-SR-Client-Type: swarm`。每次发送独立读取工作台标识，写入 `X-SR-Agent-Name`。它与 UAG 和 [应用请求根](../observability/S_01_trace-source-identity.md) 共用 `JIUWENSWARM_UAG_AGENT_ID`，默认 `WorkSwarm-Finance`，保留大小写。主智能体、子智能体和无观测上下文的请求均使用这个名称。非法配置时略过名称，不阻断模型请求，UAG 自身的严格校验保持不变。

从当前 Agent 读取 `gen_ai.agent.id` 和 `openjiuwen.turn.id`，发送 `X-SR-Agent-Id`、`X-SR-Turn-Id`。模型调用上下文只补充缺失的执行实例 ID 和 Turn ID。实例 ID 限可打印字符且原值最多 128 个 UTF-8 字节。业务名称和实例 ID 去除首尾空格后按 UTF-8 百分号编码，接收端只解码一次。Turn ID 限 1 至 128 位字母、数字、下划线、点、冒号或短横线。

仅在已有当前调用 ID 和有效模型 Span 时附加 W3C `traceparent`。不会启动新模型调用或新 Span。上下文字段可独立缺省。发送前清除这些头的预设值及重定向携带值，非目标地址不发送。

上述字段仅为调用方声明，不能作为认证或访问控制依据。SR 需在已鉴权的入口校验并消费，不得转发给下游模型厂商。Agent-Ops 只使用能和 Swarm 模型调用精确匹配的上游链路做 Turn 归属。跨服务接收有待对端联调。
