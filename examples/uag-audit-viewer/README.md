# UAG 审计查看器 / UAG Audit Viewer

将此目录打包为 ZIP，使用 WorkSwarm 的「扩展 → 导入」安装。已有对话的右侧详情面板会显示「网关审计」。卸载查看器后入口会消失。开发者继续在 UAG 注册业务 MCP 或 API。

Zip this directory and install it through WorkSwarm’s Extensions import flow. The audit entry appears in the conversation details panel while the viewer is installed. Developers continue to register their business MCP and HTTP APIs in UAG.

此包只声明宿主内置的审计面板。回执读取由支持 UAG 审计的 WorkSwarm 宿主和 UAG 授权接口提供。

The package declares the host-provided audit panel. Receipt retrieval requires a WorkSwarm host and a UAG deployment configured for authorized audit reads.

当前仅在隔离联验中启用。宿主需要设置 `JIUWENSWARM_WORKSWARM_UAT_AUDIT=1`，将 `https://localhost:24443` 加入 `JIUWENSWARM_UAG_ORIGINS`，并在独立配置目录提供隔离网关的公开证书 `workswarm-uat-ca.pem`。网关须启用审计读取接口。查看器包无需保存凭据。

The initial adapter is opt-in for isolated testing. Set `JIUWENSWARM_WORKSWARM_UAT_AUDIT=1`, allow `https://localhost:24443` in `JIUWENSWARM_UAG_ORIGINS`, and provide the isolated gateway’s public certificate as `workswarm-uat-ca.pem` in the separate WorkSwarm profile. The gateway must expose its authorized receipt reader. The viewer package stores no credentials.
