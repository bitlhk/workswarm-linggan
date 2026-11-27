---
id: B_20261124_1652_desktop-config-startup-retry
title: 桌面端冷启动时配置读取失败提示
type: B
author: EagleZhou
author_email: zhousai5@huawei.com
designs: []
design_note: 沿用 Electron 提前加载界面与网关配置读取协议，无独立设计文档。
modules:
  - jiuwenswarm/channels/web/frontend
files:
  - jiuwenswarm/channels/web/frontend/src/App.tsx
  - jiuwenswarm/channels/web/frontend/src/services/desktopStartupConfig.ts
  - jiuwenswarm/channels/web/frontend/tests/appCollaborationSnapshot.test.mjs
---

# 桌面端冷启动时配置读取失败提示

## 现象与定位

Electron 静态服务一旦可以访问，就会提前加载主界面。端口开始监听与 AgentServer 工作进程就绪之间仍有初始化窗口。现场日志显示首次 `config.get` 进入 AgentServer 时工作进程仍在初始化。运行时就绪后，经网关执行相同的请求成功。原始请求的失败码和返回时间未记录，无法确定首次提示对应网关拒绝还是客户端超时。

## 修复与回归

桌面端首次读取配置期间展示正在连接状态。网关暂不可用、运行时预热及暂时性连接故障或超时进入 30 秒重试窗口。成功后应用配置并清除提示。确定性失败或重试用尽时使用默认配置并提示刷新桌面窗口。

前端回归测试执行实际配置回调，覆盖网关暂不可用、运行时预热、重试成功、超时用尽、确定性失败和浏览器读取失败。现场日志属于修复前的启动记录。自动化验证使用模拟 RPC 和时钟。

## 2026-11-26 统一桌面启动等待

桌面首次配置加载完成前使用统一等待页，避免提前挂载广场等页面并发起业务请求。暂时性配置错误沿用 30 秒重试窗口；配置失败不再将 initialDataLoaded 标记为完成。首次连接或初始化等待超过 120 秒显示超时，提供刷新重试按钮。明确失败或重试用尽显示启动错误；成功后自动展示业务界面。该门禁以首次 config.get 成功及初始化读取结束为条件，未引入独立的所有后端子服务健康检查。

配置回调回归 13 项通过。最新版实机冷启动等待界面仍需复验，不能用之前的启动成功记录替代。
