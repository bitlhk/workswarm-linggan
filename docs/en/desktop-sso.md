# Desktop Linggan SSO (version 1)

This opt-in integration requires Electron with its managed backend. Set
`JIUWENSWARM_SSO_ENABLED=1` before starting the application. Sign-in completes
before backend services start. Browser-only WebUI and FrontendOnly packages
are not supported.

| Environment variable | Default |
| --- | --- |
| `JIUWENSWARM_SSO_LOGIN_URL` | `https://www.linggan.top/` |
| `JIUWENSWARM_SSO_CHECK_URL` | `https://www.linggan.top/api/embed/auth-check` |
| `JIUWENSWARM_UAG_ORIGINS` | `https://gateway.linggan.top` |

Setting any of these configuration values also enables SSO. UAG origins are
comma-separated HTTPS origins with exact host and port matching. Paths,
wildcards and implicit subdomains are not allowed. An explicitly empty UAG
allowlist disables injection.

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

SSE, Streamable HTTP and MCP preflight requests receive
`X-UAG-USER-IDENTITY: <raw app_session_id value>` only at permitted destinations.
Existing Authorization headers remain intact. Redirected requests to other
origins lose the identity header. The random local bridge secret authenticates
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
