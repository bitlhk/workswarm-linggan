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
