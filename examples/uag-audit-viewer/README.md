# UAG 审计查看器 / UAG Audit Viewer

桌面 WorkSwarm 首次启动会安装随包提供的 UAG 审计查看器。进入对话后可从右侧详情打开「UAG 审计查看器」。手动卸载后入口会消失，重启不会重装。开发者继续在 UAG 注册业务 MCP 或 API。

This desktop build installs the bundled viewer on first launch. Open a conversation and select UAG Audit Viewer in its right-hand details panel. Uninstalling removes the entry and restarting respects that choice. Developers continue to register their business MCP and HTTP APIs in UAG.

审计页面在 [插件包](../../jiuwenswarm/resources/agent/workspace/plugins/plugin_packages/uag-audit-viewer) 的 `conversation-panel.html` 中。管理员可独立更新桌面数据目录中已安装的受管 `uag-audit-viewer` 包，重新打开面板即可加载新版本。业务插件和桌面应用无需重新构建。旧版只有清单的内置查看器会在宿主升级后补齐页面。

The package contains the panel page in `conversation-panel.html`. Desktop administrators can update the installed managed `uag-audit-viewer` package without rebuilding the desktop app. Reopen the panel to load the update. Desktop upgrades migrate the earlier manifest-only bundled viewer.

带后端的桌面版默认使用灵感网关 `https://gateway.linggan.top` 和组织 `linggan`。管理员可以分别通过 `JIUWENSWARM_UAG_AUDIT_ORIGIN` 和 `JIUWENSWARM_UAG_AUDIT_TENANT` 覆盖。租户值是 UAG 登记的组织短代码。业务包的自定义 HTTP 工具和 `mcp.json` 都应使用当前网关已发布的 `/gateway/<组织短代码>/…` 地址。带应用 ID 的请求若指向其他网关，宿主会拦截。使用私有 CA 的隔离环境可设置 `JIUWENSWARM_UAG_AUDIT_CA_FILE`，证书文件须放在 WorkSwarm 数据目录内。

The desktop build with a managed backend defaults to `https://gateway.linggan.top` and the `linggan` organization. Administrators can override these independently using `JIUWENSWARM_UAG_AUDIT_ORIGIN` and `JIUWENSWARM_UAG_AUDIT_TENANT`. Use a registered organization code for the tenant. Use published `/gateway/<organization-code>/…` URLs on the configured gateway in custom HTTP tools and `mcp.json`. The host rejects requests carrying an application ID to any other origin. With a private CA in an isolated environment, set `JIUWENSWARM_UAG_AUDIT_CA_FILE` to a certificate under the WorkSwarm data directory.

如果网关已登记的 MCP 资源仅支持 `2025-03-26`，将对应的网关路径填入 `JIUWENSWARM_UAG_MCP_20250326_PATHS`，多个路径以逗号分隔。其他 MCP 调用使用 SDK 默认协商。

For registered gateway MCP routes that require `2025-03-26`, list the exact paths in `JIUWENSWARM_UAG_MCP_20250326_PATHS`, separated by commas. Other MCP calls use normal SDK negotiation.

同一个应用可在多个对话中使用。WorkSwarm 按对话保存网关返回的调用号，打开侧栏时只请求当前对话的回执。UAG 根据当前用户、租户和已登记应用校验回执读取权限。

The same application can run in several conversations. WorkSwarm stores gateway call IDs per conversation and requests only that conversation's receipts. UAG checks the current user, tenant, and registered application before returning a receipt.

自定义 HTTP 工具应使用宿主的 `create_uag_http_client()`。GET 和 POST 都能记录回执。端点是否允许调用由 UAG 登记的操作和权限决定。

Custom HTTP tools use the host's `create_uag_http_client()`. GET and POST both capture receipts. UAG continues to enforce the registered operation and permissions.

## Conversation panel contract

- Any installed plugin can declare `"conversation_panel": "conversation-panel.html"` in its manifest. Ship a single UTF-8 HTML document, up to 256 KiB, with inline scripts and styles. The host uses a sandboxed frame, without same-origin or top-level navigation privileges. The document should rely on packaged content.
- The host sends `{type: "conversation-panel.connect", locale, capabilities}` and a transferred `MessagePort`. The built-in managed audit viewer receives `audit.read`. An ordinary imported plugin can render its own panel and receives no audit capability, even if its package ID matches the viewer.
- The audit panel sends `{type: "audit.read"}` over the port and receives `{type: "audit.result", rows}` or a structured error code. The host selects the current conversation and closes the channel when the panel unmounts or navigates. The panel receives no credentials or raw business request data.
