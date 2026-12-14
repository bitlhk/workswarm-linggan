---
id: S_06_managed-ssas
title: AgentSSAS 桌面观察事件交付和拦截边界
type: S
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/server/runtime/agent_adapter
  - jiuwenswarm/resources
  - scripts
files:
  - jiuwenswarm/server/runtime/agent_adapter/interface_deep.py
  - jiuwenswarm/server/runtime/agent_adapter/ssas_managed.py
  - jiuwenswarm/server/runtime/agent_adapter/ssas_moss_patch.py
  - jiuwenswarm/server/runtime/agent_adapter/ssas_service.py
  - jiuwenswarm/resources/config.yaml
  - scripts/jiuwenswarm.spec
  - tests/unit_tests/test_ssas_managed.py
  - tests/unit_tests/test_ssas_moss_patch.py
  - tests/unit_tests/test_ssas_rail_assembly.py
---

# AgentSSAS 桌面观察事件交付和拦截边界

## 作用范围

Deep 与 Code 共用 `_build_ssas_rail`。保留 `ssas.enabled` 和 SDK 环境变量的配置语义。仅在有效模式为 `inprocess`、策略为 `observe_only`、策略表非空且所有动作都是 `allow` 时，可将后端替换为 `ManagedSSASBackend`。布尔配置 `ssas.managed_observation` 缺省取 `JIUWENSWARM_DESKTOP == "1"`。普通后端和异步观察后端使用独立的缓存键。外部 HTTP 后端和需要即时决策的策略沿用 SDK 的请求与决策路径。

## 返回语义与进程

观察上报按事件循环内的入队顺序处理。成功入队时返回空风险结果，仅用于全放行策略。后台报告不能撤销已执行的工具。即时拒绝依赖工具执行前返回的安全决策。观察任务不改变权限审批、Hook 顺序或同步决策异常时的 SDK 行为。

Worker 首次有待处理事件时通过管道交付配置及随机凭据。子进程仅在回环地址上监听系统分配的端口。SDK 处理事件后，平台等待其后台任务完成再确认投递。子进程随控制管道关闭退出，Worker 事件循环终止时取消消费者。每个存储目录仅一个消费者持有投递锁，部署不同策略应隔离目录。

## 存储与恢复

`ssas_core.db` 同目录下的 `pending_observations.db` 含未确认事件内容。按原始序列化数据计算总量上限 256 MiB。SQLite 写入在线程完成，提交后才返回。写入失败或超过上限时向 SDK 上报异常，沿用其记录警告、继续执行的行为，新事件可能缺失。传输异常时按 1 到 60 秒退避重试队首。下次启用同目录的托管观察后端会继续投递。收到确认前崩溃可能重复投递，SDK 内部自行处理的存储或分析错误不由 HTTP 成功保证。重启会重建 SDK 进程内分析历史。

入队时通过 Pydantic 的 `TypeAdapter.dump_json` 将整个事件编码为 UTF-8 JSON。`payload.content` 中的消息、模型响应及工具结果使用模型的公开结构化字段，私有渲染缓存不进入队列。无法编码的值在 SQLite 写入前抛错，禁止把未知对象静默替换为字符串。验收时应对照业务事件检查原始事件数量、类型、调用顺序和关键字段，单独检查队列为空无法发现入队前的失败。

## 观察进程内的 AgentMoss 扫描复用

服务校验观察策略和本地凭据后，在创建 SDK 分析器前调用 `apply_ssas_moss_patch()`。仅适配 `openjiuwen-security==0.0.1b2` 的 AgentMoss 策略模块。未匹配版本、缺失兼容接口或已有替换时保留现有检测器。外部服务、同步拦截进程和 SDK 安装文件不变。

每个检测器在其分析器锁内最多保留 128 条最近使用的派生结果。达到 16,384 字符的文本按 SHA-256 摘要、扫描方法、发现项和当前敏感规则匹配。缓存不保存原始提示词文本，资源、指纹和敏感类别按副本返回。超限结果仍由 SDK 完整处理，跳过缓存。每次调用重新构图、传播标签、评估策略和生成证据，不复用风险结论。升级依赖时先对照原生检测器验证结果和缓存隔离，再更新兼容版本。

## 回归入口

运行 `tests/unit_tests/test_ssas_managed.py`、`tests/unit_tests/test_ssas_moss_patch.py` 与 `tests/unit_tests/test_ssas_rail_assembly.py`。复测时分别统计调用方等待、后台排空、事件和告警，不能将入队成功当作完成检测。证据见 B_20261214_1800_ssas-event-loop。
