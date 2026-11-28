---
title: 实施与决策 F索引
author: sync_documents.py
generated: true
---

# 实施与决策 F索引

由 sync_documents.py 从文档 frontmatter 自动生成；请修改源文档后重新生成，不手工维护。

按模块分组；跨模块文档在各相关分组展示。

## 模块导航

| 模块 |
|---|
| [gateway/channel_manager/web](#module-1) |
| [jiuwenswarm](#module-2) |
| [jiuwenswarm/agents/harness](#module-3) |
| [jiuwenswarm/agents/harness/common/rails](#module-4) |
| [jiuwenswarm/agents/harness/common/recommendation](#module-5) |
| [jiuwenswarm/agents/harness/common/tools](#module-6) |
| [jiuwenswarm/channels/desktop](#module-7) |
| [jiuwenswarm/channels/web/frontend](#module-8) |
| [jiuwenswarm/common](#module-9) |
| [jiuwenswarm/common/config_panel](#module-10) |
| [jiuwenswarm/extensions/sdk](#module-11) |
| [jiuwenswarm/extensions/trace_rsi](#module-12) |
| [jiuwenswarm/observability](#module-13) |
| [jiuwenswarm/resources](#module-14) |
| [jiuwenswarm/resources/plugins/ttse](#module-15) |
| [jiuwenswarm/server/control](#module-16) |
| [jiuwenswarm/server/runtime](#module-17) |
| [jiuwenswarm/server/runtime/agent_adapter](#module-18) |
| [jiuwenswarm/server/runtime/attachments](#module-19) |
| [jiuwenswarm/server/runtime/mcp](#module-20) |
| [scripts](#module-21) |
| [scripts/experiments/attachment_bridge](#module-22) |
| [tests/unit_tests/agentserver](#module-23) |

<a id="module-1"></a>

## gateway/channel_manager/web

| ID / 文档 | 类型 | 标题 | 作者 | 模块 | 代码文件 | 关联 D |
|---|---|---|---|---|---|---|
| [F_20261031_1139_gateway-session-e2a](F_20261031_1139_gateway-session-e2a.md) | F | Web 会话管理统一经 E2A 交由 Server 执行 | ruiqiang2 | gateway/channel_manager/web | gateway/channel_manager/web/app_web_handlers.py, tests/unit_tests/gateway/test_app_web_handlers.py | 无独立 D：用户确认的 Gateway 解耦任务 4.1，沿用 develop 个人版现有链路，无独立设计编号。 |

<a id="module-2"></a>

## jiuwenswarm

| ID / 文档 | 类型 | 标题 | 作者 | 模块 | 代码文件 | 关联 D |
|---|---|---|---|---|---|---|
| [F_20261030_2018_teammate-swarmflow-adaptation](F_20261030_2018_teammate-swarmflow-adaptation.md) | F | 集群模式teammate支持swarmflow工具（jiuwenswarm 侧适配） | @xiajing | jiuwenswarm | jiuwenswarm/agents/harness/team/handlers/workflow_state.py, jiuwenswarm/server/runtime/agent_adapter/team_helpers.py | 无独立 D：本仓侧为 teammate 接入 swarmflow 的适配与硬化，无独立设计文档。 |

<a id="module-3"></a>

## jiuwenswarm/agents/harness

| ID / 文档 | 类型 | 标题 | 作者 | 模块 | 代码文件 | 关联 D |
|---|---|---|---|---|---|---|
| [F_20261027_1843_ttse-plugin-rail](F_20261027_1843_ttse-plugin-rail.md) | F | TTSE 以插件 Rail 接入主 Coding Agent | xinyang_bali | jiuwenswarm/server/runtime/agent_adapter, jiuwenswarm/agents/harness, jiuwenswarm/extensions/sdk, jiuwenswarm/resources/plugins/ttse | jiuwenswarm/server/runtime/agent_adapter/plugin_runtime.py, jiuwenswarm/server/runtime/agent_adapter/interface_deep.py, jiuwenswarm/server/runtime/agent_adapter/interface_code.py, jiuwenswarm/extensions/sdk/plugin_runtime.py, jiuwenswarm/agents/harness/agent_observability.py, jiuwenswarm/resources/plugins/ttse/manifest.json, scripts/package_ttse_plugin.py | 无独立 D：用户确认执行 D:/files/自演进/方案/ttse适配code agent 中的外部适配方案，该资料没有仓内 D 标识。 |

<a id="module-4"></a>

## jiuwenswarm/agents/harness/common/rails

| ID / 文档 | 类型 | 标题 | 作者 | 模块 | 代码文件 | 关联 D |
|---|---|---|---|---|---|---|
| [F_20261027_2015_bilingual-progressive-tool-discovery](jiuwenswarm/agents/harness/common/tools/F_20261027_2015_bilingual-progressive-tool-discovery.md) | F | 中英文渐进式工具发现 | MengHan18 | jiuwenswarm/agents/harness/common/tools, jiuwenswarm/agents/harness/common/rails, jiuwenswarm/server/runtime/agent_adapter | jiuwenswarm/agents/harness/common/tools/tool_discovery_catalog.py, jiuwenswarm/agents/harness/common/tools/tool_retrieval_toolkits.py, jiuwenswarm/agents/harness/common/rails/tool_retrieval_prompt_rail.py, jiuwenswarm/agents/harness/code/rails/heartbeat_rail.py, jiuwenswarm/agents/harness/team/rails/team_member_skill_toolkit_rail.py, jiuwenswarm/server/runtime/agent_adapter/interface_deep.py, jiuwenswarm/server/runtime/agent_adapter/interface_code.py, tests/unit_tests/agentserver/test_tool_discovery_language.py | 无独立 D：针对 Issue 5615 后续扩展的已确认实现，未建立独立仓内设计编号 |
| [F_20261103_1124_sdk-web-retrieval](F_20261103_1124_sdk-web-retrieval.md) | F | 接入 SDK Web 质量控制与检索预算 | ShowHsiang | jiuwenswarm/server/runtime/agent_adapter, jiuwenswarm/resources, jiuwenswarm/common/config_panel, jiuwenswarm/server/control, jiuwenswarm/agents/harness/common/tools, jiuwenswarm/agents/harness/common/recommendation, jiuwenswarm/channels/web/frontend, jiuwenswarm/agents/harness/common/rails, scripts | jiuwenswarm/server/runtime/agent_adapter/trusted_web_search.py, jiuwenswarm/server/runtime/agent_adapter/interface_deep.py, jiuwenswarm/server/runtime/agent_adapter/interface_code.py, jiuwenswarm/resources/.env.template, tests/unit_tests/agentserver/permissions/test_trusted_web_search.py, tests/unit_tests/agentserver/permissions/test_deep_required_composition.py, tests/unit_tests/agentserver/permissions/test_permission_cold_build.py, jiuwenswarm/common/utils.py, jiuwenswarm/common/config_panel/config_set_handlers.py, jiuwenswarm/server/control/config_service.py, jiuwenswarm/agents/harness/common/tools/search_tools.py, jiuwenswarm/agents/harness/common/tools/mcp_toolkits.py, jiuwenswarm/agents/harness/common/recommendation/topic_search.py, jiuwenswarm/agents/harness/common/recommendation/topic_model.py, jiuwenswarm/agents/harness/common/recommendation/topic_starter.py, jiuwenswarm/channels/web/frontend/src/features/settings/services/settingsContract.ts, jiuwenswarm/channels/web/frontend/src/features/settings/modules/agent/definition.ts, jiuwenswarm/channels/web/frontend/src/i18n/locales/zh.json, jiuwenswarm/channels/web/frontend/src/i18n/locales/en.json, jiuwenswarm/channels/web/frontend/tests/settingsRefactor.test.mjs, jiuwenswarm/channels/web/frontend/tests/fixtures/free-search-settings/index.html, jiuwenswarm/channels/web/frontend/tests/fixtures/free-search-settings/main.tsx, jiuwenswarm/channels/web/frontend/tests/fixtures/free-search-settings/vite.config.ts, tests/unit_tests/common/test_free_search_settings.py, tests/unit_tests/gateway/test_app_web_handlers.py, docs/en/Configuration.md, docs/zh/配置信息.md, jiuwenswarm/agents/harness/common/rails/browser_task_prompt_rail.py, scripts/release_dependencies.py, scripts/build.sh, scripts/build.ps1, tests/unit_tests/agentserver/test_browser_search_fallback_prompt.py, tests/unit_tests/test_release_dependencies.py, pyproject.toml, uv.lock | 无独立 D：用户在对话中确认实际搜索案例分析后的调整策略，无独立设计文档。 |
| [F_20261128_2300_mcp_attachment_host](F_20261128_2300_mcp_attachment_host.md) | feature | Opt-in host authorization for external MCP attachments | Employee Agent Bot | jiuwenswarm/server/runtime/attachments, jiuwenswarm/server/runtime/mcp, jiuwenswarm/agents/harness/common/rails | jiuwenswarm/server/runtime/attachments/mcp_attachment_controller.py, jiuwenswarm/server/runtime/attachments/mcp_attachment_store.py, jiuwenswarm/server/runtime/mcp/attachment_context.py, jiuwenswarm/agents/harness/common/rails/mcp_attachment_approval_rail.py, jiuwenswarm/common/mcp_attachment_contract.py, scripts/experiments/attachment_bridge/host_reader_mcp.py | 无独立 D：User approved generic first-read file consent and code submission; Mac build is paused pending colleague build fixes. |

<a id="module-5"></a>

## jiuwenswarm/agents/harness/common/recommendation

| ID / 文档 | 类型 | 标题 | 作者 | 模块 | 代码文件 | 关联 D |
|---|---|---|---|---|---|---|
| [F_20261103_1124_sdk-web-retrieval](F_20261103_1124_sdk-web-retrieval.md) | F | 接入 SDK Web 质量控制与检索预算 | ShowHsiang | jiuwenswarm/server/runtime/agent_adapter, jiuwenswarm/resources, jiuwenswarm/common/config_panel, jiuwenswarm/server/control, jiuwenswarm/agents/harness/common/tools, jiuwenswarm/agents/harness/common/recommendation, jiuwenswarm/channels/web/frontend, jiuwenswarm/agents/harness/common/rails, scripts | jiuwenswarm/server/runtime/agent_adapter/trusted_web_search.py, jiuwenswarm/server/runtime/agent_adapter/interface_deep.py, jiuwenswarm/server/runtime/agent_adapter/interface_code.py, jiuwenswarm/resources/.env.template, tests/unit_tests/agentserver/permissions/test_trusted_web_search.py, tests/unit_tests/agentserver/permissions/test_deep_required_composition.py, tests/unit_tests/agentserver/permissions/test_permission_cold_build.py, jiuwenswarm/common/utils.py, jiuwenswarm/common/config_panel/config_set_handlers.py, jiuwenswarm/server/control/config_service.py, jiuwenswarm/agents/harness/common/tools/search_tools.py, jiuwenswarm/agents/harness/common/tools/mcp_toolkits.py, jiuwenswarm/agents/harness/common/recommendation/topic_search.py, jiuwenswarm/agents/harness/common/recommendation/topic_model.py, jiuwenswarm/agents/harness/common/recommendation/topic_starter.py, jiuwenswarm/channels/web/frontend/src/features/settings/services/settingsContract.ts, jiuwenswarm/channels/web/frontend/src/features/settings/modules/agent/definition.ts, jiuwenswarm/channels/web/frontend/src/i18n/locales/zh.json, jiuwenswarm/channels/web/frontend/src/i18n/locales/en.json, jiuwenswarm/channels/web/frontend/tests/settingsRefactor.test.mjs, jiuwenswarm/channels/web/frontend/tests/fixtures/free-search-settings/index.html, jiuwenswarm/channels/web/frontend/tests/fixtures/free-search-settings/main.tsx, jiuwenswarm/channels/web/frontend/tests/fixtures/free-search-settings/vite.config.ts, tests/unit_tests/common/test_free_search_settings.py, tests/unit_tests/gateway/test_app_web_handlers.py, docs/en/Configuration.md, docs/zh/配置信息.md, jiuwenswarm/agents/harness/common/rails/browser_task_prompt_rail.py, scripts/release_dependencies.py, scripts/build.sh, scripts/build.ps1, tests/unit_tests/agentserver/test_browser_search_fallback_prompt.py, tests/unit_tests/test_release_dependencies.py, pyproject.toml, uv.lock | 无独立 D：用户在对话中确认实际搜索案例分析后的调整策略，无独立设计文档。 |

<a id="module-6"></a>

## jiuwenswarm/agents/harness/common/tools

| ID / 文档 | 类型 | 标题 | 作者 | 模块 | 代码文件 | 关联 D |
|---|---|---|---|---|---|---|
| [F_20261027_2015_bilingual-progressive-tool-discovery](jiuwenswarm/agents/harness/common/tools/F_20261027_2015_bilingual-progressive-tool-discovery.md) | F | 中英文渐进式工具发现 | MengHan18 | jiuwenswarm/agents/harness/common/tools, jiuwenswarm/agents/harness/common/rails, jiuwenswarm/server/runtime/agent_adapter | jiuwenswarm/agents/harness/common/tools/tool_discovery_catalog.py, jiuwenswarm/agents/harness/common/tools/tool_retrieval_toolkits.py, jiuwenswarm/agents/harness/common/rails/tool_retrieval_prompt_rail.py, jiuwenswarm/agents/harness/code/rails/heartbeat_rail.py, jiuwenswarm/agents/harness/team/rails/team_member_skill_toolkit_rail.py, jiuwenswarm/server/runtime/agent_adapter/interface_deep.py, jiuwenswarm/server/runtime/agent_adapter/interface_code.py, tests/unit_tests/agentserver/test_tool_discovery_language.py | 无独立 D：针对 Issue 5615 后续扩展的已确认实现，未建立独立仓内设计编号 |
| [F_20261103_1124_sdk-web-retrieval](F_20261103_1124_sdk-web-retrieval.md) | F | 接入 SDK Web 质量控制与检索预算 | ShowHsiang | jiuwenswarm/server/runtime/agent_adapter, jiuwenswarm/resources, jiuwenswarm/common/config_panel, jiuwenswarm/server/control, jiuwenswarm/agents/harness/common/tools, jiuwenswarm/agents/harness/common/recommendation, jiuwenswarm/channels/web/frontend, jiuwenswarm/agents/harness/common/rails, scripts | jiuwenswarm/server/runtime/agent_adapter/trusted_web_search.py, jiuwenswarm/server/runtime/agent_adapter/interface_deep.py, jiuwenswarm/server/runtime/agent_adapter/interface_code.py, jiuwenswarm/resources/.env.template, tests/unit_tests/agentserver/permissions/test_trusted_web_search.py, tests/unit_tests/agentserver/permissions/test_deep_required_composition.py, tests/unit_tests/agentserver/permissions/test_permission_cold_build.py, jiuwenswarm/common/utils.py, jiuwenswarm/common/config_panel/config_set_handlers.py, jiuwenswarm/server/control/config_service.py, jiuwenswarm/agents/harness/common/tools/search_tools.py, jiuwenswarm/agents/harness/common/tools/mcp_toolkits.py, jiuwenswarm/agents/harness/common/recommendation/topic_search.py, jiuwenswarm/agents/harness/common/recommendation/topic_model.py, jiuwenswarm/agents/harness/common/recommendation/topic_starter.py, jiuwenswarm/channels/web/frontend/src/features/settings/services/settingsContract.ts, jiuwenswarm/channels/web/frontend/src/features/settings/modules/agent/definition.ts, jiuwenswarm/channels/web/frontend/src/i18n/locales/zh.json, jiuwenswarm/channels/web/frontend/src/i18n/locales/en.json, jiuwenswarm/channels/web/frontend/tests/settingsRefactor.test.mjs, jiuwenswarm/channels/web/frontend/tests/fixtures/free-search-settings/index.html, jiuwenswarm/channels/web/frontend/tests/fixtures/free-search-settings/main.tsx, jiuwenswarm/channels/web/frontend/tests/fixtures/free-search-settings/vite.config.ts, tests/unit_tests/common/test_free_search_settings.py, tests/unit_tests/gateway/test_app_web_handlers.py, docs/en/Configuration.md, docs/zh/配置信息.md, jiuwenswarm/agents/harness/common/rails/browser_task_prompt_rail.py, scripts/release_dependencies.py, scripts/build.sh, scripts/build.ps1, tests/unit_tests/agentserver/test_browser_search_fallback_prompt.py, tests/unit_tests/test_release_dependencies.py, pyproject.toml, uv.lock | 无独立 D：用户在对话中确认实际搜索案例分析后的调整策略，无独立设计文档。 |

<a id="module-7"></a>

## jiuwenswarm/channels/desktop

| ID / 文档 | 类型 | 标题 | 作者 | 模块 | 代码文件 | 关联 D |
|---|---|---|---|---|---|---|
| [F_20261123_2341_desktop-linggan-sso](F_20261123_2341_desktop-linggan-sso.md) | F | 桌面灵感登录及 UAG 定向身份透传第一版 | EagleZhou | jiuwenswarm/channels/desktop, jiuwenswarm/common, jiuwenswarm/observability, jiuwenswarm/server/runtime/agent_adapter | jiuwenswarm/channels/desktop/electron/linggan_sso.cjs, jiuwenswarm/channels/desktop/electron/main.cjs, jiuwenswarm/common/uag_identity.py, jiuwenswarm/common/mcp_config.py, jiuwenswarm/common/utils.py, jiuwenswarm/observability/linggan_trace.py, jiuwenswarm/server/runtime/agent_adapter/interface.py, jiuwenswarm/server/runtime/agent_adapter/interface_deep.py | 无独立 D：用户在会话中明确授权第一版直接透传登录凭据，并限定 UAG 域名，不另建独立设计。 |
| [F_20261128_2139_macos-electron-sso-entry](F_20261128_2139_macos-electron-sso-entry.md) | F | macOS 原打包入口包含灵感 SSO | EagleZhou | scripts, jiuwenswarm/channels/desktop | scripts/build-macos.sh, tests/unit_tests/scripts/test_macos_desktop_entry.py, docs/zh/desktop-sso.md, docs/en/desktop-sso.md | 无独立 D：用户要求 macOS 打包包含灵感 SSO 和当前仓库代码，并明确要求保留原命名、避免扩大修改范围。 |

<a id="module-8"></a>

## jiuwenswarm/channels/web/frontend

| ID / 文档 | 类型 | 标题 | 作者 | 模块 | 代码文件 | 关联 D |
|---|---|---|---|---|---|---|
| [F_20261029_1757_mcp-app-agent-stack-refresh](F_20261029_1757_mcp-app-agent-stack-refresh.md) | F | MCP App 到 Agent 的 stacked PR 更新 | LI Jinyang | jiuwenswarm/channels/web/frontend, jiuwenswarm/server/runtime/agent_adapter | jiuwenswarm/channels/web/frontend/src/features/mcpApps/mcpAppContext.ts, jiuwenswarm/channels/web/frontend/src/components/ChatPanel/McpAppView.tsx, jiuwenswarm/channels/web/frontend/src/App.tsx, jiuwenswarm/channels/web/frontend/src/hooks/useWebSocket.ts, jiuwenswarm/server/runtime/agent_adapter/user_turn.py | 无独立 D：本次迁移已有 follow-up 实现，不新建方案；需求依据为主仓库 issue 4944 和原 MR !1。 |
| [F_20261103_1124_sdk-web-retrieval](F_20261103_1124_sdk-web-retrieval.md) | F | 接入 SDK Web 质量控制与检索预算 | ShowHsiang | jiuwenswarm/server/runtime/agent_adapter, jiuwenswarm/resources, jiuwenswarm/common/config_panel, jiuwenswarm/server/control, jiuwenswarm/agents/harness/common/tools, jiuwenswarm/agents/harness/common/recommendation, jiuwenswarm/channels/web/frontend, jiuwenswarm/agents/harness/common/rails, scripts | jiuwenswarm/server/runtime/agent_adapter/trusted_web_search.py, jiuwenswarm/server/runtime/agent_adapter/interface_deep.py, jiuwenswarm/server/runtime/agent_adapter/interface_code.py, jiuwenswarm/resources/.env.template, tests/unit_tests/agentserver/permissions/test_trusted_web_search.py, tests/unit_tests/agentserver/permissions/test_deep_required_composition.py, tests/unit_tests/agentserver/permissions/test_permission_cold_build.py, jiuwenswarm/common/utils.py, jiuwenswarm/common/config_panel/config_set_handlers.py, jiuwenswarm/server/control/config_service.py, jiuwenswarm/agents/harness/common/tools/search_tools.py, jiuwenswarm/agents/harness/common/tools/mcp_toolkits.py, jiuwenswarm/agents/harness/common/recommendation/topic_search.py, jiuwenswarm/agents/harness/common/recommendation/topic_model.py, jiuwenswarm/agents/harness/common/recommendation/topic_starter.py, jiuwenswarm/channels/web/frontend/src/features/settings/services/settingsContract.ts, jiuwenswarm/channels/web/frontend/src/features/settings/modules/agent/definition.ts, jiuwenswarm/channels/web/frontend/src/i18n/locales/zh.json, jiuwenswarm/channels/web/frontend/src/i18n/locales/en.json, jiuwenswarm/channels/web/frontend/tests/settingsRefactor.test.mjs, jiuwenswarm/channels/web/frontend/tests/fixtures/free-search-settings/index.html, jiuwenswarm/channels/web/frontend/tests/fixtures/free-search-settings/main.tsx, jiuwenswarm/channels/web/frontend/tests/fixtures/free-search-settings/vite.config.ts, tests/unit_tests/common/test_free_search_settings.py, tests/unit_tests/gateway/test_app_web_handlers.py, docs/en/Configuration.md, docs/zh/配置信息.md, jiuwenswarm/agents/harness/common/rails/browser_task_prompt_rail.py, scripts/release_dependencies.py, scripts/build.sh, scripts/build.ps1, tests/unit_tests/agentserver/test_browser_search_fallback_prompt.py, tests/unit_tests/test_release_dependencies.py, pyproject.toml, uv.lock | 无独立 D：用户在对话中确认实际搜索案例分析后的调整策略，无独立设计文档。 |
| [F_20261116_1248_npm-plugin-import](F_20261116_1248_npm-plugin-import.md) | F | 从 npm 导入 WorkSwarm 插件 | EagleZhou | jiuwenswarm/server/runtime, jiuwenswarm/channels/web/frontend | jiuwenswarm/server/runtime/marketplace/npm_plugin_source.py, jiuwenswarm/server/runtime/extension_package_manager.py, jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/UploadFileCreateModal.tsx, jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/LingganSquare.tsx, jiuwenswarm/server/runtime/agent_adapter/interface.py | 无独立 D：按用户明确的 npm 导入及灵感广场开发需求实施，无独立 D 文档。 |
| [F_20261125_0016_linggan-plugin-updates](F_20261125_0016_linggan-plugin-updates.md) | F | 灵感广场显示本机插件版本并支持更新 | EagleZhou | jiuwenswarm/server/runtime, jiuwenswarm/channels/web/frontend | jiuwenswarm/server/runtime/extension_package_manager.py, jiuwenswarm/server/runtime/plugin_package_replacement.py, jiuwenswarm/server/runtime/marketplace/npm_plugin_source.py, jiuwenswarm/server/runtime/agent_adapter/interface.py, jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/LingganSquare.tsx, jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/MarketplacePage.tsx, jiuwenswarm/channels/web/frontend/src/stores/pluginPackageStore.ts | 无独立 D：用户在会话中确认复用本机安装清单保存灵感来源的方案，无独立设计文档。 |
| [F_20261125_1517_new-conversation-plugin-defaults](F_20261125_1517_new-conversation-plugin-defaults.md) | F | 新建会话默认开启已安装插件 | EagleZhou | jiuwenswarm/server/runtime/agent_adapter, jiuwenswarm/channels/web/frontend | jiuwenswarm/channels/web/frontend/src/App.tsx, jiuwenswarm/channels/web/frontend/src/components/ChatPanel/ExtensionPickerPanel.tsx, jiuwenswarm/channels/web/frontend/src/hooks/useWebSocket.ts, jiuwenswarm/common/schema/chat_send.py, jiuwenswarm/server/runtime/agent_adapter/interface.py | 无独立 D：按用户要求调整已安装插件的会话默认选择，沿用现有安装、连接和会话装备契约。 |
| [F_20261127_1153_semantic-gateway-provider](F_20261127_1153_semantic-gateway-provider.md) | F | 模型设置增加语义网关 | EagleZhou | jiuwenswarm/channels/web/frontend, jiuwenswarm/common | jiuwenswarm/common/semantic_gateway_identity.py, jiuwenswarm/common/llm_provider_compat_patch.py, jiuwenswarm/channels/web/frontend/src/features/settings/modules/models/modelAdapters.ts, jiuwenswarm/channels/web/frontend/src/features/settings/modules/models/ModelProviderSelect.tsx, jiuwenswarm/channels/web/frontend/src/features/settings/modules/models/ModelDialog.tsx, jiuwenswarm/channels/web/frontend/src/features/settings/modules/models/modelVendorLabels.ts, jiuwenswarm/channels/web/frontend/src/features/settings/modules/models/modelPresentation.ts | 无独立 D：用户明确指定厂商名称、OpenAI 协议、默认地址和模型名，并要求只填写 API Key 与上下文长度。 |

<a id="module-9"></a>

## jiuwenswarm/common

| ID / 文档 | 类型 | 标题 | 作者 | 模块 | 代码文件 | 关联 D |
|---|---|---|---|---|---|---|
| [F_20261123_2341_desktop-linggan-sso](F_20261123_2341_desktop-linggan-sso.md) | F | 桌面灵感登录及 UAG 定向身份透传第一版 | EagleZhou | jiuwenswarm/channels/desktop, jiuwenswarm/common, jiuwenswarm/observability, jiuwenswarm/server/runtime/agent_adapter | jiuwenswarm/channels/desktop/electron/linggan_sso.cjs, jiuwenswarm/channels/desktop/electron/main.cjs, jiuwenswarm/common/uag_identity.py, jiuwenswarm/common/mcp_config.py, jiuwenswarm/common/utils.py, jiuwenswarm/observability/linggan_trace.py, jiuwenswarm/server/runtime/agent_adapter/interface.py, jiuwenswarm/server/runtime/agent_adapter/interface_deep.py | 无独立 D：用户在会话中明确授权第一版直接透传登录凭据，并限定 UAG 域名，不另建独立设计。 |
| [F_20261127_1153_semantic-gateway-provider](F_20261127_1153_semantic-gateway-provider.md) | F | 模型设置增加语义网关 | EagleZhou | jiuwenswarm/channels/web/frontend, jiuwenswarm/common | jiuwenswarm/common/semantic_gateway_identity.py, jiuwenswarm/common/llm_provider_compat_patch.py, jiuwenswarm/channels/web/frontend/src/features/settings/modules/models/modelAdapters.ts, jiuwenswarm/channels/web/frontend/src/features/settings/modules/models/ModelProviderSelect.tsx, jiuwenswarm/channels/web/frontend/src/features/settings/modules/models/ModelDialog.tsx, jiuwenswarm/channels/web/frontend/src/features/settings/modules/models/modelVendorLabels.ts, jiuwenswarm/channels/web/frontend/src/features/settings/modules/models/modelPresentation.ts | 无独立 D：用户明确指定厂商名称、OpenAI 协议、默认地址和模型名，并要求只填写 API Key 与上下文长度。 |
| [F_20261127_1504_uag-agent-id-header](F_20261127_1504_uag-agent-id-header.md) | F | MCP 与自定义工具 UAG 请求增加可配置 Agent ID | EagleZhou | jiuwenswarm/common | jiuwenswarm/common/uag_identity.py, tests/unit_tests/common/test_uag_identity.py, docs/zh/desktop-sso.md, docs/en/desktop-sso.md | 无独立 D：用户明确要求增加 X-UAG-AGENT-ID、支持环境变量配置，默认 WorkSwarm-Finance，沿用现有 UAG 请求头链路。 |

<a id="module-10"></a>

## jiuwenswarm/common/config_panel

| ID / 文档 | 类型 | 标题 | 作者 | 模块 | 代码文件 | 关联 D |
|---|---|---|---|---|---|---|
| [F_20261103_1124_sdk-web-retrieval](F_20261103_1124_sdk-web-retrieval.md) | F | 接入 SDK Web 质量控制与检索预算 | ShowHsiang | jiuwenswarm/server/runtime/agent_adapter, jiuwenswarm/resources, jiuwenswarm/common/config_panel, jiuwenswarm/server/control, jiuwenswarm/agents/harness/common/tools, jiuwenswarm/agents/harness/common/recommendation, jiuwenswarm/channels/web/frontend, jiuwenswarm/agents/harness/common/rails, scripts | jiuwenswarm/server/runtime/agent_adapter/trusted_web_search.py, jiuwenswarm/server/runtime/agent_adapter/interface_deep.py, jiuwenswarm/server/runtime/agent_adapter/interface_code.py, jiuwenswarm/resources/.env.template, tests/unit_tests/agentserver/permissions/test_trusted_web_search.py, tests/unit_tests/agentserver/permissions/test_deep_required_composition.py, tests/unit_tests/agentserver/permissions/test_permission_cold_build.py, jiuwenswarm/common/utils.py, jiuwenswarm/common/config_panel/config_set_handlers.py, jiuwenswarm/server/control/config_service.py, jiuwenswarm/agents/harness/common/tools/search_tools.py, jiuwenswarm/agents/harness/common/tools/mcp_toolkits.py, jiuwenswarm/agents/harness/common/recommendation/topic_search.py, jiuwenswarm/agents/harness/common/recommendation/topic_model.py, jiuwenswarm/agents/harness/common/recommendation/topic_starter.py, jiuwenswarm/channels/web/frontend/src/features/settings/services/settingsContract.ts, jiuwenswarm/channels/web/frontend/src/features/settings/modules/agent/definition.ts, jiuwenswarm/channels/web/frontend/src/i18n/locales/zh.json, jiuwenswarm/channels/web/frontend/src/i18n/locales/en.json, jiuwenswarm/channels/web/frontend/tests/settingsRefactor.test.mjs, jiuwenswarm/channels/web/frontend/tests/fixtures/free-search-settings/index.html, jiuwenswarm/channels/web/frontend/tests/fixtures/free-search-settings/main.tsx, jiuwenswarm/channels/web/frontend/tests/fixtures/free-search-settings/vite.config.ts, tests/unit_tests/common/test_free_search_settings.py, tests/unit_tests/gateway/test_app_web_handlers.py, docs/en/Configuration.md, docs/zh/配置信息.md, jiuwenswarm/agents/harness/common/rails/browser_task_prompt_rail.py, scripts/release_dependencies.py, scripts/build.sh, scripts/build.ps1, tests/unit_tests/agentserver/test_browser_search_fallback_prompt.py, tests/unit_tests/test_release_dependencies.py, pyproject.toml, uv.lock | 无独立 D：用户在对话中确认实际搜索案例分析后的调整策略，无独立设计文档。 |

<a id="module-11"></a>

## jiuwenswarm/extensions/sdk

| ID / 文档 | 类型 | 标题 | 作者 | 模块 | 代码文件 | 关联 D |
|---|---|---|---|---|---|---|
| [F_20261027_1843_ttse-plugin-rail](F_20261027_1843_ttse-plugin-rail.md) | F | TTSE 以插件 Rail 接入主 Coding Agent | xinyang_bali | jiuwenswarm/server/runtime/agent_adapter, jiuwenswarm/agents/harness, jiuwenswarm/extensions/sdk, jiuwenswarm/resources/plugins/ttse | jiuwenswarm/server/runtime/agent_adapter/plugin_runtime.py, jiuwenswarm/server/runtime/agent_adapter/interface_deep.py, jiuwenswarm/server/runtime/agent_adapter/interface_code.py, jiuwenswarm/extensions/sdk/plugin_runtime.py, jiuwenswarm/agents/harness/agent_observability.py, jiuwenswarm/resources/plugins/ttse/manifest.json, scripts/package_ttse_plugin.py | 无独立 D：用户确认执行 D:/files/自演进/方案/ttse适配code agent 中的外部适配方案，该资料没有仓内 D 标识。 |

<a id="module-12"></a>

## jiuwenswarm/extensions/trace_rsi

| ID / 文档 | 类型 | 标题 | 作者 | 模块 | 代码文件 | 关联 D |
|---|---|---|---|---|---|---|
| [F_20261126_1656_trace-rsi-real-model](F_20261126_1656_trace-rsi-real-model.md) | F | 通用轨迹驱动 RSI 的真实模型闭环验证 | 待确认 | jiuwenswarm/extensions/trace_rsi | jiuwenswarm/extensions/trace_rsi/optimizer.py, jiuwenswarm/extensions/trace_rsi/trial.py, jiuwenswarm/extensions/trace_rsi/skills/trace-rsi/SKILL.md, tests/integration/test_trace_rsi.py, scripts/package_trace_rsi.py, scripts/evaluate_trace_rsi.py | 无独立 D：延续用户已确认的通用 RSI 扩展包原型，按真实回放发现修正实现并验证。 |

<a id="module-13"></a>

## jiuwenswarm/observability

| ID / 文档 | 类型 | 标题 | 作者 | 模块 | 代码文件 | 关联 D |
|---|---|---|---|---|---|---|
| [F_20261123_2341_desktop-linggan-sso](F_20261123_2341_desktop-linggan-sso.md) | F | 桌面灵感登录及 UAG 定向身份透传第一版 | EagleZhou | jiuwenswarm/channels/desktop, jiuwenswarm/common, jiuwenswarm/observability, jiuwenswarm/server/runtime/agent_adapter | jiuwenswarm/channels/desktop/electron/linggan_sso.cjs, jiuwenswarm/channels/desktop/electron/main.cjs, jiuwenswarm/common/uag_identity.py, jiuwenswarm/common/mcp_config.py, jiuwenswarm/common/utils.py, jiuwenswarm/observability/linggan_trace.py, jiuwenswarm/server/runtime/agent_adapter/interface.py, jiuwenswarm/server/runtime/agent_adapter/interface_deep.py | 无独立 D：用户在会话中明确授权第一版直接透传登录凭据，并限定 UAG 域名，不另建独立设计。 |
| [F_20261127_1420_trace-source-identity](F_20261127_1420_trace-source-identity.md) | F | Swarm 上报来源和版本并固定请求根名称 | EagleZhou | jiuwenswarm/observability | jiuwenswarm/observability/linggan_trace.py, tests/unit_tests/observability/test_trace_source_identity.py, tests/unit_tests/agentserver/test_interface_stream_memory.py, docs/zh/调试追踪.md, docs/en/DebugTrace.md | 无独立 D：用户已确认仅在 Swarm 本地补充来源、版本，并将请求根名称固定为 WorkSwarm-Finance；不修改 agent-core 或服务器 WorkSwarm。 |

<a id="module-14"></a>

## jiuwenswarm/resources

| ID / 文档 | 类型 | 标题 | 作者 | 模块 | 代码文件 | 关联 D |
|---|---|---|---|---|---|---|
| [F_20261103_1124_sdk-web-retrieval](F_20261103_1124_sdk-web-retrieval.md) | F | 接入 SDK Web 质量控制与检索预算 | ShowHsiang | jiuwenswarm/server/runtime/agent_adapter, jiuwenswarm/resources, jiuwenswarm/common/config_panel, jiuwenswarm/server/control, jiuwenswarm/agents/harness/common/tools, jiuwenswarm/agents/harness/common/recommendation, jiuwenswarm/channels/web/frontend, jiuwenswarm/agents/harness/common/rails, scripts | jiuwenswarm/server/runtime/agent_adapter/trusted_web_search.py, jiuwenswarm/server/runtime/agent_adapter/interface_deep.py, jiuwenswarm/server/runtime/agent_adapter/interface_code.py, jiuwenswarm/resources/.env.template, tests/unit_tests/agentserver/permissions/test_trusted_web_search.py, tests/unit_tests/agentserver/permissions/test_deep_required_composition.py, tests/unit_tests/agentserver/permissions/test_permission_cold_build.py, jiuwenswarm/common/utils.py, jiuwenswarm/common/config_panel/config_set_handlers.py, jiuwenswarm/server/control/config_service.py, jiuwenswarm/agents/harness/common/tools/search_tools.py, jiuwenswarm/agents/harness/common/tools/mcp_toolkits.py, jiuwenswarm/agents/harness/common/recommendation/topic_search.py, jiuwenswarm/agents/harness/common/recommendation/topic_model.py, jiuwenswarm/agents/harness/common/recommendation/topic_starter.py, jiuwenswarm/channels/web/frontend/src/features/settings/services/settingsContract.ts, jiuwenswarm/channels/web/frontend/src/features/settings/modules/agent/definition.ts, jiuwenswarm/channels/web/frontend/src/i18n/locales/zh.json, jiuwenswarm/channels/web/frontend/src/i18n/locales/en.json, jiuwenswarm/channels/web/frontend/tests/settingsRefactor.test.mjs, jiuwenswarm/channels/web/frontend/tests/fixtures/free-search-settings/index.html, jiuwenswarm/channels/web/frontend/tests/fixtures/free-search-settings/main.tsx, jiuwenswarm/channels/web/frontend/tests/fixtures/free-search-settings/vite.config.ts, tests/unit_tests/common/test_free_search_settings.py, tests/unit_tests/gateway/test_app_web_handlers.py, docs/en/Configuration.md, docs/zh/配置信息.md, jiuwenswarm/agents/harness/common/rails/browser_task_prompt_rail.py, scripts/release_dependencies.py, scripts/build.sh, scripts/build.ps1, tests/unit_tests/agentserver/test_browser_search_fallback_prompt.py, tests/unit_tests/test_release_dependencies.py, pyproject.toml, uv.lock | 无独立 D：用户在对话中确认实际搜索案例分析后的调整策略，无独立设计文档。 |
| [F_20261127_1143_trace-content-defaults](F_20261127_1143_trace-content-defaults.md) | F | 随包启用各模式 Trace 并保留问答和工具正文 | EagleZhou | jiuwenswarm/resources | jiuwenswarm/resources/config.yaml, docs/zh/调试追踪.md, docs/en/DebugTrace.md | 无独立 D：用户已确认各模式均上报，保留问答和工具正文，并由服务器 Collector 对凭据做选择性脱敏。 |

<a id="module-15"></a>

## jiuwenswarm/resources/plugins/ttse

| ID / 文档 | 类型 | 标题 | 作者 | 模块 | 代码文件 | 关联 D |
|---|---|---|---|---|---|---|
| [F_20261027_1843_ttse-plugin-rail](F_20261027_1843_ttse-plugin-rail.md) | F | TTSE 以插件 Rail 接入主 Coding Agent | xinyang_bali | jiuwenswarm/server/runtime/agent_adapter, jiuwenswarm/agents/harness, jiuwenswarm/extensions/sdk, jiuwenswarm/resources/plugins/ttse | jiuwenswarm/server/runtime/agent_adapter/plugin_runtime.py, jiuwenswarm/server/runtime/agent_adapter/interface_deep.py, jiuwenswarm/server/runtime/agent_adapter/interface_code.py, jiuwenswarm/extensions/sdk/plugin_runtime.py, jiuwenswarm/agents/harness/agent_observability.py, jiuwenswarm/resources/plugins/ttse/manifest.json, scripts/package_ttse_plugin.py | 无独立 D：用户确认执行 D:/files/自演进/方案/ttse适配code agent 中的外部适配方案，该资料没有仓内 D 标识。 |

<a id="module-16"></a>

## jiuwenswarm/server/control

| ID / 文档 | 类型 | 标题 | 作者 | 模块 | 代码文件 | 关联 D |
|---|---|---|---|---|---|---|
| [F_20261103_1124_sdk-web-retrieval](F_20261103_1124_sdk-web-retrieval.md) | F | 接入 SDK Web 质量控制与检索预算 | ShowHsiang | jiuwenswarm/server/runtime/agent_adapter, jiuwenswarm/resources, jiuwenswarm/common/config_panel, jiuwenswarm/server/control, jiuwenswarm/agents/harness/common/tools, jiuwenswarm/agents/harness/common/recommendation, jiuwenswarm/channels/web/frontend, jiuwenswarm/agents/harness/common/rails, scripts | jiuwenswarm/server/runtime/agent_adapter/trusted_web_search.py, jiuwenswarm/server/runtime/agent_adapter/interface_deep.py, jiuwenswarm/server/runtime/agent_adapter/interface_code.py, jiuwenswarm/resources/.env.template, tests/unit_tests/agentserver/permissions/test_trusted_web_search.py, tests/unit_tests/agentserver/permissions/test_deep_required_composition.py, tests/unit_tests/agentserver/permissions/test_permission_cold_build.py, jiuwenswarm/common/utils.py, jiuwenswarm/common/config_panel/config_set_handlers.py, jiuwenswarm/server/control/config_service.py, jiuwenswarm/agents/harness/common/tools/search_tools.py, jiuwenswarm/agents/harness/common/tools/mcp_toolkits.py, jiuwenswarm/agents/harness/common/recommendation/topic_search.py, jiuwenswarm/agents/harness/common/recommendation/topic_model.py, jiuwenswarm/agents/harness/common/recommendation/topic_starter.py, jiuwenswarm/channels/web/frontend/src/features/settings/services/settingsContract.ts, jiuwenswarm/channels/web/frontend/src/features/settings/modules/agent/definition.ts, jiuwenswarm/channels/web/frontend/src/i18n/locales/zh.json, jiuwenswarm/channels/web/frontend/src/i18n/locales/en.json, jiuwenswarm/channels/web/frontend/tests/settingsRefactor.test.mjs, jiuwenswarm/channels/web/frontend/tests/fixtures/free-search-settings/index.html, jiuwenswarm/channels/web/frontend/tests/fixtures/free-search-settings/main.tsx, jiuwenswarm/channels/web/frontend/tests/fixtures/free-search-settings/vite.config.ts, tests/unit_tests/common/test_free_search_settings.py, tests/unit_tests/gateway/test_app_web_handlers.py, docs/en/Configuration.md, docs/zh/配置信息.md, jiuwenswarm/agents/harness/common/rails/browser_task_prompt_rail.py, scripts/release_dependencies.py, scripts/build.sh, scripts/build.ps1, tests/unit_tests/agentserver/test_browser_search_fallback_prompt.py, tests/unit_tests/test_release_dependencies.py, pyproject.toml, uv.lock | 无独立 D：用户在对话中确认实际搜索案例分析后的调整策略，无独立设计文档。 |

<a id="module-17"></a>

## jiuwenswarm/server/runtime

| ID / 文档 | 类型 | 标题 | 作者 | 模块 | 代码文件 | 关联 D |
|---|---|---|---|---|---|---|
| [F_20261116_1248_npm-plugin-import](F_20261116_1248_npm-plugin-import.md) | F | 从 npm 导入 WorkSwarm 插件 | EagleZhou | jiuwenswarm/server/runtime, jiuwenswarm/channels/web/frontend | jiuwenswarm/server/runtime/marketplace/npm_plugin_source.py, jiuwenswarm/server/runtime/extension_package_manager.py, jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/UploadFileCreateModal.tsx, jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/LingganSquare.tsx, jiuwenswarm/server/runtime/agent_adapter/interface.py | 无独立 D：按用户明确的 npm 导入及灵感广场开发需求实施，无独立 D 文档。 |
| [F_20261125_0016_linggan-plugin-updates](F_20261125_0016_linggan-plugin-updates.md) | F | 灵感广场显示本机插件版本并支持更新 | EagleZhou | jiuwenswarm/server/runtime, jiuwenswarm/channels/web/frontend | jiuwenswarm/server/runtime/extension_package_manager.py, jiuwenswarm/server/runtime/plugin_package_replacement.py, jiuwenswarm/server/runtime/marketplace/npm_plugin_source.py, jiuwenswarm/server/runtime/agent_adapter/interface.py, jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/LingganSquare.tsx, jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/MarketplacePage.tsx, jiuwenswarm/channels/web/frontend/src/stores/pluginPackageStore.ts | 无独立 D：用户在会话中确认复用本机安装清单保存灵感来源的方案，无独立设计文档。 |

<a id="module-18"></a>

## jiuwenswarm/server/runtime/agent_adapter

| ID / 文档 | 类型 | 标题 | 作者 | 模块 | 代码文件 | 关联 D |
|---|---|---|---|---|---|---|
| [F_20261027_1843_ttse-plugin-rail](F_20261027_1843_ttse-plugin-rail.md) | F | TTSE 以插件 Rail 接入主 Coding Agent | xinyang_bali | jiuwenswarm/server/runtime/agent_adapter, jiuwenswarm/agents/harness, jiuwenswarm/extensions/sdk, jiuwenswarm/resources/plugins/ttse | jiuwenswarm/server/runtime/agent_adapter/plugin_runtime.py, jiuwenswarm/server/runtime/agent_adapter/interface_deep.py, jiuwenswarm/server/runtime/agent_adapter/interface_code.py, jiuwenswarm/extensions/sdk/plugin_runtime.py, jiuwenswarm/agents/harness/agent_observability.py, jiuwenswarm/resources/plugins/ttse/manifest.json, scripts/package_ttse_plugin.py | 无独立 D：用户确认执行 D:/files/自演进/方案/ttse适配code agent 中的外部适配方案，该资料没有仓内 D 标识。 |
| [F_20261027_2015_bilingual-progressive-tool-discovery](jiuwenswarm/agents/harness/common/tools/F_20261027_2015_bilingual-progressive-tool-discovery.md) | F | 中英文渐进式工具发现 | MengHan18 | jiuwenswarm/agents/harness/common/tools, jiuwenswarm/agents/harness/common/rails, jiuwenswarm/server/runtime/agent_adapter | jiuwenswarm/agents/harness/common/tools/tool_discovery_catalog.py, jiuwenswarm/agents/harness/common/tools/tool_retrieval_toolkits.py, jiuwenswarm/agents/harness/common/rails/tool_retrieval_prompt_rail.py, jiuwenswarm/agents/harness/code/rails/heartbeat_rail.py, jiuwenswarm/agents/harness/team/rails/team_member_skill_toolkit_rail.py, jiuwenswarm/server/runtime/agent_adapter/interface_deep.py, jiuwenswarm/server/runtime/agent_adapter/interface_code.py, tests/unit_tests/agentserver/test_tool_discovery_language.py | 无独立 D：针对 Issue 5615 后续扩展的已确认实现，未建立独立仓内设计编号 |
| [F_20261029_1757_mcp-app-agent-stack-refresh](F_20261029_1757_mcp-app-agent-stack-refresh.md) | F | MCP App 到 Agent 的 stacked PR 更新 | LI Jinyang | jiuwenswarm/channels/web/frontend, jiuwenswarm/server/runtime/agent_adapter | jiuwenswarm/channels/web/frontend/src/features/mcpApps/mcpAppContext.ts, jiuwenswarm/channels/web/frontend/src/components/ChatPanel/McpAppView.tsx, jiuwenswarm/channels/web/frontend/src/App.tsx, jiuwenswarm/channels/web/frontend/src/hooks/useWebSocket.ts, jiuwenswarm/server/runtime/agent_adapter/user_turn.py | 无独立 D：本次迁移已有 follow-up 实现，不新建方案；需求依据为主仓库 issue 4944 和原 MR !1。 |
| [F_20261103_1124_sdk-web-retrieval](F_20261103_1124_sdk-web-retrieval.md) | F | 接入 SDK Web 质量控制与检索预算 | ShowHsiang | jiuwenswarm/server/runtime/agent_adapter, jiuwenswarm/resources, jiuwenswarm/common/config_panel, jiuwenswarm/server/control, jiuwenswarm/agents/harness/common/tools, jiuwenswarm/agents/harness/common/recommendation, jiuwenswarm/channels/web/frontend, jiuwenswarm/agents/harness/common/rails, scripts | jiuwenswarm/server/runtime/agent_adapter/trusted_web_search.py, jiuwenswarm/server/runtime/agent_adapter/interface_deep.py, jiuwenswarm/server/runtime/agent_adapter/interface_code.py, jiuwenswarm/resources/.env.template, tests/unit_tests/agentserver/permissions/test_trusted_web_search.py, tests/unit_tests/agentserver/permissions/test_deep_required_composition.py, tests/unit_tests/agentserver/permissions/test_permission_cold_build.py, jiuwenswarm/common/utils.py, jiuwenswarm/common/config_panel/config_set_handlers.py, jiuwenswarm/server/control/config_service.py, jiuwenswarm/agents/harness/common/tools/search_tools.py, jiuwenswarm/agents/harness/common/tools/mcp_toolkits.py, jiuwenswarm/agents/harness/common/recommendation/topic_search.py, jiuwenswarm/agents/harness/common/recommendation/topic_model.py, jiuwenswarm/agents/harness/common/recommendation/topic_starter.py, jiuwenswarm/channels/web/frontend/src/features/settings/services/settingsContract.ts, jiuwenswarm/channels/web/frontend/src/features/settings/modules/agent/definition.ts, jiuwenswarm/channels/web/frontend/src/i18n/locales/zh.json, jiuwenswarm/channels/web/frontend/src/i18n/locales/en.json, jiuwenswarm/channels/web/frontend/tests/settingsRefactor.test.mjs, jiuwenswarm/channels/web/frontend/tests/fixtures/free-search-settings/index.html, jiuwenswarm/channels/web/frontend/tests/fixtures/free-search-settings/main.tsx, jiuwenswarm/channels/web/frontend/tests/fixtures/free-search-settings/vite.config.ts, tests/unit_tests/common/test_free_search_settings.py, tests/unit_tests/gateway/test_app_web_handlers.py, docs/en/Configuration.md, docs/zh/配置信息.md, jiuwenswarm/agents/harness/common/rails/browser_task_prompt_rail.py, scripts/release_dependencies.py, scripts/build.sh, scripts/build.ps1, tests/unit_tests/agentserver/test_browser_search_fallback_prompt.py, tests/unit_tests/test_release_dependencies.py, pyproject.toml, uv.lock | 无独立 D：用户在对话中确认实际搜索案例分析后的调整策略，无独立设计文档。 |
| [F_20261123_2341_desktop-linggan-sso](F_20261123_2341_desktop-linggan-sso.md) | F | 桌面灵感登录及 UAG 定向身份透传第一版 | EagleZhou | jiuwenswarm/channels/desktop, jiuwenswarm/common, jiuwenswarm/observability, jiuwenswarm/server/runtime/agent_adapter | jiuwenswarm/channels/desktop/electron/linggan_sso.cjs, jiuwenswarm/channels/desktop/electron/main.cjs, jiuwenswarm/common/uag_identity.py, jiuwenswarm/common/mcp_config.py, jiuwenswarm/common/utils.py, jiuwenswarm/observability/linggan_trace.py, jiuwenswarm/server/runtime/agent_adapter/interface.py, jiuwenswarm/server/runtime/agent_adapter/interface_deep.py | 无独立 D：用户在会话中明确授权第一版直接透传登录凭据，并限定 UAG 域名，不另建独立设计。 |
| [F_20261125_1517_new-conversation-plugin-defaults](F_20261125_1517_new-conversation-plugin-defaults.md) | F | 新建会话默认开启已安装插件 | EagleZhou | jiuwenswarm/server/runtime/agent_adapter, jiuwenswarm/channels/web/frontend | jiuwenswarm/channels/web/frontend/src/App.tsx, jiuwenswarm/channels/web/frontend/src/components/ChatPanel/ExtensionPickerPanel.tsx, jiuwenswarm/channels/web/frontend/src/hooks/useWebSocket.ts, jiuwenswarm/common/schema/chat_send.py, jiuwenswarm/server/runtime/agent_adapter/interface.py | 无独立 D：按用户要求调整已安装插件的会话默认选择，沿用现有安装、连接和会话装备契约。 |

<a id="module-19"></a>

## jiuwenswarm/server/runtime/attachments

| ID / 文档 | 类型 | 标题 | 作者 | 模块 | 代码文件 | 关联 D |
|---|---|---|---|---|---|---|
| [F_20261128_2300_mcp_attachment_host](F_20261128_2300_mcp_attachment_host.md) | feature | Opt-in host authorization for external MCP attachments | Employee Agent Bot | jiuwenswarm/server/runtime/attachments, jiuwenswarm/server/runtime/mcp, jiuwenswarm/agents/harness/common/rails | jiuwenswarm/server/runtime/attachments/mcp_attachment_controller.py, jiuwenswarm/server/runtime/attachments/mcp_attachment_store.py, jiuwenswarm/server/runtime/mcp/attachment_context.py, jiuwenswarm/agents/harness/common/rails/mcp_attachment_approval_rail.py, jiuwenswarm/common/mcp_attachment_contract.py, scripts/experiments/attachment_bridge/host_reader_mcp.py | 无独立 D：User approved generic first-read file consent and code submission; Mac build is paused pending colleague build fixes. |

<a id="module-20"></a>

## jiuwenswarm/server/runtime/mcp

| ID / 文档 | 类型 | 标题 | 作者 | 模块 | 代码文件 | 关联 D |
|---|---|---|---|---|---|---|
| [F_20261128_2300_mcp_attachment_host](F_20261128_2300_mcp_attachment_host.md) | feature | Opt-in host authorization for external MCP attachments | Employee Agent Bot | jiuwenswarm/server/runtime/attachments, jiuwenswarm/server/runtime/mcp, jiuwenswarm/agents/harness/common/rails | jiuwenswarm/server/runtime/attachments/mcp_attachment_controller.py, jiuwenswarm/server/runtime/attachments/mcp_attachment_store.py, jiuwenswarm/server/runtime/mcp/attachment_context.py, jiuwenswarm/agents/harness/common/rails/mcp_attachment_approval_rail.py, jiuwenswarm/common/mcp_attachment_contract.py, scripts/experiments/attachment_bridge/host_reader_mcp.py | 无独立 D：User approved generic first-read file consent and code submission; Mac build is paused pending colleague build fixes. |

<a id="module-21"></a>

## scripts

| ID / 文档 | 类型 | 标题 | 作者 | 模块 | 代码文件 | 关联 D |
|---|---|---|---|---|---|---|
| [F_20261103_1124_sdk-web-retrieval](F_20261103_1124_sdk-web-retrieval.md) | F | 接入 SDK Web 质量控制与检索预算 | ShowHsiang | jiuwenswarm/server/runtime/agent_adapter, jiuwenswarm/resources, jiuwenswarm/common/config_panel, jiuwenswarm/server/control, jiuwenswarm/agents/harness/common/tools, jiuwenswarm/agents/harness/common/recommendation, jiuwenswarm/channels/web/frontend, jiuwenswarm/agents/harness/common/rails, scripts | jiuwenswarm/server/runtime/agent_adapter/trusted_web_search.py, jiuwenswarm/server/runtime/agent_adapter/interface_deep.py, jiuwenswarm/server/runtime/agent_adapter/interface_code.py, jiuwenswarm/resources/.env.template, tests/unit_tests/agentserver/permissions/test_trusted_web_search.py, tests/unit_tests/agentserver/permissions/test_deep_required_composition.py, tests/unit_tests/agentserver/permissions/test_permission_cold_build.py, jiuwenswarm/common/utils.py, jiuwenswarm/common/config_panel/config_set_handlers.py, jiuwenswarm/server/control/config_service.py, jiuwenswarm/agents/harness/common/tools/search_tools.py, jiuwenswarm/agents/harness/common/tools/mcp_toolkits.py, jiuwenswarm/agents/harness/common/recommendation/topic_search.py, jiuwenswarm/agents/harness/common/recommendation/topic_model.py, jiuwenswarm/agents/harness/common/recommendation/topic_starter.py, jiuwenswarm/channels/web/frontend/src/features/settings/services/settingsContract.ts, jiuwenswarm/channels/web/frontend/src/features/settings/modules/agent/definition.ts, jiuwenswarm/channels/web/frontend/src/i18n/locales/zh.json, jiuwenswarm/channels/web/frontend/src/i18n/locales/en.json, jiuwenswarm/channels/web/frontend/tests/settingsRefactor.test.mjs, jiuwenswarm/channels/web/frontend/tests/fixtures/free-search-settings/index.html, jiuwenswarm/channels/web/frontend/tests/fixtures/free-search-settings/main.tsx, jiuwenswarm/channels/web/frontend/tests/fixtures/free-search-settings/vite.config.ts, tests/unit_tests/common/test_free_search_settings.py, tests/unit_tests/gateway/test_app_web_handlers.py, docs/en/Configuration.md, docs/zh/配置信息.md, jiuwenswarm/agents/harness/common/rails/browser_task_prompt_rail.py, scripts/release_dependencies.py, scripts/build.sh, scripts/build.ps1, tests/unit_tests/agentserver/test_browser_search_fallback_prompt.py, tests/unit_tests/test_release_dependencies.py, pyproject.toml, uv.lock | 无独立 D：用户在对话中确认实际搜索案例分析后的调整策略，无独立设计文档。 |
| [F_20261128_2139_macos-electron-sso-entry](F_20261128_2139_macos-electron-sso-entry.md) | F | macOS 原打包入口包含灵感 SSO | EagleZhou | scripts, jiuwenswarm/channels/desktop | scripts/build-macos.sh, tests/unit_tests/scripts/test_macos_desktop_entry.py, docs/zh/desktop-sso.md, docs/en/desktop-sso.md | 无独立 D：用户要求 macOS 打包包含灵感 SSO 和当前仓库代码，并明确要求保留原命名、避免扩大修改范围。 |

<a id="module-22"></a>

## scripts/experiments/attachment_bridge

| ID / 文档 | 类型 | 标题 | 作者 | 模块 | 代码文件 | 关联 D |
|---|---|---|---|---|---|---|
| [F_20261128_1901_attachment_bridge_experiment](F_20261128_1901_attachment_bridge_experiment.md) | feature | Workswarm MCP attachment bridge feasibility experiment | Employee Agent Bot | scripts/experiments/attachment_bridge, tests/unit_tests/agentserver | scripts/experiments/attachment_bridge/bridge.py, scripts/experiments/attachment_bridge/reader_mcp.py, scripts/experiments/attachment_bridge/core_probe.mjs, scripts/experiments/attachment_bridge/README.md, tests/unit_tests/agentserver/test_attachment_bridge_experiment.py, .github/workflows/macos-test.yml | 无独立 D：User approved local validation before a functional PR; this implementation is limited to feasibility and product wiring remains unfinished. |

<a id="module-23"></a>

## tests/unit_tests/agentserver

| ID / 文档 | 类型 | 标题 | 作者 | 模块 | 代码文件 | 关联 D |
|---|---|---|---|---|---|---|
| [F_20261128_1901_attachment_bridge_experiment](F_20261128_1901_attachment_bridge_experiment.md) | feature | Workswarm MCP attachment bridge feasibility experiment | Employee Agent Bot | scripts/experiments/attachment_bridge, tests/unit_tests/agentserver | scripts/experiments/attachment_bridge/bridge.py, scripts/experiments/attachment_bridge/reader_mcp.py, scripts/experiments/attachment_bridge/core_probe.mjs, scripts/experiments/attachment_bridge/README.md, tests/unit_tests/agentserver/test_attachment_bridge_experiment.py, .github/workflows/macos-test.yml | 无独立 D：User approved local validation before a functional PR; this implementation is limited to feasibility and product wiring remains unfinished. |
