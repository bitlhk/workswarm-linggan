---
id: F_20261209_1510_equipment-observer-isolation
title: 装备版本观测的运行时隔离与快照复用
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
designs: []
design_note: 用户在当前会话确认保留 Trace 与本地 history 的版本能力，并按独立运行时模块、必要生命周期接入、共享快照的方案优化；不合并旧 PR。
modules:
  - jiuwenswarm/extensions/linggan
  - jiuwenswarm/observability
  - jiuwenswarm/server/runtime/agent_adapter
  - jiuwenswarm/agents/swarm
  - jiuwenswarm/agents/harness
files:
  - jiuwenswarm/observability/equipment.py
  - jiuwenswarm/extensions/linggan/equipment.py
  - jiuwenswarm/extensions/linggan/equipment_history.py
  - jiuwenswarm/server/runtime/agent_adapter/interface_deep.py
  - jiuwenswarm/server/runtime/agent_adapter/plugin_runtime.py
  - jiuwenswarm/agents/swarm/assembly.py
  - jiuwenswarm/agents/swarm/providers/member_rails.py
  - jiuwenswarm/agents/harness/agent_observability.py
  - tests/unit_tests/agentserver/test_equipment_trace.py
---

# 范围与采用方案

当前 HEAD 569466d60 已通过迁移提交 fd91c2801 包含 PR #12 的装备观测实现；本轮不合并、不重复添加。保留既有 Trace 属性、history 的 runtime.equipment 事件、session_equipment 组件字段和旧记录兼容。

把具体运行时采集与 Rail 移到灵感模块，本地持久化另设适配；原 observability/equipment.py 收敛为生命周期门面与旧 API 兼容出口。主线执行代码调用加载、绑定、创建观察器及实例装配入口，不直接判断具体 Rail 类型、优先级或存储字段。运行时按实际进程执行这些入口，不通过只在 Gateway 运行的界面插件初始化，也不新增全局 monkey patch 或另一套事件总线。保持当前能力的启用范围，不顺带增加 edition 门控。

成功加载绑定与 Core 卸载账本仍是事实源。固定版本不能改成上报时读取最新磁盘；现有必要接入保留。Core 私有账本与 scope 的兼容读取集中在独立实现中，不声称已经获得上游不存在的公共版本事件。

缓存以实际 Agent 为单位；命中条件覆盖加载记录、能力实例、实际传输配置及已挂载 Skill 根。保持原生卸载和旧连接复用可被识别。快照 ID/组件 JSON 在不可变组件快照上复用；一次回调的 Trace 与 history 使用同一快照，不重复构造。网络和文件摘要仍仅在原有加载/绑定边界处理；未变化的工具调用不重读包文件。

# 验证与进展

改动前原有装备回归 15 项通过，包含真实 DeepAgent、stdio MCP 与 HTTP OTLP 接收器。改造后装备/原生运行时插件/会话分叉 57 项、团队 Rail/外部 Harness 51 项、metadata 装备相关 4 项，共 112 项通过。装备组增加 4 项：宿主入口和重复装配、能力不变但实际传输替换、Skill 快照热路径禁止文件读取/Path.resolve/重复 JSON 编码、一次回调共享同一快照。

原始装备及完整 metadata/分叉组曾跑出 198 passed、1 failed；失败为 `TestIdentityPreservation.test_write_is_atomic_no_empty_window` 的 Windows `os.replace` 访问拒绝。单独复核同样失败。该用例直接调用本次未修改的 metadata 存储函数，没有执行装备观察器。保留此验证限制，不因它修改存储层或降低并发用例要求，也不把整组结果记成全绿。

局部性能比较使用 HEAD 的原始模块与当前实现，输入为 20 个成功加载插件、20 个已绑定连接器，断言两份组件结果一致后，执行 5 轮各 2000 次 collect + snapshot ID，取单次中位耗时：原始 248.43 μs，候选 190.64 μs（0.767 倍）。这是合成装备状态下的热路径基准，不代表模型请求或桌面端到端时延。临时脚本与结果留在系统 Temp，不进入代码仓。

# 实际落地与遗留

主线仅调用统一门面，没有把上游并不存在的加载版本事件伪装成现成能力。原有 SDK 私有账本与 scope 读取仍在独立实现中，后续 Core 升级要重跑真实回调和 OTLP 回归；本轮不是完全零侵入的插件化。Gateway UI 的启停与这项内部运行时能力分离。历史字段、工具归属优先级、未知版本及失败降级行为保持兼容。

没有新增依赖、网络请求、前端构建、文件格式迁移或运行数据变更；没有重启当前桌面。未执行格式化或静态检查。源码未提交或推送。

本轮不增加 UI，不更改历史数据，不实现集中式 RSI，不自动提交、推送或重启用户桌面。
