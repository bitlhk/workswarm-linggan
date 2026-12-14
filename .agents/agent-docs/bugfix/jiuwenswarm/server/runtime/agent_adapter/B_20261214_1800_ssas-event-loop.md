---
id: B_20261214_1800_ssas-event-loop
title: 桌面安全观察计算阻塞工具调用
type: B
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/server/runtime/agent_adapter
  - jiuwenswarm/resources
  - scripts
files:
  - jiuwenswarm/server/runtime/agent_adapter/interface_deep.py
  - jiuwenswarm/server/runtime/agent_adapter/ssas_managed.py
  - jiuwenswarm/server/runtime/agent_adapter/ssas_service.py
  - jiuwenswarm/resources/config.yaml
  - scripts/jiuwenswarm.spec
  - tests/unit_tests/test_ssas_managed.py
  - tests/unit_tests/test_ssas_rail_assembly.py
designs: []
design_note: 用户确认在平台隔离观察计算和异步上报，保持 SDK 不变，未另建设计文档。
---

# 桌面安全观察计算阻塞工具调用

## 现象与根因

桌面版 0.2.10 的 FRC 1.2.2 长会话回放出现模型结束至取题等待 25.719 秒、插件执行 0.099 秒的样本。等待开始后的 10 秒内，199 个工作线程采样中 195 个落在 AgentMoss 行为图分析。SDK 在 Worker 事件循环启动 notify 协程，历史事件分解和正则扫描期间无法让出执行权。单独异步化统计写入无法解决这段阻塞。

## 修复决策

见 S_06_managed-ssas。仅观察且全放行的本地策略用独立进程执行，Worker 等待后台线程写入持久队列。独立 HTTP 请求仍可能被服务端计算拖慢，所以串行发送也从工具调用路径移出。需要拦截时继续等待原始后端，禁止共用异步观察缓存。SDK 未修改。

## 验证范围

Windows、Python 3.12.14、openjiuwen-security 0.0.1b2。按原顺序从桌面复现库读取第 43 到 85 条原始事件，两个独立空目录分别启动原始后端和平台托管后端。每次 report_event 后 sleep 10 ms 模拟后续协程等待调度，计入提交时间。实际系统调度可能超过 10 ms。未重跑线上模型或重新打包桌面客户端。

| 指标 | 原进程内 | 托管观察 |
|---|---:|---:|
| 12 次 tool_input 中位耗时 | 8.363 秒 | 0.031 秒 |
| 43 条事件提交总耗时 | 147.950 秒 | 2.279 秒 |
| 全部后台分析完成 | 147.950 秒 | 164.607 秒 |
| 原始事件、解析事件、告警 | 43、65、35 | 43、65、35 |

两组事件类型、会话和时间戳序列一致，告警等级、类型、会话和 trace 标识序列一致。托管队列最终为空。上述为一次隔离回放，机器负载和后台轮询会影响总时间。后续收紧全放行检查和调整空闲队列检查，运行两组定向 pytest 共 18 项通过，包含真实子进程、HTTP 鉴权、队列恢复、失败重试及模拟 critical 返回时的拒绝等待。

## 2026-12-14 桌面联调补充

首次托管回放的业务用时 73.69 秒，但只有 33 条原始事件。SDK 传入的字典嵌套 SystemMessage、AssistantMessage、RelayedToolOutput 和 ToolOutput。标准 JSON 编码在写队列前分别失败 12、12、10 和 1 次。SDK 捕获异常并放行，因此无法通过队列长度或业务完成状态识别漏报。此前离线测试直接读取已序列化数据，未覆盖此边界。平台改用 Pydantic 结构化序列化，测试覆盖四类对象、私有渲染文本排除以及未知对象写入失败。最终两组定向测试 23 项通过。

通过 Electron 开发入口运行源码版，使用 FRC 1.2.2 和本地固定模型回复。历史前 2876 行一致，首轮 159 条历史工具返回的哈希相同，5 组题面、交卷参数和请求配对均已核对。沿用原版已完成的 3 组数据，用户消息至第 3 组外层交卷结果从 208.11 秒降到 26.85 秒，6 次模型结束至内层工具开始的累计耗时从 128.34 秒降到 2.70 秒。原版第 7 次调用已取消，缺少 5 组完整用时。单次回放的初始化和模型区间也有变化，不能把时间差全归于序列化修复。

本轮 5 组业务成功完成用时 38.55 秒。逐项核对 68 条原始事件，含开始和结束各 1 条，模型输入输出各 12 条，工具输入输出各 21 条。原始事件标识无重复，模型和工具聚合记录分别为 12 和 21 条。自用户消息起约 254.47 秒观测到全部入库，约 254.47 秒观测到队列清空。独立轮询间隔约 0.35 秒。待办回调和独立遥测导出仍有与原版相同的报错，本次验证范围为本地 AgentSSAS 事件交付。

## 遗留

本次缩短调用方等待，后台仍需执行完整分析。长时间吞吐量不足可能导致积压。需在打包桌面版上复验子进程启动和持续负载下的积压情况。真实风险的识别能力取决于 SDK 的同步授权订阅，拒绝路径测试不覆盖检测模型准确率。
