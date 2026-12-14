---
id: F_20261214_1709_linggan-bocha-uag
title: 灵感版博查搜索接入 UAG
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/extensions/linggan
  - jiuwenswarm/agents/harness/common/tools
  - jiuwenswarm/server/runtime/agent_adapter
files:
  - jiuwenswarm/extensions/linggan/bocha.py
  - jiuwenswarm/agents/harness/common/tools/search_tools.py
  - jiuwenswarm/server/runtime/agent_adapter/interface_deep.py
  - tests/unit_tests/agentserver/test_linggan_bocha.py
  - tests/unit_tests/agentserver/test_paid_search_configuration.py
designs: []
design_note: 用户指定在 Swarm 内接入博查网关，保留原始 Key 和自动注册行为，复用桌面 UAG 身份。无独立设计。
---

# 灵感版博查搜索接入 UAG

## 依据与决策

当前契约见 S_02_web-retrieval 与 S_01_linggan-sso。OpenJiuwen 0.1.22 的
`WebPaidSearchTool.invoke` 通过类名调用静态方法 `_bocha_search`，没有传入自定义请求头的入口。
SDK 热更新会重建工具。为保留注册、按 Key 启停和供应商选择逻辑，Swarm 在适配器初始化时仅包装博查分支。
独立的 `mcp_paid_search` 在已有异步循环中复用同一请求。保留其他引擎各自的认证方式。
未修改 SDK 源码和依赖版本。升级 SDK 时需要复查静态方法签名和返回值解析函数。

## 验证

在 `release-linggan` 的 `49332e8c1` 之上，Windows Python 3.11 定向测试 254 项通过。
使用真实 SDK 工具和 HTTPX 模拟传输验证 Work、Code、MCP、Key 轮换、登录身份刷新、查询参数、
回执关联、拒绝跨域重定向、无效响应与超时切换到其他引擎。覆盖社区版和 AgentOS 的原有路径。
上述测试未请求生产网关。

## 生产联调与错误诊断

2026-12-14 17:41（UTC+8），Windows 桌面版会话调用一次 `paid_search`，指定博查并请求 3 条结果。
网关地址返回 HTTP 400，审计面板没有可查看的回执。原实现只保留状态码，无法从本地确定拒绝原因。
后续在两种工具共用的请求函数中补充失败诊断，复用仓库的脱敏函数和 Agent 日志通道。
日志只选取错误字段及关联标识，过滤回显的查询、密钥和用户身份。向模型返回的错误仍保持简短。

补充日志后，Windows Python 3.11 下博查、工具注册、UAG 身份和审计、配置重载等 10 个测试文件共 262 项通过。
独立临时目录使用真实日志配置和模拟 HTTP 400，确认 `agent_server.log`、`full.log` 各有一条脱敏错误，
`gateway.log` 无该错误。未再次请求生产网关，之前的 400 仍待复测定位。
