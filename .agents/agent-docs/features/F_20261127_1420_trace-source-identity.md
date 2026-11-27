---
id: F_20261127_1420_trace-source-identity
title: Swarm 上报来源和版本并固定请求根名称
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/observability
files:
  - jiuwenswarm/observability/linggan_trace.py
  - tests/unit_tests/observability/test_trace_source_identity.py
  - tests/unit_tests/agentserver/test_interface_stream_memory.py
  - docs/zh/调试追踪.md
  - docs/en/DebugTrace.md
designs: []
design_note: 用户已确认仅在 Swarm 本地补充来源、版本，并将请求根名称固定为 WorkSwarm-Finance；不修改 agent-core 或服务器 WorkSwarm。
---

# 实施与决策

2026-11-27 在 Swarm 现有 SpanProcessor 增加应用来源、运行包版本和应用来源协议版本。
两个观测初始化入口继续使用同一个处理器，软件版本在处理器创建时读取一次，避免逐 Span
查询安装元数据。有效契约见 [S_01](../specs/jiuwenswarm/observability/S_01_trace-source-identity.md)。

请求根单独写入 `gen_ai.agent.name=WorkSwarm-Finance`，与登录工号绑定解耦；非根
节点继续保留实际 Agent 名称。显式请求根允许存在上游父节点，普通嵌套 SERVER
节点及其他 scope 的根不会被改名。

当前 SDK 的 ObservabilityConfig 只公开 service_name，没有自定义 Resource 属性入口。
选择通过已有 SpanProcessor 输出标量属性，沿当前 Collector 的 Resource/Span 合并映射
入库；未改 SDK、私有 Resource 字段或进程环境变量。没有将所有子节点改成应用名，
也没有硬编码软件版本或修改团队根生命周期。

# 验证

使用隔离测试环境 `.git/swarm-trace-test-venv`，Python 3.11.16，复用本机已安装的
openjiuwen 0.1.20 依赖；测试从当前 Swarm 工作区加载代码，没有修改运行环境。

新增测试使用实际 TracerProvider、内存导出器及 OTLP protobuf 编码，检查两个请求
scope、无登录账号、原名称覆盖、领导/专家名称保留、嵌套 SERVER、外来 scope 和带上游
父节点的显式请求根。已有 Swarm 流式入口覆盖实际 Core 单 Agent/Team 根、定时任务、
工号透传和处理器重复安装，并检查导出的来源、版本及固定根名称。

执行以下定向回归：本机 SDK 0.1.20 下 34 passed，21.01 秒；再将项目锁定的
SDK 0.1.21 安装到 `.git/swarm-trace-test-sdk` 隔离目录、通过 PYTHONPATH 优先加载，
同组测试 34 passed，28.65 秒。均未替换运行环境中的 SDK：

```text
python -m pytest -o addopts='' -o log_cli=false tests/unit_tests/observability/test_trace_source_identity.py tests/unit_tests/agentserver/test_observability_config_mapping.py tests/unit_tests/agentserver/test_interface_stream_memory.py tests/unit_tests/common/test_version.py -q --tb=short
```

验证覆盖实际 Swarm 流式入口和本地 OTLP 内存导出，不等同于公网入库验证。

# 遗留与范围

不修改 agent-core、依赖锁、运行环境中的已安装包和服务器部署。已验证现有 SDK
0.1.20 和锁定 SDK 0.1.21；未执行打包后端到端验证。
新属性在采用本次源码的进程中生效，已有进程与历史 Trace 保持原状。

# 本地任务到公网入库复核

2026-11-27 14:37（Asia/Singapore），使用当前 Swarm 源码通过
`jiuwenswarm.channels.process_cli.main` 执行 `agent.work.normal` 单次真实任务：
用 `read_file` 读取独立测试目录中的 `sample.txt`，仅回复首行标记。
CLI 退出码为 0，回复 `SWARM_SOURCE_E2E_20261127_143555`。
非交互式 CLI 不接受 `--output`，首次参数校验在任务运行前拒绝；移除该参数后完成任务。

- Session：`process_cli_1a21bb8aaeb_baefb5f4a626`。
- Trace：`6cfdfb628cd0adff03d729cca01b86f8`。
- 根 Span：`014f68e33ed6ae71`。
- 入库 11 个 Span、1 次工具调用，根 `complete=true`，请求状态 `finish`。
- Collector 原始表及 DWD 明细中，全部 Span 的来源为 `workswarm`、协议版本为 `1`、
  软件版本为 `0.2.8`；该软件版本与本机已安装 WorkSwarm 发行元数据一致，未取源码
  pyproject 中的版本代替运行包版本。
- 原始根属性、DWD 根及请求聚合的 Agent 名称均为 `WorkSwarm-Finance`；执行子节点
  继续为 `main_agent`。
- AgentOps 规范化读取返回 `source=workswarm`、`source_basis=agentops.source.name`、
  `schema_version=1`，正文接口对应读取函数返回相同的任务输出标记。

远程仅执行 SELECT 和服务状态查询，未修改 Collector、AgentOps 或服务器 WorkSwarm。
服务器 WorkSwarm 检查时为 PID 1337、NRestarts=0，启动时间保持 2026-11-20 09:54:05。
本次验证公网实际入库和部署语义层读取，没有额外进行网页截图验收。
