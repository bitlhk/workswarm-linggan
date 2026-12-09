---
id: F_20261209_0929_linggan-card-labels
title: 灵感广场包名拆分与版本标签优先
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
designs: []
design_note: 用户明确要求将作用域移到版本标签行，最终要求版本优先并保留原有单行省略方式，无独立设计。
modules:
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket
files:
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/LingganSquare.tsx
  - jiuwenswarm/channels/web/frontend/tests/lingganSquare.test.mjs
---

# 实施与当前行为

灵感广场卡片将 `@scope/name` 拆为标题 `name` 和作用域标签 `@scope`，非作用域包保留原名。版本标签优先，作用域标签放在其后；额外的已安装版本或连接状态仍沿用现有语义。搜索、安装、更新、详情参数与来源识别继续使用完整包名。

保留既有 PageCard 与 EntityHeader 的单行省略方式，放不下的标签仍收成省略号。用户撤销换行要求后，撤回本次共享 UI 组件的全部候选改动，只调整灵感广场的标签顺序。

# 验证

灵感广场 7 项测试通过，覆盖安装、更新、搜索和详情，并核对干净标题及版本、作用域的顺序。确认共享 UI 目录没有遗留差异。最终候选直接 Vite 生产构建通过，本地静态资源已更新。测试采用 JSDOM，不具备真实像素排版证据。没有操作用户桌面界面，未运行格式化或静态检查。改动尚未提交。
