---
id: B_20261214_1636_semantic-gateway-tls-default
title: 语义网关测试连接与对话的 TLS 默认值不一致
type: B
author: EagleZhou
author_email: zhousai5@huawei.com
modules: [jiuwenswarm/common]
files:
  - jiuwenswarm/common/config.py
  - jiuwenswarm/common/linggan_model_vendor.py
  - tests/unit_tests/common/test_semantic_gateway_tls.py
  - tests/unit_tests/common/test_semantic_gateway_identity.py
designs: []
design_note: 用户确认先对语义网关采用关闭 verify_ssl 的临时配置方案，保留显式设置。
---

# 语义网关 TLS 默认值

## 现象与证据

测试连接正常，实际对话返回 APIConnectionError。2026-12-14 10:14:40 +08:00 的原始 Trace `2eb49fa1d08670113d6d805b854592a1`，Span `5be65c417aa398d5`，异常链为 httpcore.ConnectError / httpx.ConnectError / openai.APIConnectionError，底层错误是 `CERTIFICATE_VERIFY_FAILED: unable to get local issuer certificate`。TLS 握手失败，不是 SSE 解析失败。此前三个调用也出现同类错误。

## 根因和决策

连接探测在缺少 verify_ssl 时设置 false；持久化模型的实际对话配置缺少该字段时则使用 SDK 的 true 默认值。按用户授权，先统一语义网关缺省值为 false，作为证书信任问题的临时绕行。HTTPS 仍加密，但此设置不校验服务端证书身份；后续完善服务端证书链或客户端信任配置后可显式恢复 true。

仅匹配 OpenAI 协议、https://sr.linggan.top（默认端口或 443）、/auto-sr/volcengine/v1（允许末尾斜杠），不匹配其他地址、查询、片段或 URL 用户信息。无需 vendor_key，兼容旧模型条目。已有 verify_ssl 字段保持原值；SSO、MCP 和其他厂商不改变。

## 实现与验证

公共读取路径在深拷贝中补齐缺省值，读取不重写配置文件。资源新增/更新、完整候选保存和旧批量保存均在最终合并后补齐并持久化，避免局部编辑覆盖显式 true。复用原生 ModelClientConfig 和 HTTP 客户端，未修改 core 或传输层。

隔离临时用户目录，使用现有 linggan-0.2.10 工作树的 Python 环境、当前仓库源码与合成凭据，执行 pytest（清空 addopts，关闭覆盖率）验证 test_semantic_gateway_tls.py、test_semantic_gateway_identity.py、test_linggan_model_vendor.py、test_config_validate_model_mcc.py、test_model_resource_fixes.py：144 passed。覆盖新旧配置、三条保存入口、局部更新、地址边界、探测一致性，以及原生 invoke/stream 的 HTTP verify 选项和身份头保持。HTTP 请求使用 MockTransport；未重测用户现场网络、正式网关请求、新安装包或 macOS 实机。源码需重启后端或重新构建分发后生效。
