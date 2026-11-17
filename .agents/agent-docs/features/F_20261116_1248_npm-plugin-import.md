---
id: F_20261116_1248_npm-plugin-import
title: 从 npm 导入 WorkSwarm 插件
type: F
modules:
  - jiuwenswarm/server/runtime
  - jiuwenswarm/channels/web/frontend
files:
  - jiuwenswarm/server/runtime/marketplace/npm_plugin_source.py
  - jiuwenswarm/server/runtime/extension_package_manager.py
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/UploadFileCreateModal.tsx
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/LingganSquare.tsx
  - jiuwenswarm/server/runtime/agent_adapter/interface.py
author: EagleZhou
author_email: zhousai5@huawei.com
designs: []
design_note: 按用户明确的 npm 导入及灵感广场开发需求实施，无独立 D 文档。
---

# 从 npm 导入 WorkSwarm 插件

插件市场的导入弹窗接受 npm 包名及固定版本。Web 客户端在原导入请求的 path 中携带 `npm:` 引用。服务端读取公开 registry 的版本元数据，校验 SHA-512 并取出原生 ZIP，随后使用既有导入器。插件市场在导入成功后发起既有安装请求。

[插件安装说明](../../../docs/zh/PluginInstallation.md) · [原生插件运行规约](../specs/jiuwenswarm/server/runtime/agent_adapter/S_03_native-plugin-runtime.md)

## 验证

- npm 下载定向测试及现有本地 ZIP 回归共 12 个用例通过。Web 插件替换与 connector 续跑共 10 个用例通过。
- Chromium 验证中英文导入弹窗的输入、确认状态与提交值。
- 使用金融组件项目生成的 npm tarball 和模拟 registry，验证 WorkSwarm 安装记录及锁定的 openJiuwen SDK 原生挂载。通过已挂载工具查询现有演示产品 MCP，返回搜索结果及 P001、P002 的详情。
- 公开 registry 的精确版本查询经过单独实测。金融插件发布和真实模型答复质量待验证。

## 灵感 registry 路由

`@linggan/` 引用固定走灵感 registry。使用已公开的 `@linggan/dsh-wealth-assistant@0.1.0-alpha.1` 实测精确版本查询、tarball 下载及摘要校验，随后由原生 ZIP 检查拒绝 DSH 包。定向测试覆盖灵感 scope 的成功下载。


## 灵感 npm 仓安装入口

「我的扩展」的「创建」菜单提供独立的「从灵感 npm 仓安装」入口。客户端用 `npm:linggan:` 显式指定来源。服务端按包名主体校验 `workswarm-`，接受任意 scope 或无 scope，并要求固定版本。通用导入入口继续接受文件和原有 npm 引用。

验证使用当前扩展市场前端和真实 WorkSwarm 安装处理器，通过隔离 WebSocket 服务连接 Chromium。实际从灵感仓下载并安装 `@linggan-studio-872/workswarm-wealth-assistant@0.1.0`，核对了已安装版本、页面「使用」按钮和中英文入口。新增校验和既有下载、ZIP 回归共 20 项通过，前端插件替换和连接器流程 10 项通过。

## 2026-11-17：灵感广场

用户明确要求把隐藏在创建菜单中的灵感安装能力扩展为可浏览的广场。本次沿用 npm 导入的实现记录，不新增独立设计；旧的手动固定版本安装入口继续有效。

扩展页顶部新增「灵感广场」，与插件广场、连接器广场及我的扩展并列。复用 PageCard 展示完整包名、源提供的版本与简介，支持名称/简介搜索、刷新和点击安装。服务端复用 `plugin_packages.list` 的鉴权及路由，通过显式 `source=linggan` 返回独立目录形状；不把 npm 搜索结果伪装成 Hub 原生卡片。读取全部搜索分页，过滤包名主体与可导入版本、去重排序，上游错误或分页不完整明确失败。

安装绑定卡片版本，经既有 npm 下载/原生导入后调用安装 store，仍使用原有依赖连接续跑。导入后的原生 ID 留在当前页面实例内用于失败重试，避免再次导入导致冲突；只有 store 确认安装成功时显示已安装。npm 包名与原生插件 ID 可能不同，未通过名称猜测已安装状态；离开广场后以「我的扩展」为安装清单。目录可见不代表包内 ZIP 合规，完整性及原生 ZIP 校验仍在安装时执行。

本次验证：

- `python -m pytest -o addopts='' tests/unit_tests/server/marketplace/test_npm_plugin_source.py -q`：22 项通过，含分页、包名主体过滤、无效目录和上游失败。
- `node --test tests/pluginReplacement.test.mjs tests/pendingConnectorFlow.test.mjs tests/lingganSquare.test.mjs`：15 项通过。新增 5 项覆盖精确版本安装、安装失败重试、列表错误与刷新、搜索及重复点击；PageCard 复用后新增 5 项再次通过。
- Chromium 从真实 `registry.linggan.top` 列表发现 `@linggan-studio-872/workswarm-wealth-assistant@0.1.0`，点击广场安装按钮，通过真实 `JiuWenSwarm._handle_package_catalog_request` 完成下载、原生导入与安装。隔离数据目录核实允许安装状态及落盘版本为 `0.1.0`，中英文入口均通过。
- 浏览器使用源码副本与隔离 WebSocket 服务，未覆盖生产 Gateway 的完整部署链路；未运行格式化或静态检查。截图保存在本次环境 `/tmp/linggan-square-zh.png`、`/tmp/linggan-square-en.png`，不提交运行产物。
