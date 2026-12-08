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
