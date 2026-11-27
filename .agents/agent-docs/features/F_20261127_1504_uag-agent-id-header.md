---
id: F_20261127_1504_uag-agent-id-header
title: MCP 与自定义工具 UAG 请求增加可配置 Agent ID
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
designs: []
design_note: 用户明确要求增加 X-UAG-AGENT-ID、支持环境变量配置，默认 WorkSwarm-Finance，沿用现有 UAG 请求头链路。
modules:
  - jiuwenswarm/common
files:
  - jiuwenswarm/common/uag_identity.py
  - tests/unit_tests/common/test_uag_identity.py
  - docs/zh/desktop-sso.md
  - docs/en/desktop-sso.md
---

# MCP 与自定义工具 UAG 请求增加可配置 Agent ID

通过现有 inject_uag_identity 统一添加 X-UAG-AGENT-ID，适用于 MCP SSE、Streamable HTTP、新旧 API、预检及显式使用 create_uag_http_client 的自定义工具。环境变量 JIUWENSWARM_UAG_AGENT_ID 未设置或去除首尾空白后为空时，默认 WorkSwarm-Finance；自定义值最多 128 个可打印 ASCII 字符。非法值在获取登录凭证和发送请求前失败，不输出配置值。

复用现有精确 HTTPS origin 许可边界。每次发送清除旧 Agent ID，仅允许目标注入当前配置，重定向离开许可范围后移除。保留原有 API Authorization、用户身份和租户头行为。桌面子服务已有环境继承，Python 原有 .env 加载流程不变；不额外强制桌面默认变量覆盖用户配置。普通 requests、fetch 与外部脚本仍不提供全局自动注入。

当前协议同步至 S_01_linggan-sso 与中英文桌面登录文档；环境变量修改后需重启运行中的后端。没有修改真实 .env 或自动重启用户实例。

验证覆盖默认与覆盖值、空值回退、非法控制字符与超长值、实际 MCP SDK 入口挂钩、共享工具客户端和跨 origin 重定向。定向回归 60 项通过（test_uag_identity、test_uag_audit_binding、test_semantic_gateway_identity），git diff --check 通过；HTTP 测试使用 MockTransport，未向真实 UAG 或模型发起业务请求。
