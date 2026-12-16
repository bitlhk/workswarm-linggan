# Desktop Linggan SSO (version 1)

Linggan Square cards prefer the package display name, falling back to the package name without its `@scope/` prefix. The category tabs are All, Course Baseline, Course Development, and Other, with Course Baseline selected by default. Packages without a known course label appear under Other. Search also matches display names.

Cards show the author below the version tags and above the description, on a separate line as `Author: authorName-authorAccountId` instead of an `@scope` tag. Missing names fall back to the account ID, and the line is omitted when both fields are absent. Version tags remain available.

The Linggan plugin creator keeps the user's create/update intent. Updates to the current author's plugin use the original package; another author's or a read-only built-in plugin is copied before editing. Author name and ID come from the current Linggan login. Copies start at version 1.0.0 and are not enabled by default. Validation and local registration precede session selection; publication remains a separate upload workflow. The additional author-name bridge field takes effect after a full desktop restart.

SSO defaults to on in the full Electron desktop build. Linggan sign-in completes
before the backend starts. Set `JIUWENSWARM_SSO_ENABLED=0` to switch it off.
The frontend development server does not enable SSO by default. Browser-only
WebUI and FrontendOnly builds do not support desktop SSO.

On macOS, the existing `bash scripts/build-macos.sh` command delegates to the existing Electron builder for Linggan SSO, preserving product and artifact naming configuration. Set `JIUWENSWARM_MACOS_LEGACY_PYWEBVIEW=1` only to use the original pywebview flow without desktop SSO.

| Environment variable | Full desktop default |
| --- | --- |
| `JIUWENSWARM_SSO_ENABLED` | `1` |
| `JIUWENSWARM_SSO_LOGIN_URL` | `https://www.linggan.top/login` |
| `JIUWENSWARM_SSO_CHECK_URL` | `https://www.linggan.top/api/embed/auth-check` |
| `JIUWENSWARM_UAG_ORIGINS` | `https://gateway.linggan.top` |
| `JIUWENSWARM_UAG_AUDIT_ORIGIN` | `https://gateway.linggan.top` |
| `JIUWENSWARM_UAG_AUDIT_TENANT` | `linggan` |
| `JIUWENSWARM_UAG_AGENT_ID` | `WorkSwarm-Finance` |

Each Linggan Square catalog page retrieves the current credential from the desktop sign-in bridge and sends it in `X-UAG-USER-IDENTITY`, only to `https://registry.linggan.top/platform-catalog/api/packages`. An expired credential fails catalog loading and requires signing in again. With desktop SSO disabled or unconfigured, anonymous access remains available. npm package downloads do not carry this header, and catalog requests do not follow redirects.

The MCP and custom-tool identity allowlist accepts exact, comma-separated HTTPS origins. An empty
allowlist disables injection for those requests without affecting the fixed Linggan catalog endpoint above. Audit settings do not toggle SSO or determine
whether a business request can be sent. Set the audit origin to an empty value
to hide the audit entry. When configuring a different audit gateway, include
its exact origin in the identity allowlist.

The right sidebar contains the built-in Gateway audit panel. It updates with
WorkSwarm and queries UAG for the current conversation's receipts after
sign-in. Older bundled Viewer files are backed up on desktop startup. A
manually installed copy remains available to uninstall from Extensions.

Successful calls use compact cards. Source authorization denials, gateway policy
denials and other failures show their actual reason and time, with identifiers
and the original reason code available in the call details. Switching a
conversation does not display receipts from the previous conversation.

An isolated, memory-only Electron session holds the `app_session_id` cookie.
The sign-in window uses the WorkSwarm icon and the title “登录灵感 · WorkSwarm”.

Once a sign-in cookie is available, a local verification screen replaces the Linggan page.
The desktop app also checks saved sessions online at startup. It retries network failures
for up to 15 seconds. Time spent entering credentials or a verification code does not count
toward this limit. If verification fails, check your network or proxy settings. Select
“重新验证” to retry with the same credentials or “重新登录” to clear them and sign in again.
If the issuer rejects the credentials, sign in again.

Closing the sign-in window at startup or selecting “退出应用” exits the app normally.
Closing it during account sign-in from the workbench keeps the workbench open.
In packaged builds, look for `[linggan-sso]` in `logs/electron-main.log` under the data
directory for error categories or HTTP status codes.

With desktop SSO enabled, the Linggan account control at the bottom of the left
navigation provides sign-in and sign-out actions. With the official Linggan
login and validation origins, Electron loads the display name and account ID from the same profile query after
sign-in. Available IDs appear below the name, with the full value in the hover title and accessible label. The control falls back to “Linggan account”, omits missing IDs, and clears the name and ID on sign-out.
Every credential retrieval requires a 204 response from the fixed issuer
validation URL; validation redirects are rejected. The main process saves an OS-encrypted session cache, never a password, under `linggan-sso` in Electron userData. On restart, a valid cached session is verified online before proceeding without a login window. The cache lasts at most seven days, bounded by the original cookie expiry and server revocation. Normal exit retains the cache; sign-out and explicit sign-in clear it. If OS encryption is unavailable (including Linux basic_text), interactive sign-in remains required. The account menu supports sign-in and sign-out. Invalid credentials
block subsequent UAG requests until the user signs in again.

On Windows, the Linggan desktop app stores the login cache in `%APPDATA%\WorkSwarm-Linggan\linggan-sso`. Sign in again the first time you switch to the new profile. The app leaves the cache under the old Chinese directory name untouched.

For traced user turns in the desktop app, Agent and Team trace roots include
the `id` returned by the official Linggan `auth.me` endpoint as a string in
`user.id`. This value is read from an authenticated loopback endpoint and
cleared on sign-out or account switch. Model, tool and reply-copy child spans
inherit the trace ID and carry no account attribute. When tracing is disabled or
the account profile is unavailable, the feature does not emit an account ID.

SSE, Streamable HTTP, MCP preflight requests, and custom tools using the
shared client send `X-UAG-USER-IDENTITY`, `X-UAG-TENANT-ID`, and `X-UAG-AGENT-ID` to allowed UAG
origins. The identity header contains the raw `app_session_id` value. The tenant
header contains the valid organization code from `JIUWENSWARM_UAG_AUDIT_TENANT`,
which defaults to `linggan` in the full desktop app. Existing Authorization headers
remain intact. `X-UAG-AGENT-ID` defaults to `WorkSwarm-Finance`. Set
`JIUWENSWARM_UAG_AGENT_ID` in the backend environment or its loaded `.env` and restart
the desktop app to override it. Unset or empty values use the default; custom values
allow up to 128 printable ASCII characters. Each send reads the current configuration,
overriding stale tool-supplied values. Redirects to other origins lose all three headers. Audit reads send the
same tenant code and retain `tenantId` in the JSON body. The random local bridge secret authenticates
process-to-process communication; it is not a new UAG business token.

The semantic gateway's `X-SR-Agent-Name` and the AgentOps request root's `gen_ai.agent.name`
share this workbench ID. Gateway usage from the main agent and its subagents is grouped under
one name. Internal spans retain their own names. Gateway requests carry the workbench name even
when tracing is disabled. Before overriding the ID, check that the AgentOps task evaluator and
gateway correlation rules accept the new name so that completion rates include these tasks.

Custom Python tools must explicitly use
`jiuwenswarm.common.uag_identity.create_uag_http_client()` as an async context
manager. Other HTTP libraries and external scripts do not receive automatic
injection. See the [Python example](../zh/desktop-sso.md).

Credentials are not placed in renderer storage or model tool arguments. The
backend briefly holds credentials when sending requests. Local processes and
custom tools under the desktop account are trusted; this is not isolation from
malicious local code. UAG must validate credentials and permissions itself,
including expiry and revocation of established streams. No UAG implementation
is included here.

Mocked login, real loopback bridge HTTP, destination checks and regression tests
pass. Real account login, production UAG and graphical desktop behavior across
platforms still require verification. No virtual desktop has been installed.


## Team workbench access to UAG

The special edition uses `X-UAG-AGENT-ID: WorkSwarm-Finance` and
`X-UAG-TENANT-ID: linggan`. Preserve the ID exactly, including case. Business
calls and audit queries share the upstream `configured_uag_agent_id()` function
and its `JIUWENSWARM_UAG_AGENT_ID` override. Every employee still signs in with
their own Linggan identity; the ID header does not grant permission by itself.

The sidebar associates `X-UAG-Call-Id` from a trusted gateway response with the
active tool call's conversation. It contains no business route list. HTTPS host
and port must exactly match `JIUWENSWARM_UAG_ORIGINS`; separate tool and audit
origins must both be explicitly trusted. Queries use `/v1/audit/receipts` on the
configured audit origin. UAG verifies the current employee, workbench and call
IDs. HTTP tools use their active conversation context; Streamable HTTP records
only `tools/call`, excluding initialization, discovery and event streams.

The local database is partitioned by audit endpoint, tenant and workbench, with
separate conversations inside each partition. This does not provide complete
local isolation when switching employees; that must be addressed together with
chat history, attachments and runtime state. During development, changed
partition settings create a new database without migrating old caches.
The local database stores only conversation-to-call-ID associations and no longer
removes them after 30 minutes. UAG still decides whether historical receipts are
visible under current audit permissions and server-side evidence retention.
Associations already deleted by older versions cannot be recovered automatically.

Receipts remain isolated by tenant, workbench and conversation. UAG checks the
employee's current membership and audit permission and rejects missing workbench
headers. Verify resource bindings and membership for `linggan/WorkSwarm-Finance`
before deployment; never alias or copy grants from an older workbench by name.

While startup configuration is loading, the navigation and a workspace skeleton remain visible behind a translucent waiting layer. The background cannot be operated and business pages remain unmounted until initialization succeeds, then the actual page appears automatically.

Disabled external messaging channels, including Feishu, DingTalk and WeCom, do not load or prefetch their SDKs. Their SDKs load only when the corresponding channel is enabled. Plugins, connectors and MCP remain available.

New Linggan configurations enable trajectory diagnosis and RSI by default. Reverse engineering stays off. Trajectory diagnosis records sessions locally with a default retention period of seven days. You can turn off diagnosis and RSI independently in the experimental settings. Upgrades keep both saved switches, including off values written by earlier releases.

## MCP session expiry

Session recovery defaults to enabled for Streamable HTTP servers in
`JIUWENSWARM_UAG_ORIGINS`. Set the boolean `recover_expired_session: false` on an
individual `mcp.servers` entry to disable it. No tool names or lease duration are
required. The call's `timeout_s` covers waiting, reconnecting and retrying.

The gateway must reject the request before dispatch with HTTP 404,
`MCP_SESSION_EXPIRED`, `forwarded: false` and matching call IDs in the response
header and body. The desktop checks the session, request and user credential
before retrying once. Authentication failures, permission denials, ordinary 404s,
lost responses and legacy `MCP_SESSION_INVALID` do not trigger a replay.
Check the saved record before resubmitting an operation with an unknown outcome.

On exit, the backend closes registered MCP clients concurrently. HTTP/SSE
disconnect passes a default 2.5-second teardown budget to the SDK, and Streamable
HTTP session-termination DELETE waits at most 1.5 seconds. Cancelling disconnect
also stops the SDK connection owner. These cleanup limits are separate from the
existing per-call deadlines and verified-expiry recovery rules.

## Linggan configuration and telemetry on 0.2.10

Linggan settings live in `jiuwenswarm/resources/editions/linggan.yaml`. The shared upstream template stays unchanged. The `defaults` section supplies values for new configurations and missing settings. Other fields, including remote trace export settings, follow the release configuration on every startup. Non-Linggan builds and AgentOS deployments skip this file.

When no paid search key is configured and both DuckDuckGo and Bing are off, Linggan no longer prompts the agent to use the browser as a fallback for general searches. You can still ask the agent to open a page, interact with it, or search a specific site.

Once you enter a Bocha API key in the agent's web search settings, Linggan sends the query and the key to `https://gateway.linggan.top/v1/search/bocha`. Requests keep `Authorization: Bearer <Bocha API key>` and include UAG headers for the signed-in user, tenant and agent. Changing or clearing the key uses the existing settings reload mechanism.

Bocha requires a valid desktop sign-in, a trusted gateway origin and a configured tenant. Linggan ignores `BOCHA_API_URL` and never retries Bocha directly if the gateway request fails. Automatic provider selection may still try other configured search engines. They receive no UAG identity headers from the Bocha request.

If a Bocha request fails, search for `Bocha UAG failed` in `agent/.logs/agent_server.log` under the data directory. The log includes the endpoint, status, elapsed time, a redacted error summary and any available gateway call or trace ID. The chat still shows a short error.

Trace export, runtime plugin/connector versions and tool ownership remain available. Copy feedback also remains enabled by default: it associates identifiers with the original answer trace without sending copied text. With split Gateway configuration, feedback reads the conversation's effective telemetry settings. Set `observability.record_answer_copies: false` in user configuration to disable copy feedback.

The backend vendor catalog supplies Semantic Gateway under Other, retaining `Auto-sr` and the default endpoint; users enter an API key and choose a context window. Desktop declaration and service-readiness retries share a 30-second budget and stop when the connection context changes. Frozen macOS backends initialize native TLS before application startup and fail on invalid certificate settings.

Swarm identifies the calling application on signed-in requests to the fixed Semantic Gateway. When available, it includes the calling agent's name and ID, the Turn ID and the existing model call's trace context. This adds no model calls. Missing telemetry does not block conversations. Redirects outside the gateway remove these fields.

For models using the fixed Semantic Gateway HTTPS endpoint, reading or saving configuration defaults a missing `verify_ssl` to `false`, aligning the connection test with conversations. Explicit values are preserved. This temporary setting retains HTTPS encryption but skips server certificate identity verification. Set `verify_ssl: true` explicitly after fixing certificate trust. Other model endpoints, Linggan sign-in and MCP are unaffected.

## Bundled workbench integration

The Linggan edition provides its account entry and gateway audit panel through the bundled native application extension `linggan-workbench`. It ships with desktop builds, has no entry or user-plugin toggle in My Extensions, and mounts its UI after the backend declares it available. Electron login, credential caching, and model, tool, and Trace runtime initialization retain their respective process boundaries.

When you create or upload a plugin in chat, a source installation uses the Python interpreter that started the service. The desktop app uses its bundled backend. You don’t need to specify an interpreter in chat or install another copy of Python. Plugin validation writes logs only under `.logs/plugin-creator/` in the current session workspace. If the workspace is unavailable, validation skips file logging. Upgrades preserve existing logs and user edits to Skills.

Use UTF-8 without a byte order mark (BOM) for the plugin manifest, README, Skills, scripts and common text configuration files. During preparation and editing, the creator converts recognized GBK, GB2312, BOM-marked UTF-8 and BOM-marked UTF-16 text to UTF-8 without a BOM and lists the converted files. When editing someone else's plugin, it only converts the copy. Binary assets such as images stay unchanged.

The encoding check preserves control characters in scripts except for null characters (NUL). If the check reports a NUL, verify the encoding and contents of the named file.

Preview and publication check the encoding without converting source files. If the check fails, ask in chat to repair the plugin's encoding and validate it again. When the encoding is unclear, consult the author or a backup. Conversion cannot recover characters already replaced with question marks.

Plugin creation and upload are sibling capabilities under `workswarm-builtin`: use `plugin-creator` to create/edit and `plugin-uploader` to publish to Linggan Square. An explicit upload request needs no second confirmation. The current desktop credential is automatically exchanged at `/registry-access/exchange` for a temporary grant scoped to the target package, then an npm token after validating account, scope and expiry. No extra login or authorization link is required. New packages use `@lg-accountID/plugin-ID`; versions are neither overwritten nor automatically bumped. Each upload owns a temporary npm configuration deleted on completion, failure or cancellation, without changing the user's existing npmrc. Only an expired desktop Linggan sign-in requires logging in again.

Creation, copying, editing and upload share the same plugin checks. Validation resolves MCP declarations offline and checks service names against bound tools. For upload only, run `validate_plugin.py <package-dir> --for-upload`. On PASS, preview without registering or bumping the version again. Preview and publication recheck the archive. Stop on FAIL or PARTIAL and preserve all capabilities. Verify connectivity, authorization and tool discovery at runtime.

The hot-load check loads the plugin, verifies tool bindings and unloads the plugin without calling any tool's `invoke` method. Test tool behavior and return values separately. Module imports, tool constructors and Rail callbacks still run.

For stdio services, specify a top-level `command`. Validation checks launch fields at both the top level and inside `params`. Values in `params` take precedence. Use nonblank strings for `command` and `cwd`, an array of strings for `args`, and an object with string keys and values for `env`. Both `params.env` and `params.cwd` also accept `null`. Explicit keys must be unique within each mapping in a referenced JSON or YAML file, including each source mapping in a YAML `<<` merge. You can still override inherited defaults explicitly.
You can say “Publish this plugin to Course Baseline” or specify one or more catalog label IDs. Both new publications and updates submit only the labels you specify. If you omit labels, new packages default to Course Development and updates retain existing labels and include Course Development.

Use the same `--label` arguments for preview and publication, such as `--label course-baseline` or `--label course-development`. Repeat the option for multiple IDs. The uploader sends the labels in the `catalogLabels` array in the npm package's `package.json`. Linggan Square decides whether to accept them. After publication, WorkSwarm only reads the catalog entry for that package and version. If the catalog has yet to confirm the labels, refresh it later. WorkSwarm never assigns labels separately, retries with the default label, or republishes the package to change labels.

## Equipment version records

Loaded plugin and bound connector names and package versions are recorded in Trace, local `history.jsonl` `runtime.equipment` events, and the single agent's `metadata.json.session_equipment`. Local capture does not require remote Trace export. Team members keep separate inventories without replacing the parent session's equipment selection. Custom MCP connections without package versions are explicitly `unknown`.

Versions are pinned at load/binding time; disk updates do not rewrite running instances or old history. Unchanged equipment reuses its snapshot. This internal runtime capability ships with the application and requires no additional user plugin; it is not listed under My Extensions and does not include centralized RSI.

## Gateway parameter changes

Set `JIUWENSWARM_UAG_PARAMETER_AUDIT` before launching the desktop app and restart after changes. This setting affects local receipt display only. Gateway permissions, policy enforcement and mandatory audit remain active.

| Setting | Conversation audit panel |
|---|---|
| `status` (default) | Compact badges. New records omit field names, revisions and counts |
| `details` | Opt in to field actions and available counts for diagnostics |
| `off` | Gateway outcome only |

Request-only edits count as “Released” (green). In details mode, expand the card to inspect edits. Masking or partial removal shows “Security filter” (amber), even when one list was cleared but another still contains items.

Only list counts determine whether any candidates remain. “All filtered” (red) requires at least one original candidate and no remaining items across all reported lists, even if the gateway also removed a field such as a private note. Lists that were all empty to begin with show “No matches” (gray). Denials and failures retain their own states. The summary counts each card once.

![Gateway audit badges](../images/uag-parameter-changes.png)

Trusted gateways provide `X-UAG-Parameter-Changes`. The client correlates conversation and call IDs and retains only validated field names, actions and optional numeric metadata, never parameter values. A legacy `X-UAG-Source-Filter` header describes output counts only. Legacy `JIUWENSWARM_UAG_FILTER_AUDIT=counts` maps to details. Reducing visibility does not delete historical records.
