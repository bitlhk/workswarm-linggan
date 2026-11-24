# UAG 审计查看器 / UAG Audit Viewer

本版桌面 WorkSwarm 在首次启动时安装随包提供的 UAG 审计查看器。进入对话后可从右侧详情面板打开「网关审计」。手动卸载后入口会消失，重启不会重装。也可以将此示例目录打包为 ZIP，在「扩展 → 导入」中手动安装。开发者继续在 UAG 注册业务 MCP 或 API。

This desktop build installs the bundled viewer on first launch. Open a conversation and select Gateway audit in its right-hand details panel. Uninstalling removes the entry and restarting respects that choice. To install manually, zip this example directory and use the Extensions import flow. Developers continue to register their business MCP and HTTP APIs in UAG.

此包只声明宿主内置的审计面板。回执读取由支持 UAG 审计的 WorkSwarm 宿主和 UAG 授权接口提供。

The package declares the host-provided audit panel. Receipt retrieval requires a WorkSwarm host and a UAG deployment configured for authorized audit reads.

管理员随桌面版下发两项宿主配置。将 `JIUWENSWARM_UAG_AUDIT_ORIGIN` 设为网关的 HTTPS origin，将 `JIUWENSWARM_UAG_AUDIT_TENANT` 设为网关租户 UUID。两项有效后，宿主会信任该网关并启用审计。用户登录灵感后即可在对话右侧查看回执。已有的 `JIUWENSWARM_UAG_ORIGINS` 仍可用于其他 UAG 调用。使用私有 CA 的联验环境可设置 `JIUWENSWARM_UAG_AUDIT_CA_FILE`，证书文件须放在 WorkSwarm 数据目录内。

Administrators provision `JIUWENSWARM_UAG_AUDIT_ORIGIN` and `JIUWENSWARM_UAG_AUDIT_TENANT` with the gateway HTTPS origin and tenant UUID. A valid pair enables audit and trusts that exact gateway. Users sign in to Linggan and open the conversation sidebar. The existing `JIUWENSWARM_UAG_ORIGINS` remains available for other gateway calls. With a private CA, set `JIUWENSWARM_UAG_AUDIT_CA_FILE` to a certificate under the WorkSwarm data directory.

如果网关已登记的 MCP 资源仅支持 `2025-03-26`，将对应的网关路径填入 `JIUWENSWARM_UAG_MCP_20250326_PATHS`，多个路径以逗号分隔。其他 MCP 调用使用 SDK 默认协商。

For registered gateway MCP routes that require `2025-03-26`, list the exact paths in `JIUWENSWARM_UAG_MCP_20250326_PATHS`, separated by commas. Other MCP calls use normal SDK negotiation.

同一个应用可在多个对话中使用。WorkSwarm 按对话保存网关返回的调用号，打开侧栏时只请求当前对话的回执。UAG 根据当前用户、租户和已登记应用校验回执读取权限。

The same application can run in several conversations. WorkSwarm stores gateway call IDs per conversation and requests only that conversation's receipts. UAG checks the current user, tenant, and registered application before returning a receipt.
