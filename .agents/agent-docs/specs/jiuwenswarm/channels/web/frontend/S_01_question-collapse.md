---
id: S_01_question-collapse
title: 主对话问答卡片折叠
type: S
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/channels/web/frontend
files:
  - jiuwenswarm/channels/web/frontend/src/components/ChatPanel/index.tsx
  - jiuwenswarm/channels/web/frontend/src/components/InteractionSlot/index.tsx
  - jiuwenswarm/channels/web/frontend/src/components/InteractionSlot/InteractionPrompt.tsx
  - jiuwenswarm/channels/web/frontend/src/components/InteractionSlot/InteractionSlot.css
---

# 主对话问答卡片折叠

主对话区的普通提问（`classifyPrompt` 返回 `interaction`）首次出现时展开。点击标题栏、在消息区向上滚动滚轮或用手指下滑查看更早的消息、按 Esc 均可收起。分页、选项区滚动、缩放、历史恢复与布局变化不触发折叠。输入法组字或其他模态窗口正在处理按键时，Esc 不作用于问答卡。

折叠条显示问题标题和「展开」按钮，按需补充页码、当前页选择数及输入状态。回到底部不自动展开。展开时保留同一请求的当前题、各页答案、输入内容和选项滚动位置，不主动滚动消息列表。新请求从首题开始。

折叠只影响当前视图，不产生聊天消息，不提交、跳过或取消问题，不改变等待状态。权限审批、A4P 授权、计划审批和技能包确认保持原交互。
