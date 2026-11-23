# Native plugin runtime

## Plugin Marketplace and My Plugins

Plugin Marketplace provides installation actions. My Extensions → Plugins lists only installed plugins and offers Use
on each card. If an installed plugin's MCP dependencies are not ready, open its details to connect them. Details opened
from My Extensions do not offer Install. Local creation drafts and incomplete installations are excluded from My Plugins;
their files remain available. The current UI does not provide recovery or cleanup actions for uninstalled local drafts.

## Runtime declaration

Ordinary zero-argument Rails retain their existing loading path. Plugins needing host services declare metadata.plugin_runtime with contract_version=1, profiles=["code"] and/or ["work"], role_scope="main", requires, capabilities and optional direct_tools.

Available services are main_model (model/name pair), trajectory (shared processor with a per-mount lease), agent_data_workspace (absolute data-root Path) and embedding_factory (provider construction). Call runtime.require(name); undeclared or unavailable services fail explicitly. New plugins using these services need only a ZIP, not another host manager. New fundamental services still require host support.

Capabilities are package-defined exclusive names; conflicting target plugins are rejected before acquisition. Multiple independent plugins may coexist. direct_tools marks existing tools DIRECT and does not create missing tools. Team, child-agent and external-Harness runtimes are not supported.

The optional synchronous prepare_plugin_context(runtime) validates business configuration and returns a dict of effective options before any old binding is detached. It may read data needed for validation but must not start background work or write business data. runtime.package_config is config.yaml; runtime.options initially contains host plugins[manifest.id]; runtime.host_config contains the host snapshot. These mappings are read-only.

The file Rail's from_plugin_context factory obtains context.extras["plugin_runtime"], constructs its own configuration and instance, and calls runtime.register_resource(rail) before returning. That registration enables cleanup when init fails before a complete load record exists. Plugins own their algorithms, configuration schema, storage validation and asynchronous aclose(*, timeout, grace_timeout).

The trajectory service becomes available only after lease acquisition: request it in from_plugin_context, never in prepare_plugin_context. Other declared services may be used during preflight.

The host manages per-plugin bindings, service leases, package snapshots, fresh-turn changes, rollback and asynchronous drain. Default closing budgets are 10 seconds plus 5 seconds grace. Pending closers are retained, never cancelled to pretend a thread stopped. Deselect failures restore the previous binding after drain; session disposal releases it. Rollback does not undo arbitrary ordinary-plugin Python side effects or business-file writes.

TTSE 2.0.0 uses this generic contract. Its ZIP owns option validation, legacy configuration compatibility, bank validation, TTSEConfig, induction policy and Rail construction. Upgrade the host and ZIP together; legacy coding_runtime declarations from TTSE 1.x are rejected. Core still supplies synchronous file Rail factories, partial-binding cleanup and the TTSE algorithms/close implementation; this host refactor adds no core API.

## Forwarding the signed-in user's identity from custom tools

Python custom tools running inside the desktop-managed backend can use
`jiuwenswarm.common.uag_identity.create_uag_http_client` to call UAG with the
current desktop user's login credential. Tools do not need a token argument
or direct cookie access.

This is credential forwarding, not a user-profile API. There is currently no
public `get_current_user()` or `runtime.require("user_identity")` service. Do not
add `user_identity` to manifest `requires`. To obtain a user ID, name or roles,
call a business endpoint that exposes identity verified by UAG. The cookie is
not a user ID; decoding it locally does not establish a trusted identity.

### Prerequisites

- The host includes desktop SSO, `JIUWENSWARM_SSO_ENABLED=1` is enabled, and the
  user has signed in to Linggan.
- The tool runs in the Electron-managed Python backend with access to the host's
  credential bridge. Importing the helper in browser-only WebUI, a standalone
  script, a sandbox or a remote MCP server does not grant desktop login state.
- UAG implements credential verification and business authorization. The default
  permitted origin is `https://gateway.linggan.top`. Other origins require host
  configuration through `JIUWENSWARM_UAG_ORIGINS`; the model or tool arguments
  must not control this allowlist.

### Tool function example

Use this async request function inside your existing tool implementation and
retain the plugin's usual tool registration. `/your-api` is a placeholder;
replace it with a real business endpoint registered on UAG.

```python
import httpx

from jiuwenswarm.common.uag_identity import create_uag_http_client


async def query_my_business_data() -> dict:
    async with create_uag_http_client(timeout=httpx.Timeout(30.0)) as client:
        response = await client.get("https://gateway.linggan.top/your-api")
        response.raise_for_status()
        return response.json()
```

This example assumes a JSON object response. Select fields according to the
business response contract before returning data to the model. Never return
credentials, request headers or complete HTTP request objects. Do not add a
token to the tool argument schema, call the internal `_credential()` function,
or cache identity headers.

Before each actual send, the client retrieves the credential and adds
`X-UAG-USER-IDENTITY: <raw app_session_id value>` for permitted destinations,
without a `Bearer` prefix. Existing Authorization remains intact. UAG verifies
the credential, and business services use verified identity to enforce access.

### Destination checks and failures

| Situation | Behavior and tool handling |
| --- | --- |
| Exact allowed HTTPS host and port | Credential injected; default is only `gateway.linggan.top:443` |
| Other hosts, subdomains, HTTP or ports | No automatic identity forwarding; requests can still be sent, so this is not a general outbound firewall |
| Empty allowlist or SSO disabled | No automatic injection; request success alone does not prove authentication |
| Injection enabled but login missing, signed out, verification failed or bridge unavailable | `RuntimeError` before the business request is sent; ask the user to check desktop login and sign in again if needed |
| UAG responds with 401 / 403 | The example's `raise_for_status()` raises `httpx.HTTPStatusError`; distinguish authentication failure from insufficient permissions and avoid endless retries |
| Network or timeout failure | Handle `httpx.RequestError`; do not report this as missing account permissions |
| Redirect | Disabled by default; if explicitly enabled, every hop is checked and non-permitted destinations lose the identity header |

The host automatically integrates MCP HTTP/SSE clients. Custom tools must use
the helper explicitly; ordinary `requests`, `httpx.AsyncClient` and JavaScript
`fetch` do not automatically receive identity headers.

See [Desktop Linggan SSO](desktop-sso.md) for configuration, session lifecycle
and current verification limitations.
