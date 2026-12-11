---
id: B_20261209_2028_marketplace-build
title: 插件广场阻塞桌面前端构建
type: B
designs: []
design_note: 恢复现有广场页面和包引用输入框的构建与导入行为。
modules:
  - jiuwenswarm/channels/web/frontend
files:
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/MarketplacePage.tsx
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/UploadFileCreateModal.tsx
  - jiuwenswarm/channels/web/frontend/tests/pluginMineActions.test.mjs
author: yansuqing
author_email: yansuqing@huawei.com
---

在发布分支的 Windows 构建中，TypeScript 报出两条重名导入错误、一条字符串属性错误和一条未声明变量错误。广场页面现在只从公共本地化模块导入一次 `localizedText`。导入弹窗直接使用公共输入框返回的字符串，并复用同一弹窗的 `locked` 状态。

以 `ELECTRON=true` 执行 `npm run build`，类型检查和 Vite 构建均通过。界面回归测试使用真实的公共输入框，输入带版本的灵感包引用、点击导入，并核对传给导入回调的完整引用。
