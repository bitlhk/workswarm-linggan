---
id: B_20261216_1209_ask-user-empty-prompt
title: ask_user 缺少问题时误弹权限审批
type: B
author: EagleZhou
author_email: zhousai5@huawei.com
modules: [jiuwenswarm/agents/harness/common/rails]
files:
  - jiuwenswarm/agents/harness/common/rails/ask_user_rail.py
  - tests/unit_tests/agentserver/test_ask_user_validation.py
  - docs/zh/对话.md
  - docs/en/Conversation.md
designs: []
design_note: 恢复提问与审批分离的既有行为，无独立设计。
---

# ask_user 缺少问题时误弹权限审批

## 现象和根因

使用 0.2.9-linggan-0.0.2 和 0.2.10-linggan-0.0.7 的卡片转换代码分别传入空对象、空白 query 加空 questions、误写的顶层 question，都产生了带四种授权选项的「权限审批: ask_user」。这是对截图表现的复现，未获得对方原始会话。

StructuredAskUserRail 已检查每个结构化问题的内容，但没有检查问题列表为空时是否有可读的 query。空请求仍中断会话。卡片转换找不到可展示的问题，随后采用通用审批文案。

## 修复与防回归

在首次生成中断前检查提问内容。没有结构化问题时要求 query 为非空白字符串，失败时向模型返回带正确示例的 INVALID_ARGUMENT。已有结构化问题仍可独立显示。保留既有回答恢复和显式权限审批路径，避免按工具名放行真正的审批。

Windows、Python 3.11、openjiuwen 0.1.22。修复前 5 组无效输入均错误返回 InterruptResult，另外 16 项通过。修复后运行 agentserver 下的 test_ask_user_validation、test_interrupt_helpers、test_interrupt_history、test_interrupt_output_handoff、test_interface_interrupts、test_deep_adapter_interrupt 和 permissions/test_root_context，300 项通过。另按 ask_user、askuser 或 permission_kind 筛选复测 27 项通过，包含重复用例。实际进入 before_tool_call 验证普通与严格模式均返回工具错误，正常问题经 SDK 中断对象转换后仍为问答卡。未重新打包桌面端。
