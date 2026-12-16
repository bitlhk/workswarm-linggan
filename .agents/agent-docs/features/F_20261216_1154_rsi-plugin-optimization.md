---
id: F_20261216_1154_rsi-plugin-optimization
title: RSI 已安装插件单选与 MCP 评测
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/agents/harness/common/rsi
  - jiuwenswarm/server
  - jiuwenswarm/channels/web/frontend/src/features/rsi
files:
  - jiuwenswarm/agents/harness/common/rsi/plugin_mcp.py
  - jiuwenswarm/agents/harness/common/rsi/host_tools.py
  - tests/unit_tests/rsi/test_host_tools.py
  - tests/unit_tests/rsi/test_harness_provider.py
  - jiuwenswarm/channels/web/frontend/src/features/rsi/components/PluginTarget.tsx
  - tests/unit_tests/rsi/test_plugin_mcp.py
  - docs/en/RSI.md
  - docs/zh/RSI.md
  - jiuwenswarm/agents/harness/common/rsi/harness_activation.py
  - jiuwenswarm/agents/harness/common/rsi/harness_provider.py
  - jiuwenswarm/agents/harness/common/rsi/materializer.py
  - jiuwenswarm/agents/harness/common/rsi/models.py
  - jiuwenswarm/agents/harness/common/rsi/services.py
  - jiuwenswarm/channels/web/frontend/src/features/rsi/components/ConfigInfoDialog.tsx
  - jiuwenswarm/channels/web/frontend/src/features/rsi/components/CreateExperimentDialog.tsx
  - jiuwenswarm/channels/web/frontend/src/features/rsi/rsiApi.ts
  - jiuwenswarm/channels/web/frontend/src/features/rsi/styles/rsi.css
  - jiuwenswarm/channels/web/frontend/src/features/rsi/types.ts
  - jiuwenswarm/channels/web/frontend/src/i18n/locales/en.json
  - jiuwenswarm/channels/web/frontend/src/i18n/locales/zh.json
  - jiuwenswarm/channels/web/frontend/src/types/pluginPackage.ts
  - jiuwenswarm/channels/web/frontend/tests/rsiJudgeSelection.test.mjs
  - jiuwenswarm/server/agent_ws_server.py
  - jiuwenswarm/server/rsi/rsi_handlers.py
  - jiuwenswarm/server/runtime/extension_package_manager.py
  - tests/unit_tests/rsi/test_artifact_files_service.py
  - tests/unit_tests/rsi/test_rsi_regressions.py
designs: []
design_note: 用户在会话中确认单插件优化和真实 MCP 评测方案，沿用既有 Harness 优化入口，无独立设计文档。
---

# RSI 已安装插件单选与 MCP 评测

## 依据与决策

当前契约见 [S_02_plugin-optimization](../specs/jiuwenswarm/agents/harness/common/rsi/S_02_plugin-optimization.md)。补齐既有 `package_id` 的创建页入口，替代服务端对所有带 MCP 插件的拒绝。保留无选择时的基线规则和原有独立安装机制。市场标识用于查插件详情，运行时包名用于创建。未连接时复用连接器授权流程，调用前提示外部副作用。

## 实施与限制

- 从任务副本生成 MCP 摘要，比较内联配置、文件和目录解析结果以及宿主引用。任务配置回显名称、版本、依赖。安装校验继续沿用发布包根目录和哈希检查。
- 锁定的 agent-core 405f42082 未提供单 Harness 评测智能体工厂注入参数。应用在运行期间临时包装 case_backend 引入的工厂，使用 ContextVar 隔离并发任务，最后一个任务退出时复原。升级 core 需复验工厂、插件加载和清理契约。未修改依赖源码。
- 用例级 MCP 注册采用独立标识，连接器凭据只在运行时解析。包自带配置随副本保留。未实现工具级写操作过滤，须使用测试账号。未增加独立的 MCP 打分、录制或回放。

## 验证

2026-12-16，Windows、Python 3.13、Node 26。后端通过 pytest 覆盖 RSI、AgentServer 的 RSI 安装与运行、扩展包管理及 UAG 身份、审计绑定和会话恢复，578 项通过，1 项因 Windows 符号链接条件跳过。命令使用 `-o addopts= --asyncio-mode=auto -o log_cli=false -q --tb=short -rs`。前端先运行 `npm run test:rsi-presentation`、`npm run test:rsi-stage-tree`，再运行 `node --test tests/rsi*.test.mjs`，50 项通过。Chrome 使用模拟目录数据检查创建抽屉。

单 Harness 执行器使用离线模型配置，在模型决策处注入固定工具调用。验证包内和宿主管理的本地 stdio MCP 都能向智能体提供工具、执行计算并释放服务。覆盖未就绪、依赖篡改、并发隔离、目录安装保留声明及原插件副本。修正 Windows 预览路径测试的分隔符假设。

## 桌面网关实测

插件包内的服务不经过宿主连接器构建器。已在绑定前调用同一套 apply_uag_mcp_patch，保证独立启动评测时也启用桌面身份传输策略。新增无聊天前置初始化的 Streamable HTTP 回归，覆盖初始化、列工具、更新身份后调用及凭据不落入 MCP 配置或插件清单。

使用项目 Electron 登录组件和本机灵感版的财富助理 0.1.1，通过 AgentServer 创建入口取已安装插件副本，以 HarnessProvider 和 deepseek-v4.1-flash 实测。4 个服务初始化、列工具均成功，工具数依次为 3、1、4、5。观测到用户、租户、智能体请求头均存在。部分可选 GET 与会话关闭 DELETE 返回 404 或 405，未阻断协议的 POST 请求。仅在临时实测脚本中限制业务调用为金融产品搜索，不曾查询客户或账户。

两页产品查询各返回一条，关键词检索成功但为空。初测空结果用例的评分条件同时要求列出一款产品，原版得 0.75，人工调整检索提示词的独立副本得 0.5。将命中、未命中分别规定后以相同标准重测，两者都得 1.0。分页用例两者均为 1.0。不同用例和评分条件的分数不用于推断优化幅度。每次任务上限一轮，未产生引擎发布版本。未安装或激活副本，原包清单哈希不变，实测临时任务随测试清理。

## 金融报告实测

2026-12-16，灵感版已安装两款同名插件，本次使用 frc-report 1.0.2。测试通过 AgentServer 的插件选择入口创建任务副本，使用 deepseek-v4.1-flash 与 Node 26 报告引擎。用虚构主体检验财务开题预审、缺主体澄清、两份不同口径模拟数据的交卷。首次评分未识别受限条件下的年报查询尝试，工具未返回有效证据。给用例增加独立的外部检索禁止行为后，在测试进程阻断年报外查，并逐项检查实际调用。

同一道离线素材交卷题，原版 0.50。RSI 诊断出技能的检索要求缺少来源条件，生成了根据任务要求选择取材方式的技能正文。候选验证还检测到原包内置的网络与进程依赖，自动修复改写工具后报告引擎不再可用，候选得分 0.29。保持安全检查与采纳门槛不变。另取独立临时副本，仅应用候选技能正文并保留原技能元数据、原工具与引擎，三题各 1.0，交卷后收到 derive，未触发年报查询。该对照是单次实测，不是自动发布结果。未安装任何候选。导入缓存及恢复校验修复见 B_20261216_1342_rsi-plugin-bytecode。

## 评测智能体使用宿主工具

2026-12-16，单 Harness 后端自行创建智能体，未走聊天适配器的注册入口。复用现有用例工厂包装，在插件加载后通过 load_plugin_ability 绑定网页读取、已配置搜索和六个只读文件工具。普通评测与 MCP 声明解耦。文件工具使用独立卡片和当前工作区路径检查，避免用例之间共享注册或改写宿主工具。创建页提示可能多次计费。优化目标仍为插件副本，不给优化器、裁判和容器专用用例额外挂载这组工具。

后端 pytest 沿用上述参数，增加灵感版博查回归，607 项通过，1 项因 Windows 符号链接权限跳过。前端 node --test tests/rsi*.test.mjs 共 50 项通过。使用真实用例后端、固定工具调用和模拟 HTTP 验证基线与候选的 CSV 读取、差异比较、越界拒绝、用例清理、博查网关请求头、凭据轮换、服务变更和非信任域拒绝。stdio MCP 与宿主工具可同时使用。独立加载本机配置确认可选择博查且免费搜索关闭。真实 frc-report 1.0.2 临时副本保留 19 个工具，调用 fetch_webpage 读取微软 2024 年报返回 HTTP 200。未在本次回归重复发起实际付费请求，未替换运行中任务或安装新插件。
