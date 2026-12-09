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
---

# 插件市场列表归属与操作契约

最近修订日期：2026-11-16。

## 范围与事实源

本契约适用于 `plugin_packages.list` 和 Web 的插件广场、我的插件、插件详情。
插件目录中的 `manifest.json` 仅证明存在包定义；安装状态来自 `marketplace.json` 的对应记录。
安装记录不存在时按未安装处理，不凭目录存在推断已安装，不清理用户草稿。

## 列表归属

- `filter=mine` 只返回已安装插件；本地草稿、未安装本地包和未完成安装的 Hub 包均不返回。
- `filter=builtin+hub` 继续提供广场目录，保留已安装与未安装插件。
- Hub 插件继续使用市场资产 ID 展示，以 `packageName` 关联本地目录，筛选不改变身份映射。
- 旧 `filter=local` 的兼容语义保持；专家、专家团、连接器列表不随插件规则改变。

## Web 操作

- 我的插件卡片提供“使用”，不得调用安装；依赖未就绪时可以进入详情处理连接。
- 广场未安装插件保留“安装”；已安装插件保留“使用”。
- 从我的扩展进入详情时不提供“安装”。实际使用仍要求插件已安装且依赖已就绪。
- 我的连接器继续保留其安装、连接、使用流程，不套用插件的按钮规则。

## 验证入口

后端通过插件本地列表与 Hub 聚合列表验证安装筛选、来源映射及兼容行为；
前端通过卡片与详情的渲染、点击行为验证操作限制，并覆盖广场及我的连接器对照。


## 灵感目录与安装来源

- 灵感广场使用 `/platform-catalog/api/packages?platform=WorkSwarm`，在服务端按平台筛选后分页；不再用旧 npm 搜索结果字段猜测平台。
- 目录访问、npm 下载和灵感卡片状态聚合位于 `marketplace/npm_plugin_source.py`。下载后仍调用原生导入与安装检查，复用连接器检查、系统包冲突确认和失败回滚。
- 安装来源固定到 npm 包名、版本和内容摘要，更新使用明确版本；来源记录只证明本地安装状态，不冒充实际运行版本。
- 灵感卡片点击进入详情；未安装显示安装，可更新显示更新，否则显示不可重复安装的已安装按钮。最新版本和本地版本分别展示。
- 新会话复用 0.2.10 原生 `default_enabled` 与会话禁用列表；仅开启包声明默认启用的插件，用户可手动切换。不迁入旧版安装即默认全开逻辑。
