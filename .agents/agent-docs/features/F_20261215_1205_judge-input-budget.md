---
id: F_20261215_1205_judge-input-budget
title: AgentOps 评判服务按字符估算 64K 输入与分批读取
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
modules: [agent-solution_ops/common/agent-ops]
files:
  - agent-solution_ops/common/agent-ops/configs/deploy/task-judge.env.example
  - agent-solution_ops/common/agent-ops/configs/sql/clickhouse/query/task_judge/evidence.sql
  - agent-solution_ops/common/agent-ops/configs/sql/clickhouse/query/task_judge/bodies.sql
  - agent-solution_ops/common/agent-ops/configs/sql/clickhouse/query/task_judge/model_input.sql
  - agent-solution_ops/common/agent-ops/src/agent_observe/application/task_judge_worker.py
  - agent-solution_ops/common/agent-ops/src/agent_observe/application/task_judge_reader.py
  - agent-solution_ops/common/agent-ops/src/agent_observe/domain/task_judge.py
  - agent-solution_ops/common/agent-ops/src/agent_observe/domain/task_judge_budget.py
  - agent-solution_ops/common/agent-ops/src/agent_observe/infrastructure/deepseek_task_judge.py
  - agent-solution_ops/common/agent-ops/src/agent_observe/shared/task_judge_settings.py
  - agent-solution_ops/common/agent-ops/tests/unit/agent_observability/test_task_judge.py
  - agent-solution_ops/common/agent-ops/tests/unit/agent_observability/test_task_judge_v2.py
  - agent-solution_ops/common/agent-ops/tests/unit/agent_observability/test_task_judge_budget.py
  - agent-solution_ops/common/agent-ops/docs/online-task-judge.md
  - agent-solution_ops/common/agent-ops/configs/sql/clickhouse/query/task_judge/input_sizes.sql
  - agent-solution_ops/common/agent-ops/tests/unit/agent_observability/test_task_judge_turn.py
designs: []
design_note: 需求方在对话中确认采用 64K 预算与本地字符估算，独立于任务归属设计。
---

# 评判证据预算与长任务取数

## 决策

任务原始证据在应用截断前就可能超出 ClickHouse 读取限制。旧查询对历史模型输入使用空值掩码，在出错样本上仍占用大量内存。结构查询改为按 Span ID 分页，只对工具和应用根查询输入长度，按 ID 和字节预算取正文。只单独读取与最终回答匹配的那次模型输入。沿用原有项目和来源校验，不改变业务归属与评判分母。

输入上限可通过 AGENTOPS_TASK_JUDGE_MAX_INPUT_TOKENS 设置，默认 65536。按三个 ASCII 字符约一个 Token、一个非 ASCII 字符约一个 Token 计算，包含消息结构及评判提示词。用户明确不要求精确分词或偏差校准。无需安装分词器，不调用额外的摘要模型。

优先保留原始要求、同轮补充和最终答复。对超限内容按优先级选择工具操作及结果，给长内容保留首尾并标注省略。必要要求无法完整保留时记为证据不足。单次读取 4 MB、整轮 8192 个 Span 和最终证据 512000 字节是独立的资源限制。读查询超限归入技术错误。

## 交付与验证

AgentOps 提交 `64d866e3` 已推送至 `feat/agent-ops-sr-otlp`。以旧评判服务目录为基础，只叠加本次变更并与提交逐文件比对。切换前保留 SQLite 快照和配置。只更新线上评判服务，评判版本为 `deepseek-turn-v5`。首轮完整扫描、后续心跳和健康检查正常。

本机与线上独立候选环境分别通过 91 项测试。对 111 个此前受阻的 Turn 和 16 个已有模型结论的 Turn 做只读回放。102 个成功组装，含 29 个超过 200 个 Span 的样本，最大输入估计 65488。22 个缺少父节点，3 个无法确认最终回答来源。回放没有出现 ClickHouse 内存或返回结果超限。没有调用真实模型验证判定一致性。

需求方明确暂不补评历史任务。对比切换前后相同修订的 3807 个终态记录，状态、评判时间及快照均未改变。未上调 ClickHouse 全局限制。
