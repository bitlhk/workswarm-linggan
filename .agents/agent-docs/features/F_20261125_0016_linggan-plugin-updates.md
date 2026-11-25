---
id: F_20261125_0016_linggan-plugin-updates
title: 灵感广场显示本机插件版本并支持更新
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
designs: []
design_note: 用户在会话中确认复用本机安装清单保存灵感来源的方案，无独立设计文档。
modules:
  - jiuwenswarm/server/runtime
  - jiuwenswarm/channels/web/frontend
files:
  - jiuwenswarm/server/runtime/extension_package_manager.py
  - jiuwenswarm/server/runtime/plugin_package_replacement.py
  - jiuwenswarm/server/runtime/marketplace/npm_plugin_source.py
  - jiuwenswarm/server/runtime/agent_adapter/interface.py
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/LingganSquare.tsx
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/MarketplacePage.tsx
  - jiuwenswarm/channels/web/frontend/src/stores/pluginPackageStore.ts
---

# 灵感广场显示本机插件版本并支持更新

## 实施与取舍

插件安装清单按本机插件 ID 保存。同一条记录保留完整灵感 npm 包名、发布版本和内容指纹，既支持导入后重新打开广场再完成安装，也能区分不同 scope 的同名包。npm 发布版本用于广场更新判断。插件包自身的 manifest 版本仍用于运行时装载。已有记录如果缺少来源信息，继续由「我的扩展」管理。

更新复用插件替换的独占和回退流程。目标包经过原生导入校验，确认 ID、连接器和已安装来源后才提交。检测到本机修改时终止更新。完成连接器授权后沿用用户点击的目标版本。详细契约见 [S_03 原生插件运行时](../specs/jiuwenswarm/server/runtime/agent_adapter/S_03_native-plugin-runtime.md#灵感广场目录)。

## 验证

Windows 的 `jiuwenswarm` Conda 环境运行 npm 源和扩展包后端测试，108 项通过，覆盖导入、安装记录、完整 scope、数字版本排序、更新、失败回退、本机修改和目标插件 ID 不匹配。Web 广场组件、替换和连接器续跑测试 16 项通过，前端生产构建成功。

使用生产构建在 Chromium 打开扩展页，验证已安装、可更新、未安装三类卡片及可更新筛选，并点击更新，核对发出的完整包名和固定目标版本。截图存于临时目录，远端发布数据由测试构造。真实灵感仓发版更新尚待验收。
