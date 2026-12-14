---
id: B_20261215_0124_todo-stream-refresh
title: 工具结果发出后待办刷新回调异常
type: B
author: EagleZhou
author_email: zhousai5@huawei.com
modules: [jiuwenswarm/agents/harness/common/rails]
files:
  - jiuwenswarm/agents/harness/common/rails/stream_event_rail.py
  - tests/unit_tests/agentserver/test_stream_event_rail_todo.py
designs: []
design_note: 恢复现有 todo_write 工具和 todo.updated 事件契约，无独立设计。
---

# 工具结果发出后待办刷新回调异常

## 现象与影响

主会话已绑定时，paid_search 和 todo_write 都能发出 tool_result，但随后 after_tool_call 抛出 NameError。写待办后缺少 todo.updated，界面可能仍显示旧列表。0.0.5 已有该问题。

## 根因与修复决策

578c0303c 将待办工具切换为 TodoWriteTool 并移除了 _TODO_TOOL_NAMES，但工具回调仍读取该常量。按当前 SDK 的工具名 todo_write 判断，复用已绑定的会话和原有刷新流程。普通工具只发送结果，不读取待办。保留现有事件格式与会话隔离逻辑。

## 验证与防回归

Windows、Python 3.11。用不同的流标识和会话标识构造已绑定会话，从 after_tool_call 进入。修复前两个参数化用例均复现 NameError。修复后 paid_search 只发一次 tool_result，todo_write 在结果后追加一次 todo.updated。直接调用发送辅助方法无法覆盖原故障点。工具流事件、博查、网关参数审计、发布和构建配置定向测试共 268 项通过。
