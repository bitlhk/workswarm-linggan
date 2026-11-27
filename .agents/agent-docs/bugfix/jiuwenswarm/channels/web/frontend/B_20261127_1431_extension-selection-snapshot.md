---
id: B_20261127_1431_extension-selection-snapshot
title: 默认扩展与会话开关使用同一份选择快照
type: B
author: EagleZhou
author_email: zhousai5@huawei.com
designs: []
design_note: 用户明确要求保留新会话默认开启可用扩展，同时保证加号开关与实际加载一致且可控制。
modules:
  - jiuwenswarm/channels/web/frontend
files:
  - jiuwenswarm/channels/web/frontend/src/App.tsx
  - jiuwenswarm/channels/web/frontend/src/hooks/useWebSocket.ts
  - jiuwenswarm/channels/web/frontend/src/utils/enabledExtensions.ts
  - jiuwenswarm/channels/web/frontend/src/components/ChatPanel/ExtensionPickerPanel.tsx
  - jiuwenswarm/channels/web/frontend/tests/ttseWorkMode.test.mjs
---

# 默认扩展与会话开关使用同一份选择快照

## 现象与根因

本机普通 Work 新会话在提问后因财富助理的 customers MCP 加载失败而报错，加号中插件开关却显示关闭。实际请求包含 use_default_plugins=true，服务端选择了已安装且连接就绪的插件，但新建真实会话的前端 runtime 没有这份选择。默认选择只在 new 草稿中临时推导，迁移后的会话数组仍为空，失败返回也未能恢复插件选择，造成实际加载与 UI 不一致。不能由连接取消错误进一步推断网关鉴权失败。

## 修复决策

保留新会话默认开启可用插件。选择器与发送前准备共用默认过滤和适用范围；创建真实会话前拉取 mine 目录，将默认选择物化为明确草稿快照，再沿用现有迁移逻辑发送 plugin_names/mcp。已操作的开关（包括全部关闭）优先，不再由 Web 发送 use_default_plugins 触发独立的后端选择。列表读取期间的用户操作优先；失败则保留草稿，不执行隐藏默认回退。已有会话未恢复时继续省略字段，恢复后沿用历史选择。

本次不改变 MCP 本身连接行为或插件加载失败策略，也不改写用户现有会话配置。后端保留旧默认字段兼容入口。

## 验证

前端选择器交互与默认准备测试 8 项通过，包含默认开启、手动关闭后新会话迁移、从未打开选择器的默认快照、目录加载期间改动开关、目录读取失败，以及既有 TTSE 与模式限制。装备参数测试 3 项、新会话草稿测试 9 项通过。完整前端构建与 git diff --check 通过。隔离 Chrome 使用构建产物与模拟 WebSocket，从加号扩展面板进入，分别验证默认开启和手动关闭后首次 chat.send 的 plugin_names，与模拟插件加载失败返回后的开关状态逐一一致；请求不含 use_default_plugins。截图位于本机临时目录 extension-switch-before/after-False/True.png。未向真实 MCP 或真实模型发起请求。
