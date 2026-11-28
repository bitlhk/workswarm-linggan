---
id: F_20261128_2300_mcp_attachment_host
title: Opt-in host authorization for external MCP attachments
type: feature
author: Employee Agent Bot
author_email: employee-agent@example.local
designs: []
design_note: User approved generic first-read file consent and code submission; Mac build is paused pending colleague build fixes.
modules:
  - jiuwenswarm/server/runtime/attachments
  - jiuwenswarm/server/runtime/mcp
  - jiuwenswarm/agents/harness/common/rails
files:
  - jiuwenswarm/server/runtime/attachments/mcp_attachment_controller.py
  - jiuwenswarm/server/runtime/attachments/mcp_attachment_store.py
  - jiuwenswarm/server/runtime/mcp/attachment_context.py
  - jiuwenswarm/agents/harness/common/rails/mcp_attachment_approval_rail.py
  - jiuwenswarm/common/mcp_attachment_contract.py
  - scripts/experiments/attachment_bridge/host_reader_mcp.py
---

## 用户行为与适用边界

这是宿主侧公共附件桥接，不是 Finance Core 专用目录授权。用户在个人版
Web/桌面对话上传文件，宿主封存原件并提供资源引用。兼容插件首次读取时，
沿用原生确认交互展示插件名称及文件；确认只授权当前会话内该插件读取指定
文件版本，不授权所在目录。不同目录的多个文件分别登记、分别授权。

没有声明桥接协议的插件保持原行为。此次没有修改 Gateway 依赖、Finance Core
计算代码、构建脚本或品牌内容。旧 Finance Core 仍需插件侧 Provider 适配，
不能仅升级宿主就假定其固定目录限制消失。

## Opt-in contract

The stdio MCP entry can declare the following extra configuration. Installation,
persisted records and runtime construction preserve and validate it:

```json
{
  "attachment_bridge": {
    "version": 1,
    "tools": {
      "read_attachment": {
        "id_path": ["resource_id"],
        "version_path": ["version"]
      }
    }
  }
}
```

Paths select existing argument fields, not filesystem paths or executable code.
One tool invocation selects one file reference; multiple files can be processed
through separate calls. The model sees resource ID, digest version, filename
and size, never the bearer credential. A trusted callback binds the real session,
registered MCP server and exact call. The host injects `workswarm_attachment`
into MCP request `_meta`, not into shared child-process environment variables.

The companion example `host_reader_mcp.py` consumes this metadata, downloads
bounded chunks and checks the full digest. It is not automatically installed.
Finance Core can implement the same consumer behind its BUSINESS_ATTACHMENT
Provider without changing its financial engines. Remote HTTP MCP is not enabled
by this protocol version.

## Resource and authorization lifecycle

Existing attachment normalization and VerifiedDownloadAssetOwner are reused.
The source stays unchanged; the bridge retains a private immutable snapshot,
original filename and SHA-256. Symlinks, hard links, traversal, unsupported file
types and copy-time mutation are rejected. Defaults: 8 uploads per request,
64 MiB per file, 256 MiB retained, 256 resources, 256 KiB chunks, 8 concurrent
reads, 30-minute resource lifetime and 60-second read credentials.

Credentials bind owner, session, plugin and exact version. Consent is independent
of general auto-confirm settings. Reads recheck grants and content; copied call
contexts are invalid after the original invocation ends. `/mcp-files revoke`
revokes the current session's grants and snapshots, not the user's original
files. Adapter cleanup also closes the server and removes snapshots. Removing
an attachment via an unrelated UI operation is not yet wired to revocation.

The initial owner boundary is a local personal profile plus trusted request
identity. Enterprise, teams and unsupported channels are not claimed as supported
attachment ingress. Ordinary non-attachment dispatch must remain unaffected.
The bridge requires POSIX file safety primitives; Windows access is unsupported.

This is a protocol authorization boundary, not an OS sandbox for arbitrary local
MCP executables. A malicious process with the same OS user's file permissions
may bypass the protocol; an authorized plugin can disclose data it has read.
The bounded in-memory audit is diagnostic, not a durable enterprise audit log.

## Verification and delivery

Tests cover sealed bytes, Unicode filenames, files from separate directories,
cross-session/plugin rejection, revocation, consent replay, per-call transport,
timeouts/cancellation, quota boundaries and installation config persistence.
The integration test uses actual stdio MCP and HTTP chunk reads plus native
consent callbacks; it supplies the normalized resume answer programmatically.
It does not prove Mac GUI rendering or an actual model completing the workflow.

Mac GUI, packaged app, real Agent and the full native send_input resume chain
remain NOT_RUN. The user requested code submission only: no new build, Registry
publication or colleague PR until local Mac validation. Existing baseline build
46145796581 succeeded at b8cf0d2a9 but does not contain this host integration.

## Final local receipts

Python 3.11.15, openjiuwen 0.1.21, MCP SDK 1.30.0, Linux. Tests use
`PYTHONPATH=. python -m pytest -o addopts= --asyncio-mode=auto` with local
socket permission. These are targeted regressions, not the whole repository:

- Attachment/controller/consent/store/transport/install tests plus existing
  verified-download, root-context, CUA, upload and experiment tests:
  322 PASS, 1 SKIP in 63.50 seconds.
- Host modes, session input, permission root owner, MCP session scope/state,
  registration and package manifest: 235 PASS in 9.11 seconds.
- Probe cached-transport regression: 6 PASS in 2.38 seconds.
- Total distinct tests across the three final runs: 563 PASS, 1 SKIP.
  The skip is the old experiment's external frozen Core checkout integration;
  the checkout was not supplied to that test. It is not counted as passed.

Receipts: `/tmp/workswarm-mcp-file-bridge-final.xml`,
`/tmp/workswarm-mcp-host-regression-auto.xml`,
`/tmp/workswarm-mcp-probe-final.xml`. An initial host run incorrectly cleared
pytest.ini's asyncio auto mode with addopts override: 10 fixture setup failures,
225 passes. Re-running with the repository's auto mode restored produced the
235-pass receipt; no test expectation was relaxed.

Review fixes include same-server-ID configuration replacement, pending consent
identity, attachment-free unsupported channels, failed batch snapshot cleanup
and stale prewarmed MCP clients. Configuration replacement revokes old tokens
when next observed by the controller; unobserved old tokens retain their short
TTL. Native GUI confirmation and actual packaged Mac behavior remain unverified.
