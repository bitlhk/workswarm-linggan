---
id: F_20261127_1143_trace-content-defaults
title: 随包启用各模式 Trace 并保留问答和工具正文
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/resources
files:
  - jiuwenswarm/resources/config.yaml
  - docs/zh/调试追踪.md
  - docs/en/DebugTrace.md
designs: []
design_note: 用户已确认各模式均上报，保留问答和工具正文，并由服务器 Collector 对凭据做选择性脱敏。
---

# Trace 正文采集默认配置

## 实施与决策

2026-11-27 将已在本机验证的运行配置同步至随包模板。单 Agent 和 Coding Agent
默认开启采集，Team 继续启用。两类配置的 redact_prompts 和 redact_completions
均为 false，attribute_value_max_length 为 0，保留问答及工具调用正文。

公共 OTLP gRPC + TLS 地址继续使用 https://trace.linggan.top:443。
此端点的 Collector 已按凭据字段和常见凭据表达式遮蔽 API Key、密码、
Token 和 Cookie，保留上下文与普通业务文本。自建 Collector 需要配置对应规则。
这是采集配置及下游部署的协作契约，Swarm SDK 的全段脱敏开关由用户配置控制。

本次替代产品说明中单 Agent 默认关闭和整段正文默认脱敏的描述。
已有安装在配置合并时保留原值，升级后需显式调整用户配置。
字段、复制事件以及灵感账号 ID 的原有上报契约继续有效。

## 验证依据

本机单次进程入口 jiuwenswarm.channels.process_cli.main 使用真实配置、模型和
read_file 工具执行问答。独立读取 Collector 入库数据和 AgentOps 内容接口，
并在部署版本的页面中核对问题、答案、工具参数和工具结果。
测试 Trace 为 193ab7252f566cc80d4a5953dc8f3316，共 11 个节点。
合成的 API Key、密码和 Token 在存储和返回内容中已遮蔽。

Collector 隔离测试覆盖 Resource、Span 与事件属性，嵌套 JSON、转义换行、
带空格和转义字符的密码、前缀凭据字段以及 Token 用量计数。
真实桌面后台服务的启动被自动审批拦截，端到端验证通过单次进程入口完成。

随包模板使用 YAML 解析后分别经 build_observability_config 构造单 Agent 和 Team 的
SDK 配置，验证采集开关、OTLP gRPC + TLS 地址、两类正文开关和长度值。
12,000 字符以上的正文经过 redact_prompt / redact_completion 后逐字一致。

使用本机已验证的 Python 3.11.16 环境执行现有
tests/unit_tests/agentserver/test_observability_config_mapping.py，4 passed。
仓库 .venv 的 Python 3.13.15 缺少 pytest，本次测试使用本机 jiuwenswarm 环境。
本次未重新打安装包，服务器上的 WorkSwarm 保持原部署状态。
