# RSI optimization status and results

## Optimize a single plugin

Open **RSI → Create task → Harness Optimization** and select one installed plugin under **Target plugin**. **Default Harness** preserves the existing baseline selection. An unavailable explicit selection fails without falling back to a different plugin.

1. Review the plugin version, skills, tools, and MCP dependencies. Use **Connect MCP** to authorize pending host-managed connectors. Bundled servers start during evaluation.
2. Use a test account and isolated data. Confirm repeated MCP calls, select the optimizer and tester models, and choose an evaluation dataset. Live calls may incur charges or change external data.
3. Check the plugin and dependencies in the task configuration. RSI edits prompts, skills, tools, and rails in a private copy. Baseline and candidate evaluations use the same MCP declarations. Connector credentials are resolved at runtime. Keep plaintext secrets out of the plugin directory because the package is copied.
4. When an improvement is published, you can install a separate RSI version. Installation preserves the original plugin and follows the existing active Harness switching behavior. External MCP server code is outside the optimization scope.

For example, sign in to the Linggan desktop app before evaluating Wealth Assistant. RSI uses the same gateway policy as chat. MCP requests to allowlisted HTTPS origins receive the current user, tenant, and agent headers as configured. Keep these headers out of the manifest and evaluation cases. Sign in again if the session expires. Start with a public product search and keep customer records out of the test.

When importing Python tools or rails for evaluation, RSI temporarily disables bytecode writes so the baseline stays unchanged. Plugins should keep their own runtime files outside the package directory. RSI still checks every file in the task copy on resume.

### Using host tools during evaluation

When a single-Harness task starts or resumes, RSI reads the host's search settings. Both baseline and candidate solvers in local cases can fetch webpages. They get `free_search` when a free search engine is enabled and `paid_search` when a provider key is configured. On Linggan desktop, Bocha uses the host UAG gateway and the current sign-in. **Repeated searches can incur charges in every evaluation round.** Use public search terms suitable for sharing with the provider. Start a new task after changing providers to measure a fresh baseline.

Solvers can read PDFs, Word documents, spreadsheets and PowerPoint files, inspect archives and compare files in the case workspace. RSI binds these tools at runtime and keeps existing plugin tools on name conflicts. Host implementations and search credentials stay outside the optimization copy. Container-only benchmarks do not receive these tools.

## Review progress and results

The iteration count in optimization details represents completed progress reported by the engine. A node for round N may appear before that round finishes. Local candidate attempts within a Harness round do not each advance the round count. An early discarded program candidate is also distinct from a completed evaluation.

Paper and Harness tasks display a pruning count when available. Explicit engine statistics take precedence; otherwise, the count comes from pruned tree nodes. Unknown counts are hidden. Rejected and pending nodes are excluded. Combination evaluations apply only to Harness tasks.

When a task completes, fails, terminates, or pauses, detail polling also updates the sidebar and stops the running indicator. The result summary uses the final snapshot so stale live progress cannot override it.

After an AgentServer restart, historical paper tasks can still show their saved token totals, progress, optimization tree, and best artifact. The token field shows `--` when the snapshot contains no usage record.

For failed tasks, click the icon beside the failure status to inspect the reason returned by the service. Node details also show rejection or pruning reasons. Historical tasks that only stored a generic reason cannot recover an unrecorded model error.
