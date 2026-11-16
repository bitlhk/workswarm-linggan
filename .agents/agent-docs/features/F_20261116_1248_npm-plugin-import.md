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
author: null
author_note: 历史作者待确认；缺少原 owner 和可靠创建署名
designs: null
design_note: 历史设计关联待核实，不等同于没有关联设计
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
