---
id: S_01_plugin-marketplace
title: 插件市场列表归属与操作契约
type: S
author: lizhiyuan
author_email: lizhiyuan65@huawei.com
modules:
  - jiuwenswarm/server/runtime
  - jiuwenswarm/channels/web/frontend
files:
  - jiuwenswarm/server/runtime/extension_package_manager.py
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/MarketplacePage.tsx
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/MyMarketCard.tsx
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/MarketCard.tsx
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/PluginDetailPage.tsx
  - jiuwenswarm/channels/web/frontend/src/components/ChatPanel/ExtensionPickerPanel.tsx
  - jiuwenswarm/server/runtime/agent_adapter/interface.py
---

# 插件市场列表归属与操作契约

最近修订日期：2026-11-25。

## 范围与事实源

本契约适用于 `plugin_packages.list` 和 Web 的插件广场、我的插件、插件详情。
插件目录中的 `manifest.json` 仅证明存在包定义；安装状态来自 `marketplace.json` 的对应记录。
安装记录不存在时按未安装处理，不凭目录存在推断已安装，不清理用户草稿。

## 列表归属

- `filter=mine` 只返回已安装插件；本地草稿、未安装本地包和未完成安装的 Hub 包均不返回。
- Web 插件广场列表与搜索使用 `filter=builtin+hub`，只返回 builtin/Hub，不展示未安装的 local 草稿。
- Hub 插件继续使用市场资产 ID 展示，以 `packageName` 关联本地目录，筛选不改变身份映射。
- 旧 `filter=local` 的兼容语义保持；专家、专家团、连接器列表不随插件规则改变。

## Web 操作

- 我的插件卡片提供“使用”，不得调用安装；依赖未就绪时可以进入详情处理连接。
- 广场未安装插件保留“安装”；已安装插件保留“使用”。
- 从我的扩展进入详情时不提供“安装”。实际使用仍要求插件已安装且依赖已就绪。
- 我的连接器继续保留其安装、连接、使用流程，不套用插件的按钮规则。

## 新会话默认选择

- 桌面端和 Web 的普通单智能体新会话通过 `chat.send.use_default_plugins` 请求默认插件。服务端在对话运行和连接器装配前按本地安装记录解析已安装、已就绪的插件，沿用 `plugin_names` 的运行时装载及存档流程。显式或已保存的列表优先，包括空列表。
- RSI Harness 版本包继续由专用入口选择。Work 模式沿用 TTSE 限制。Team、Auto Harness、Design 和三方专家会话跳过此默认选择。
- 用户打开扩展面板时沿用面板已有的列表请求，默认开启符合条件的插件。修改开关后保存明确选择，草稿恢复和首条消息沿用这份选择。扩展页「使用插件」提供的明确选择优先，历史会话从 `session_equipment` 恢复。

## 已知限制

本地创建或导入后的安装失败、依赖连接取消或页面刷新，可能留下未安装的 local 包。
文件保留，当前两个列表均不提供这类包的管理入口；同 ID 再次创建或导入仍可能被现有目录占用检查拒绝。
失败草稿的恢复与清理方式未在本次修复中扩展，后续需单独确定产品规则。

## 验证入口

后端通过插件本地列表与 Hub 聚合列表验证安装筛选、来源映射及兼容行为；
前端通过卡片与详情的渲染、点击行为验证操作限制，并覆盖广场及我的连接器对照。
