# Attachment bridge: isolated feasibility experiment

This is **not an installed feature** and is not imported by Workswarm startup.
It does not change Gateway, openJiuwen, the desktop UI, plugin installation, or
the frozen Finance Core sources. Do not enable the HTTP test server in production.

## Proven locally

- Existing document normalization accepts two selected files from different
  directories, including identical names and Unicode names.
- Existing `VerifiedDownloadAssetOwner` seals snapshots and computes digests.
- Real MCP SDK stdio child processes read only the references granted to their
  host-injected identities. Cross-user/session/consumer requests are denied.
- Explicit revocation affects an already-running reader; another file is intact.
- A shared MCP child can use distinct host-supplied per-call `_meta` credentials
  without putting credentials in model-visible tool arguments.
- The frozen dev.9 `DocumentService.document_inspect` accepts bytes via a small
  external `BUSINESS_ATTACHMENT` adapter, produces an original asset, and rejects
  a fresh acquisition after revocation. No financial code changes were needed.
- The source document directories are never given to Core. Its existing
  constructor does require an authorized workspace even for attachments; the
  probe supplies a newly created empty, private test directory.

## Reproduce

Use the repository's Python environment with its declared dependencies, Node 22,
and an optional external frozen Finance Core checkout:

```bash
PYTHONPATH=. FINANCE_CORE_CHECKOUT=/absolute/path/to/frozen-core \
  python -m pytest -o addopts= \
  tests/unit_tests/agentserver/test_attachment_bridge_experiment.py \
  tests/unit_tests/gateway/test_document_attachments.py \
  tests/unit_tests/gateway/test_upload_storage.py \
  tests/unit_tests/agentserver/test_verified_download_assets.py -q
```

No external checkout means the Core-specific test is **SKIPPED**, not passed.
The tests require permission to bind an ephemeral loopback socket. They never
use production attachments, credentials, configuration, or storage. Endpoint
credentials are short-lived and injected by the driver, not requested from a model.

## Actual results

On 2026-11-28, Workswarm base `d53aa060547f3b3668aa3944da7be14a427ca106`:

- 17 experiment cases + 81 existing cases: **98 passed**, 14.70 s.
- Python 3.11.15, MCP SDK 1.30.0, openjiuwen 0.1.21,
  openjiuwen-agent-gateway 0.1.0, Node 22.23.1.
- External Core: `f3269ac93d2d11c098eadce6de8b098a03cd8f84` (dev.9).
- The restricted execution sandbox denied socket creation. Tests were explicitly
  rerun with local-network execution permission, not with disabled application
  authorization checks.
- Intermediate failures: expiry-test clock overflow; Core workspace initialization
  missing; test directory creation mode incompatible with Core's private-storage
  check. Fixes were limited to the test harness; Core checks were not relaxed.

## Not proven / not implemented

- Actual Mac GUI file selection, new-session upload dispatch, and native consent
  remain **NOT_RUN**. Testing `media_items` normalization is not UI validation.
- User/session/MCP identities are supplied by the trusted test driver. They are
  not obtained from an installed application's identity or plugin registry.
- Workswarm's shared Runner transport is not wired to the SDK per-call metadata
  API. Calling `ClientSession.call_tool(meta=...)` proves SDK support, not Runner
  integration. Environment credentials are appropriate only to dedicated channels.
- No automatic file authorization, session-close hooks, plugin-uninstall hooks,
  distributed-worker routing, Mac packaging, or installation/update test.
- Two read-only test MCP instances and Core's real service API were exercised;
  this is not two installed plugins or a real model business task.
- No new public host protocol or Core contract is being declared stable.

## Security and deployment limits

The bridge is a loopback-only, in-process test transport, not a new remote file
service or IAM. It has no HTTP registration/grant endpoint or directory-listing
API. Reads require a host-created capability for exact resource IDs. Revocation
and reads use a lock; a chunk already returned cannot be retracted. Already
imported Core assets are not deleted or retroactively revoked by this experiment.

The test server uses a bounded in-memory authorization table and 256-entry audit
buffer. It is not durable authorization or production audit storage. It has no
production concurrency/backpressure policy. The reused source-copy routine has
no during-copy byte cap for concurrently growing inputs; before/after limits
are insufficient to certify hard resource bounds. Parent-directory race and
untrusted same-OS-process isolation also need review. These are reasons not to
promote this server directly into startup code.

Before a functional PR: wire trusted desktop/upload events, exact installed MCP
identity and consent, per-call channel binding, expiry/revocation/session lifecycle,
and existing bounded read/storage mechanisms. Retain the original chat upload UI.
Do not repair these gaps by watching arbitrary paths, trusting model identity
fields, modifying site-packages, or opening whole source directories.

PR target is `EagleZhou/jiuwenswarm:feat/npm-plugin-import`, not upstream develop.
Current delivery is a local experiment only; no PR or production-ready feature
claim is justified by these 98 tests alone.
