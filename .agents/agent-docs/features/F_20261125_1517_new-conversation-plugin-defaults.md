---
id: F_20261125_1517_new-conversation-plugin-defaults
title: 新建会话默认开启已安装插件
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/server/runtime/agent_adapter
  - jiuwenswarm/channels/web/frontend
files:
  - jiuwenswarm/channels/web/frontend/src/App.tsx
  - jiuwenswarm/channels/web/frontend/src/components/ChatPanel/ExtensionPickerPanel.tsx
  - jiuwenswarm/channels/web/frontend/src/hooks/useWebSocket.ts
  - jiuwenswarm/common/schema/chat_send.py
  - jiuwenswarm/server/runtime/agent_adapter/interface.py
designs: []
design_note: 按用户要求调整已安装插件的会话默认选择，沿用现有安装、连接和会话装备契约。
---

# 新建会话默认开启已安装插件

安装完成后留在扩展页。桌面端和 Web 在新建单智能体任务的普通首条消息中请求默认插件，由服务端按本地安装记录选择已就绪的普通插件。采用现有设备装载、连接器装配与存档流程。

用户确认由服务端确定默认插件，替代上一版的新任务前端预加载。面板沿用打开时已有的列表查询，修改开关时保存当前会话明确的选择。恢复草稿时保留操作，包括全部关闭；扩展页「使用插件」保留明确指定的选择。RSI 版本包继续由专用入口管理，Work 模式沿用 TTSE 限制。

[插件市场与会话默认选择契约](../specs/jiuwenswarm/server/runtime/S_01_plugin-marketplace.md) · [插件安装指南](../../../docs/zh/PluginInstallation.md)

## 验证

- Python 3.12 下运行插件挂载和 RSI 会话套件，共 82 项通过。验证默认安装过滤、连接器并集、实际适配器挂载入口、装备快照、选择优先级和不支持插件的模式。
- Node 22 下运行新会话草稿、装备请求、我的扩展和灵感广场测试，共 34 项通过。
- 会话输入套件 104 项通过，1 项 MoA 断线状态清理失败。同一失败在修改前的 `f78a0633f` 上复现。
- Chromium 通过模拟 WebSocket 服务运行实际页面。灵感广场安装后停留在原页，下一新任务直接发送时携带默认请求且没有重查插件列表。面板显示默认开启，关闭一个插件后，首条消息仍携带另一个，刷新会话后保留选择。真实桌面包及外部模型服务未实测。
