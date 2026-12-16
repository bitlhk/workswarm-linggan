---
id: S_02_plugin-optimization
title: RSI 单插件优化与 MCP 依赖
type: S
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/agents/harness/common/rsi
  - jiuwenswarm/server/rsi
  - jiuwenswarm/channels/web/frontend/src/features/rsi
files:
  - jiuwenswarm/server/agent_ws_server.py
  - jiuwenswarm/agents/harness/common/rsi/services.py
  - jiuwenswarm/agents/harness/common/rsi/materializer.py
  - jiuwenswarm/agents/harness/common/rsi/plugin_mcp.py
  - jiuwenswarm/agents/harness/common/rsi/host_tools.py
  - jiuwenswarm/agents/harness/common/rsi/harness_provider.py
  - jiuwenswarm/agents/harness/common/rsi/harness_activation.py
  - jiuwenswarm/channels/web/frontend/src/features/rsi/components/PluginTarget.tsx
---

# RSI 单插件优化与 MCP 依赖

## 创建与查询

- Web 在 Harness 优化中可选一个已安装插件。目录详情用市场 ID，`rsi.task.create.package_id` 用运行时包名。选择后须等详情返回且连接器就绪。页面对列出的 MCP 要求用户确认重复调用，直接 API 调用由调用方控制授权。
- 未指定时沿用活动 Harness 及原有回退顺序。指定包必须通过安装检查，不能同时提供路径、传列表或用于产物优化。无法解析或没有生产物化能力时失败。受限根目录内的既有受控路径调用保持兼容。
- 任务使用私有副本。显式选择时 `rsi.task.get.config` 包含 `package_id`、`package_name`、`package_version` 和 `mcp_names`，不公开宿主服务配置。名称或版本可能为空。

## 运行与安装

- 现代插件的 `manifest.json` 可声明包内 MCP 或宿主 `connector`。记录声明和展开后的服务配置摘要，工作目录按包相对路径比较。旧 YAML Harness 仍遵循原有安全检查。
- 宿主连接器需要处于 connected 且评测时可解析为 MCP 服务。评测智能体按用例注册独立服务，结束时释放。宿主连接器凭据在运行时解析，包内原文件随插件复制。外部写操作无法自动撤销。
- 创建评测连接前调用宿主 apply_uag_mcp_patch。包内服务与宿主连接器共用桌面 SSO 的 HTTPS 许可名单，逐请求校验目标并取当前用户身份，按配置注入租户和智能体标识。运行时身份不写入插件、模型输入或依赖摘要。非许可目标及跨域跳转沿用宿主清除保留头的策略。
- 用例同步构造 Python 工具或 Rail 时暂停写入字节码缓存，成功或异常均恢复解释器原设置。任务副本的文件哈希仍覆盖所有文件。插件运行时生成的业务数据须存到包外。修改工具导入流程时需验证实际调用后基线哈希稳定、修改源文件仍能检出。
- 开始和恢复时验证任务材料。有 MCP 的基线与候选使用相同依赖，禁止更换声明。安装前再次检查摘要与就绪状态，通过后沿用既有 RSI 版本安装、激活及回滚逻辑。
- 验证入口见 `tests/unit_tests/rsi/test_plugin_mcp.py`、`test_rsi_regressions.py` 和前端 `tests/rsiJudgeSelection.test.mjs`。

## 评测时的宿主能力

- 每次开始或恢复单 Harness 评测时读取免费搜索启用状态和付费服务名称。基线和候选使用同一组开关。普通用例在加载插件后追加 fetch_webpage、已启用的 free_search 和已配置的 paid_search，插件同名能力优先。旧 YAML 同样适用。容器专用用例不追加。网页内容和搜索结果可能随时间变化。
- 灵感桌面版博查沿用 apply_uag_bocha_patch，校验可信网关和租户，按请求获取桌面身份和服务密钥。指定未配置的服务或运行中付费服务集合发生变化时拒绝该调用。搜索可能多次计费，创建页明确提示。宿主工具代码和搜索凭据不作为候选材料。
- read_pdf、read_docx、read_spreadsheet、read_pptx、inspect_archive、diff_files 使用用例独立的工具卡片，文件参数解析到当前用例工作区内的已有文件。此范围仅约束新增文件工具。用例结束由后端清理独立注册。未新增解压、消息发送或定时任务能力。
- 回归入口包括 tests/unit_tests/rsi/test_host_tools.py、test_harness_provider.py、test_plugin_mcp.py 和前端 tests/rsiJudgeSelection.test.mjs。
