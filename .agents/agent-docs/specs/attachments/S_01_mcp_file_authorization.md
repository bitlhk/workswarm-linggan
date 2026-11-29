---
id: S_01_mcp_file_authorization
title: Opt-in MCP file authorization
type: spec
author: Employee Agent Bot
author_email: employee-agent@example.local
modules:
  - jiuwenswarm/server/runtime/attachments
  - jiuwenswarm/server/runtime/mcp
files:
  - jiuwenswarm/common/mcp_attachment_contract.py
  - jiuwenswarm/server/runtime/attachments/mcp_attachment_controller.py
  - jiuwenswarm/server/runtime/attachments/mcp_attachment_store.py
  - jiuwenswarm/server/runtime/mcp/attachment_context.py
---

## Boundary

Personal POSIX web/desktop attachment ingress is host-owned. An MCP declaration
opts in to `attachment_bridge.version=1`; it never grants filesystem access.
Other channels continue ordinary dispatch but cannot mint attachment authority.
No declaration means the existing MCP behavior remains unchanged.

## Invariants

- Trusted ingress seals exact selected files, never a directory. Model arguments
  may select registered resource IDs and versions but cannot register paths.
- Native first-read consent binds session, current registered plugin configuration
  and exact file version. General auto-confirm does not authorize file access.
- Runtime metadata is per-call, never shared process environment or public tool
  arguments. The callback binds the actual registered server and tool scope.
- Installation and reconnect preserve the validated opt-in declaration. An old
  incompatible cached client is rejected with
  `ATTACHMENT_TRANSPORT_RECONNECT_REQUIRED`, not silently reused.
- Every read checks the grant, resource version and sealed content. Revoke and
  adapter close invalidate grants; bounded lifetime limits abandoned credentials.
- Plugin replacement is detected at the next controller configuration observation,
  revoking prior grants and tokens. Before that observation a previously issued
  credential remains bounded by its TTL. There is no claim of instantaneous
  process-wide configuration-change notification.
- Multi-file ingress failure discards only its new snapshots. Original files and
  prior authorized resources are preserved.
- No document result or financial certification is created by this bridge.

## Consumer contract

`attachment_bridge.tools` maps underlying tool names to `id_path` and
`version_path`, each a bounded array of field keys. The selected ID is 32 lowercase
hex digits; version is `sha256:` followed by 64 lowercase hex digits.
The host passes `_meta.workswarm_attachment` containing `url`, `token` and
`resources`. The URL is loopback-only; the token belongs in the Authorization
header. Consumers request bounded offset/length chunks for the exact ID/version
and verify the full SHA-256 before use. No credential may enter model output.

The reference consumer is `scripts/experiments/attachment_bridge/host_reader_mcp.py`.
This boundary does not sandbox arbitrary executables running as the local user.
Mac GUI and native end-to-end resume acceptance are separate from callback tests.

## Runtime argument representation

The Runtime callback may carry `tool_args` as a JSON object string, while the MCP
transport carries a dictionary. The host strictly decodes the string once and
binds consent to the complete decoded object. It does not repair malformed JSON,
unwrap an arbitrary `args` envelope, or mutate the actual invocation. Transport
arguments must equal the approved object; changes are rejected.

Tools not declared in the bridge bypass attachment processing. A declared tool
with neither configured reference field follows ordinary transport, including
workspace-file tools; their own workspace permission checks still apply.
Malformed or partial references are rejected. Schema validity does not establish
resource ownership or version validity.

Diagnostics distinguish decode errors (`ATTACHMENT_ARGUMENTS_INVALID`), reference
format errors (`ATTACHMENT_REFERENCE_INVALID`, including configured field path),
resources outside the session (`ATTACHMENT_NOT_IN_SESSION`), and a changed version
of a registered session resource (`ATTACHMENT_VERSION_MISMATCH`). Consent and
provider errors remain separate. Stage logs contain only representation type,
stage, outcome and reference count, never paths, arguments, content or tokens.
