# UAG 审计查看器 / UAG Audit Viewer

将此目录打包为 ZIP，使用 WorkSwarm 的「扩展 → 导入」安装。已有对话的右侧详情面板会显示「网关审计」。卸载查看器后入口会消失。开发者继续在 UAG 注册业务 MCP 或 API。

Zip this directory and install it through WorkSwarm’s Extensions import flow. The audit entry appears in the conversation details panel while the viewer is installed. Developers continue to register their business MCP and HTTP APIs in UAG.

此包只声明宿主内置的审计面板。回执读取由支持 UAG 审计的 WorkSwarm 宿主和 UAG 授权接口提供。

The package declares the host-provided audit panel. Receipt retrieval requires a WorkSwarm host and a UAG deployment configured for authorized audit reads.

在 WorkSwarm 宿主配置中启用 `JIUWENSWARM_WORKSWARM_UAT_AUDIT=1`。将网关的 HTTPS origin 加入 `JIUWENSWARM_UAG_ORIGINS`，设置 `JIUWENSWARM_UAG_AUDIT_ORIGIN` 为同一个 origin，并将 `JIUWENSWARM_UAG_AUDIT_TENANT` 设置为网关租户 UUID。审计读取接口和被观察的 Streamable HTTP MCP 调用使用同一个网关。使用私有 CA 的联验环境可设置 `JIUWENSWARM_UAG_AUDIT_CA_FILE`，证书文件须放在 WorkSwarm 数据目录内。查看器包无需保存凭据。

Set `JIUWENSWARM_WORKSWARM_UAT_AUDIT=1`, add the gateway HTTPS origin to `JIUWENSWARM_UAG_ORIGINS`, and set `JIUWENSWARM_UAG_AUDIT_ORIGIN` and `JIUWENSWARM_UAG_AUDIT_TENANT` to that origin and the gateway tenant UUID. The receipt reader and observed Streamable HTTP MCP calls use the same gateway. A private CA can be supplied with `JIUWENSWARM_UAG_AUDIT_CA_FILE` under the WorkSwarm data directory. The viewer package stores no credentials.
