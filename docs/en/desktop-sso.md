# Desktop Linggan SSO (version 1)

SSO defaults to on in the full Electron desktop build. Linggan sign-in completes
before the backend starts. Set `JIUWENSWARM_SSO_ENABLED=0` to switch it off.
The frontend development server does not enable SSO by default. Browser-only
WebUI and FrontendOnly builds do not support desktop SSO.

| Environment variable | Full desktop default |
| --- | --- |
| `JIUWENSWARM_SSO_ENABLED` | `1` |
| `JIUWENSWARM_SSO_LOGIN_URL` | `https://www.linggan.top/login` |
| `JIUWENSWARM_SSO_CHECK_URL` | `https://www.linggan.top/api/embed/auth-check` |
| `JIUWENSWARM_UAG_ORIGINS` | `https://gateway.linggan.top` |
| `JIUWENSWARM_UAG_AUDIT_ORIGIN` | `https://gateway.linggan.top` |
| `JIUWENSWARM_UAG_AUDIT_TENANT` | `linggan` |

The identity allowlist accepts exact, comma-separated HTTPS origins. An empty
allowlist disables injection. Audit settings do not toggle SSO or determine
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
With desktop SSO enabled, the Linggan account control at the bottom of the left
navigation provides sign-in and sign-out actions. With the official Linggan
login and validation origins, Electron tries to load the display name after
sign-in. The control falls back to “Linggan account” and clears the name on sign-out.
Every credential retrieval requires a 204 response from the fixed issuer
validation URL; validation redirects are rejected. Restarting requires a new
login. The account menu supports sign-in and sign-out. Invalid credentials
block subsequent UAG requests until the user signs in again.

For traced user turns in the desktop app, Agent and Team trace roots include
the `id` returned by the official Linggan `auth.me` endpoint as a string in
`user.id`. This value is read from an authenticated loopback endpoint and
cleared on sign-out or account switch. Model, tool and reply-copy child spans
inherit the trace ID and carry no account attribute. When tracing is disabled or
the account profile is unavailable, the feature does not emit an account ID.

SSE, Streamable HTTP, MCP preflight requests, and custom tools using the
shared client send `X-UAG-USER-IDENTITY` and `X-UAG-TENANT-ID` to allowed UAG
origins. The identity header contains the raw `app_session_id` value. The tenant
header contains the valid organization code from `JIUWENSWARM_UAG_AUDIT_TENANT`,
which defaults to `linggan` in the full desktop app. Existing Authorization headers
remain intact. Redirects to other origins lose both headers. Audit reads send the
same tenant code and retain `tenantId` in the JSON body. The random local bridge secret authenticates
process-to-process communication; it is not a new UAG business token.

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

Register a team's entire WorkSwarm workbench as one UAG Agent. All plugins in
that workbench share its ID. Members still sign in with their own accounts.

At launch, set `JIUWENSWARM_UAG_AGENT_ID` and `JIUWENSWARM_UAG_AGENT_ROUTES`.
The latter is a JSON array of exact, published HTTPS endpoints on trusted UAG
origins. The host adds `X-UAG-AGENT-ID` to those endpoints and to batch receipt
queries at the configured audit origin. The gateway returns only the
employee's authorized receipts for that workbench. WorkSwarm submits only the
call IDs it has collected for the current conversation. UAG rejects audit
queries without a workbench ID. Tool requests preserve upstream credentials.
Publish the matching UAG routes before enabling the settings.
