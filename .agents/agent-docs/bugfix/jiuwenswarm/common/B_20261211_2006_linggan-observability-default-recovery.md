---
id: B_20261211_2006_linggan-observability-default-recovery
title: 灵感升级保留旧观测上报配置并恢复丢失的默认值
type: B
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/common
  - jiuwenswarm/observability
files:
  - jiuwenswarm/common/config.py
  - jiuwenswarm/common/observability_config.py
  - jiuwenswarm/common/linggan_config.py
  - tests/unit_tests/common/test_observability_config.py
  - tests/unit_tests/common/test_linggan_config.py
designs: []
design_note: 用户明确要求默认开启并推送，沿用现有灵感配置覆盖层，修复兼容迁移，无独立设计。
---

# 现象与根因

桌面单 Agent 测试能够收到并复制回复，但历史 chat.final 没有 source_trace_id，AgentOps 未收到对应 Span，采纳数未增加。旧备份同时含有已开启的旧分段 OTLP 公网配置和一份未配置的新版通用模板段。迁移无条件优先新段，再删除旧段；随后灵感覆盖层仅补缺失字段，使关闭 Agent、file 导出和 localhost 端点持续保留。

# 修复决策

识别旧通用模板的完整观测组合；新旧配置并存时恢复旧分段的值，避免模板默认值覆盖真实配置。对旧分段已删除的灵感原生配置，仅在完整组合仍匹配时恢复灵感默认值。自定义 Collector、采样率、目录和显式开关继续优先；复制反馈的独立关闭保留。通用模板、其他产品形态与 AgentOS 不改变。当前契约见 [Trace 默认配置](../../../specs/jiuwenswarm/observability/S_01_trace-source-identity.md)。

拒绝无条件强制所有配置开启：会覆盖用户自定义 Collector 和明确关闭。拒绝只修改新装模板：不能修复已经迁移过的配置。拒绝恢复整个真实配置备份：会回退模型、MCP 和其他无关设置。

# 回归证据

候选为 feat/linggan-0.2.10 本次工作区差异，在当前 .venv 下设置 PYTHONPATH 为仓库根执行。修复前 3 个新回归均失败，修复后配置迁移、灵感初始化、AgentOS 隔离及 Agent/Team exporter 映射共 45 项通过。命令：

```text
python -m pytest tests/unit_tests/common/test_observability_config.py tests/unit_tests/common/test_linggan_config.py tests/unit_tests/common/test_agentos_config_migration.py tests/unit_tests/agentserver/test_observability_config_mapping.py --no-cov -q -o addopts='--asyncio-mode=auto'
```

覆盖旧/新配置并存、旧段已删、重复迁移、非灵感与 AgentOS、自定义 Collector、Agent 关闭和复制反馈关闭。真实本机配置已先备份，再经相同修复函数和配置写锁恢复；仅 observability 段变化。服务器 WorkSwarm 未操作。运行中的桌面 exporter 和 Gateway 插件尚未重启，因此不把此前失败的提问/复制实测记为修复后的端到端通过。

# 适用边界

没有配置来源标记，无法区分完整模板组合与用户特意选回全部模板默认值；本次按用户要求对灵感版恢复默认上报，其余自定义配置保留。初始化/迁移入口或指纹识别规则改变时需重验本记录的兼容与幂等测试。真实 Trace、账号根 Span 和复制采纳须在本机进程重新加载配置后再复测。


# 后续复查

本记录的初始修复后来发现产品边界遗漏；通用观测规则已恢复上游，灵感识别与恢复收回独立适配。旧字段持久化、宿主边界及真实桌面/AgentOps 复测见 [B_20261211_2307_linggan-migration-host-boundaries](B_20261211_2307_linggan-migration-host-boundaries.md)。首次混合写入的操作者与具体步骤尚不能从现有证据确定。

PR #18 后续决定：开发工作区的历史模板组合没有随安装包发布。本文记录的专项恢复与相应用例已删除；现行行为见观测规约 S_01_trace-source-identity。
