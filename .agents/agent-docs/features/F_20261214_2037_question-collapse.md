---
id: F_20261214_2037_question-collapse
title: 收起问答卡片以查阅历史对话
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/channels/web/frontend
files:
  - jiuwenswarm/channels/web/frontend/src/components/ChatPanel/index.tsx
  - jiuwenswarm/channels/web/frontend/src/components/InteractionSlot/index.tsx
  - jiuwenswarm/channels/web/frontend/src/components/InteractionSlot/InteractionPrompt.tsx
  - jiuwenswarm/channels/web/frontend/src/components/InteractionSlot/InteractionSlot.css
  - jiuwenswarm/channels/web/frontend/src/i18n/locales/zh.json
  - jiuwenswarm/channels/web/frontend/src/i18n/locales/en.json
  - jiuwenswarm/channels/web/frontend/tests/skillPackagePrompt.test.mjs
  - docs/zh/对话.md
  - docs/en/Conversation.md
designs: []
design_note: 用户在对话中确认折叠和查看历史时自动收起的方案，权限审批排除在外。无独立设计。
---

# 收起问答卡片以查阅历史对话

长选项会挤压消息区。主对话将历史滚动容器交给普通问答卡片，监听用户操作，避免调整布局或加载历史时误收起。卡片内容保持挂载，折叠状态和草稿按会话与请求隔离。行为契约见 S_01_question-collapse。

在 Windows 上运行 `node scripts/test-skill-package-prompt.mjs`、`node scripts/test-permission-answer-transport.mjs` 和历史恢复、分页相关的三个 Node 测试文件，共 149 项通过。使用本地 Chrome 和真实前端组件搭配模拟问答，在 960×720 与 620×620 窗口验证滚轮、标题、Esc、分页、草稿和阅读位置。未重打桌面安装包，未发起真实模型调用。
