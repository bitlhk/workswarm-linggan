---
id: F_20261215_1020_gateway-turn-correlation
title: 语义网关按业务名称核验 Swarm 任务归属
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
modules: [agent-solution_ops/common/agent-ops]
files:
  - agent-solution_ops/common/agent-ops/configs/sql/clickhouse/query/task_judge/discover.sql
  - agent-solution_ops/common/agent-ops/configs/sql/clickhouse/query/sr/turns.sql
  - agent-solution_ops/common/agent-ops/configs/sql/clickhouse/query/sr/agents.sql
  - agent-solution_ops/common/agent-ops/configs/sql/clickhouse/query/sr/requests.sql
  - agent-solution_ops/common/agent-ops/configs/sql/clickhouse/query/sr/overview.sql
  - agent-solution_ops/common/agent-ops/src/agent_observe/domain/task_judge.py
  - agent-solution_ops/common/agent-ops/src/agent_observe/api/routes/ao/semantic_gateway.py
  - agent-solution_ops/common/agent-ops/tests/integration/test_semantic_gateway_otlp.py
  - agent-solution_ops/common/agent-ops/tests/unit/agent_observability/test_task_judge_turn.py
  - agent-solution_ops/common/agent-ops/web/assets/semantic-gateway.js
  - agent-solution_ops/common/agent-ops/web/index.html
  - agent-solution_ops/common/agent-ops/docs/semantic-gateway-deploy.md
designs: [D-20261215-1002-gateway-turn-correlation]
---

# 网关参与的整轮任务

## 2026-12-15 实施

AgentOps 提交 `eee5418c` 已推送至 `feat/agent-ops-sr-otlp`。部署时保留线上面板已有改动，将关联补丁合并到同一候选版本。Web 与评判服务一起切换，沿用原有评判库、Collector 和 SR。未迁移历史数据。

评判任务发现移除业务名白名单，保留来源、根、作用域、版本及会话约束，跨 Trace 恢复时检查根名称一致。入口名称与应用根去首尾空格后区分大小写。入口、模型调用和应用根必须同 Turn，父 Span 必须精确匹配，内部执行者名字不参与。已有会话加 Turn 的评判键对应多个业务名称时排除。已知环境不同时排除，线上历史 Swarm 明细的环境字段为空，沿用单项目部署范围。多环境共用项目时须先补齐环境并隔离评判键。

网关上报的任务数与费用独立于评判结果。未核验请求不扩大完成率分母。对可唯一对应已核验任务的上报组，仅合并其计费归属。未增加模型调用。

## 验证与遗留

仓库提交和实际发布候选版本分别通过 93 项测试。隔离 OTLP、Collector、ClickHouse 与临时评判库验证了跨 Trace 恢复、并发同 Turn ID、重放、鉴权失败、不同环境、项目和业务名冲突。Swarm 明细为合成样本，两个已核验任务分别完成和未完成，完成率 50%，覆盖率 100%。

生产只读比对 194 个 Turn，任务键和版本一致。发布后健康检查通过，未认证请求返回 401，评判服务正常扫描。抽查近 24 小时的 2326 个请求与分组总和一致，16 个上报 Turn，0 个通过关联校验。最近一小时的 475 个网关入口均缺少父 Span。待 SR 恢复透传后用真实业务请求复核。

复核时 Swarm 当前发现范围增长到 195 个 Turn，新旧规则仍无差异。其中 72 个证据读取失败，另有 3 个重试中，均未算作未完成。发布前后日志都有 ClickHouse 结果或内存超限，证据查询和工作进程的限制未变。本次未扩大资源限额或重跑历史评判。
