---
id: F_20261209_0929_linggan-card-labels
title: 灵感广场标题、分类与导航展示
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
designs: []
design_note: 用户明确要求干净标题、版本优先的作用域标签、灵感默认入口及展示名和课程分类切换，最终分类顺序为全部、课程基线、课程开发、其他；无独立设计。
modules:
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket
  - jiuwenswarm/channels/web/frontend/src/components/ui
  - jiuwenswarm/server/runtime/marketplace
files:
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/LingganSquare.tsx
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/LingganSquare.css
  - jiuwenswarm/channels/web/frontend/src/components/ui/PageCard/PageCard.tsx
  - jiuwenswarm/channels/web/frontend/src/components/ui/EntityHeader/EntityHeader.tsx
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/index.tsx
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/MarketplacePage.tsx
  - jiuwenswarm/channels/web/frontend/tests/lingganSquare.test.mjs
  - jiuwenswarm/channels/web/frontend/src/services/pluginPackagesApi.ts
  - jiuwenswarm/server/runtime/marketplace/npm_plugin_source.py
  - tests/unit_tests/server/marketplace/test_npm_plugin_source.py
  - jiuwenswarm/channels/web/frontend/src/i18n/locales/zh.json
  - jiuwenswarm/channels/web/frontend/src/i18n/locales/en.json
---

# 实施与当前行为

灵感广场卡片优先使用 `displayName`，为空时将 `@scope/name` 拆为标题 `name`，非作用域包保留原名。额外的已安装版本或连接状态仍沿用现有语义。搜索同时包含展示名及完整包名，安装、更新、详情参数与来源识别继续使用完整包名。早期版本曾展示作用域标签，后续作者行方案已替代该标签。

保留既有 PageCard 与 EntityHeader 的单行省略方式，放不下的标签仍收成省略号。用户撤销换行要求后，撤回本次共享 UI 组件的全部候选改动，只调整灵感广场的标签顺序。

后续按用户要求将普通扩展页面的标签顺序调整为“灵感广场、插件广场、连接器广场、我的扩展”，点击扩展时默认进入灵感广场。显式跳转“我的扩展”的管理入口保持原意，企业模式原有连接器入口及可见性限制保持不变。

随后按用户要求透传 `displayName` 和 `catalogLabels`，标题优先使用展示名，缺失或空白时回退去作用域的包名。使用原生 CategoryTabs 在插件广场相同层级显示“全部 / 课程基线 / 课程开发 / 其他”，默认全部；课程筛选与安装状态、搜索相交，展示名也可用于搜索。无已知课程标签归入其他；上游仍未标注课程标签的包不会消失，可从全部或其他查看。接口归一化及筛选契约维护于 `S_01_plugin-marketplace`。

作者字段接入后按用户要求删除 `@scope` 标签，显示“作者：`authorName-authorAccountId`”，前缀进入中英文资源；姓名或 ID 为空时只显示有效项，两项均缺失则不占行。首次实现放在介绍下方，用户纠正后改为版本标签下方、介绍上方的元信息行。PageCard 经 EntityHeader 提供通用可选 `metaExtra` 插槽；原候选 `footer` 已撤回，未传插槽时保持既有结构。高度增长和作者折行样式仅作用于 LingganSquare 的卡片类，不改其他卡片样式。API 的作者字段归一为空字符串以兼容 `authorName: null` 的现有数据。

# 验证

灵感广场 7 项测试通过，覆盖安装、更新、搜索和详情，并核对干净标题及版本、作用域的顺序。确认共享 UI 目录没有遗留差异。最终候选直接 Vite 生产构建通过，本地静态资源已更新。测试采用 JSDOM，不具备真实像素排版证据。没有操作用户桌面界面，未运行格式化或静态检查。改动尚未提交。

后续导航调整通过 `enterpriseUiVisibility.test.mjs` 的 9 项回归及直接 Vite 生产构建，本地静态资源已更新。该轮仅修改默认标签与排序，未增加界面自动化操作。

展示名及课程分类这轮验证：目录解析 25 项、来源与卡片状态聚合 4 项通过；广场前端 10 项、企业模式可见性 9 项通过。最终直接 Vite 构建通过，耗时 79 秒。通过桌面原生恢复信号重启受管后端，保留窗口；首次后台探测处于 Gateway 重启期间收到代理 502，服务就绪后真实 `plugin_packages.list(source=linggan)` 请求成功，14 个包均带规范化字段，6 个包有非空展示名，0 个包有已知课程标签。当前包均可从全部及其他查看，课程两页暂为空。未发送业务工具或模型请求，未操作桌面界面，真实像素布局仍由用户刷新确认。

作者行这轮验证：目录解析 25 项、广场前端 12 项及企业模式可见性 9 项通过，包含作用域标签移除、姓名/ID 组合、部分缺失及完全缺失路径。后端重载后真实目录返回 14 个包，作者姓名均为空、13 个包带作者 ID，当前实际将显示“作者：ID”，不伪造姓名。增加明确作者前缀后的最终直接 Vite 构建通过，静态资源已更新。

作者位置纠正后重跑广场前端 12 项、共享标签行 7 项，均通过；广场测试明确验证作者属于元信息区域、紧随标签行，且位于介绍之前。直接 Vite 生产构建通过，无后端修改或服务重启。

## 2026-12-09：默认进入课程基线

按用户要求将 `MarketplacePage` 的分类初始值及 `LingganSquare` 未传分类时的回退值统一改为 `course-baseline`，替代此前“默认全部”的决定。分类顺序和用户手动切换保持原有行为；无课程标签的包仍可从全部或其他查看。

`npm run test:linggan-square` 的 12 项测试通过，已有分类用例补充验证未传 `course` 时只显示课程基线及双标签包，并保留手动切换全部、课程开发、其他的覆盖。中英文说明和当前 spec 同步更新。直接 Vite 生产构建通过（1 分 37 秒），已更新运行中静态服务读取的前端资源，刷新后生效，无需重启后端。未操作用户桌面界面。
