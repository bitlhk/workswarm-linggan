---
id: B_20261215_1937_swarmflow_trace
title: Swarmflow 后台模型串入后续前台轮次
type: B
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/observability
files:
  - jiuwenswarm/observability/linggan_trace.py
  - jiuwenswarm/observability/swarmflow_trace_patch.py
  - tests/unit_tests/observability/test_swarmflow_trace_patch.py
designs: []
design_note: 依据现有 Trace 身份契约与已确认的项目内运行时补丁范围修复，无独立设计文档。
---

# Swarmflow 后台模型串入后续前台轮次

## 现象与影响

同一 Session 的前台 A 发起 RSI 后台工作流并结束。此后发起前台 B，后台 A 的模型调用可能没有父节点，或挂在 B 下却携带 A 的 Turn。B 结束时可能提前关闭仍在等待响应的后台模型 Span，缺失输出和 Token。无需两个前台请求并行即可复现。排查的 9 条轮次不一致记录均能对应到后台 RSI 作业，其中 6 条有 `trace_safety_flush`。

## 关联设计与当前契约

见 [S_01_trace-source-identity](../../../specs/jiuwenswarm/observability/S_01_trace-source-identity.md) 的 Swarmflow 执行约定。本地项目挂接原生工作流入口，RSI 直接复用。未改动插件和 Core 依赖。

## 根因与修复决策

后台任务继承创建时的 ContextVar。前台结束后，原根已关闭，Core 的根查询可能回退到会话注册表中的新根，模型字段又被继承的旧 Agent 覆盖。仅修补网关请求头不能恢复已被前台清理的模型 Span。

在工作流执行边界单独绑定根，按任务清除继承的 Agent 和工具观测状态，保留业务与权限上下文。发起来源仅取创建时绑定及运行日志旁的关联记录。模型回调在沙箱会话切换时仍能定位工作流。控制命令与业务任务各有自己的 Trace，恢复沿用发起 Turn。

## 回归证据与适用范围

基于 Swarm `776a7718b` 工作区、官方 Agent Core `405f42082` 与原版 RSI 1.2.7 验证。首轮离线验证中，模型 HTTP 响应和消息推送使用本地替身。

- 原插件后台入口实际执行优化脚本第一阶段。4 次受追踪的模型请求保留发起 Turn，网关 traceparent 精确指向相应模型 Span，输出和 Token 可见，未被前台结束强制关闭。图片能力探测由 Core 显式抑制观测。
- 另一次通过受控工作流函数安排前台 B 结束、暂停和跨轮恢复。原版插件控制入口产生两条独立工作流 Trace，均链接原工具，恢复请求未借用控制轮次。
- 项目回归覆盖提前导入、预演、并发、取消与失败、网关请求头、旧日志、损坏记录、跨会话与跨运行隔离以及未启用观测的行为。

### 2026-12-15 线上链路复验

使用本地带补丁的 Swarm、桌面登录身份和原版 RSI 后台入口，限定第一阶段及单个算术样本。测试驱动构造前台调用和工具上下文，控制第一条后台响应交还 SDK 的时机，使前台 B 在后台 Span 仍开放时结束。消息推送使用本地替身。Auto-sr、执行模型、OTLP、Collector、AgentOps 和 ClickHouse 均走真实服务。

- 6 次请求均返回 HTTP 200，第一阶段完成。4 次后台任务调用和 1 次前台调用在网关表与 AgentOps 模型 Span 间逐条匹配了 Trace ID、父 Span、Turn、业务名称和 Token。模型输出非空，无强制关闭标记。额外的图片能力探测缺少模型 Span 和 Turn，不计入这 5 条关联。
- 工作流根单独入库，来源字段精确指向发起 Trace 的工具 Span。4 次后台模型调用合计输入 8435、输出 4145 Token。初次验证时，线上任务关联查询限定两类用户根的 scope，未将这 4 次调用归入发起 Turn 的任务费用。

AgentOps 更新关联查询后复验，4 次后台调用合计 0.062610 元，均已归入发起 Turn。测试窗口共 5 次调用关联到 2 个用户 Turn。近七天对比中，网关上报总费用未变。

## 防错模式与资料同步

跨轮作业的父节点、Turn 与模型请求头应一起验证。Session 级最新根不能代替发起时上下文。检查前台结束后后台在途 Span 是否仍处于记录状态，并确认其最终输出、用量及关闭原因。已同步来源契约和自动测试。

## 遗留与后续

未运行完整六阶段、桌面聊天 UI 或线上暂停恢复。独立工作流不新增评判任务。缺少原始工具或来源不一致时，AgentOps 保留流量统计并跳过已核验归属。升级 Core 时复测 runner 的引擎引用、观测 ContextVar、回调查根及暂停恢复路径。
