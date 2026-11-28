---
id: F_20261128_1901_attachment_bridge_experiment
title: Workswarm MCP attachment bridge feasibility experiment
type: feature
author: Employee Agent Bot
author_email: employee-agent@example.local
designs: []
design_note: User approved local validation before a functional PR; this implementation is limited to feasibility and product wiring remains unfinished.
modules:
  - scripts/experiments/attachment_bridge
  - tests/unit_tests/agentserver
files:
  - scripts/experiments/attachment_bridge/bridge.py
  - scripts/experiments/attachment_bridge/reader_mcp.py
  - scripts/experiments/attachment_bridge/core_probe.mjs
  - scripts/experiments/attachment_bridge/README.md
  - tests/unit_tests/agentserver/test_attachment_bridge_experiment.py
  - .github/workflows/macos-test.yml
---

## Scope and decision

Base: `d53aa060547f3b3668aa3944da7be14a427ca106`, branch
`fix/mcp-file-bridge-hooks`, PR target `feat/npm-plugin-import`.
Reuse attachment normalization and `VerifiedDownloadAssetOwner`; do not change
Gateway or frozen Core. Only synthetic files are used. The transport remains an
unregistered experiment, not an application service or new permission authority.

The experiment refines the earlier claim that a Gateway callback repair was
mandatory: file acquisition and MCP transport can be tested without that callback.
It does not prove automatic UI authorization or complete the product feature.

## Implementation and evidence

The experiment README is the single detailed result and limitation record.
Final command covers four files, 98 cases (17 new + 81 historical), all passed in
14.70 s on Linux. Real MCP SDK child processes were used. A shared child received
separate per-call metadata; its public tool schema excludes credentials.
Core's real document service imported the exact CSV bytes through an external
adapter and rejected new acquisition after revocation. It needed an empty private
workspace for existing eager initialization, not access to the source directory.

Intermediate failed attempts are not counted as passing tests. No checks were
disabled to fix the harness. The sandbox's socket restriction required explicit
local-network execution approval.

## Review and exit boundary

Source review found that static MCP servers can be shared through runtime kernel
leases; a single session's token must not become global authority for all calls.
The SDK metadata mechanism is tested, but the application Runner path is NOT_RUN.
The test transport is not production hardened (growth-during-copy, concurrency,
durable audit, parent path races, UI consent and lifecycle remain open).

No production source, dependency pin, Gateway package, Finance Core source, or
Registry tag changed. Mac GUI, plugin installation, trusted identity extraction,
automatic first-message upload and real Agent behavior remain NOT_RUN.
GitCode authentication was unavailable; no remote PR created. This is a local
feasibility handoff, not approval to merge an enabled file-authority service.

## Private Mac build preparation

The user authorized a private GitHub testing repository and confirmed Apple
Silicon. A fresh GitCode fetch still points to the same base above. The manual
macOS workflow reuses `scripts/build-macos.sh`, records the commit, platform,
dependency lock and SHA-256, and uploads seven-day test artifacts only. It does
not publish a release. Only changes to the workflow file on the test branch
also trigger an arm64 build; ordinary source pushes do not. Documentation-only LFS
videos are not downloaded. Builds use ad-hoc signing without notarization.

Private repository: `https://github.com/bitlhk/workswarm-mac-test`.
Creating a build workflow does not register the experiment with chat uploads or
the MCP Runner. That integration and Mac user acceptance remain outstanding.
Do not submit the colleague PR until the user approves the actual Mac test.

The latest local repeat passed all 98 tests in 14.56 s. The private repository
received the source and workflow, but Actions reports no registered workflows
or runs and manual dispatch returns 404. Repository Actions permission is
enabled. Mac compilation and DMG delivery remain BLOCKED pending resolution;
there is no successful Mac build receipt. The user was asked to check the
repository Actions page for account-level verification or billing prompts.

Later status: the user enabled Actions and baseline build 46145796581 succeeded
at b8cf0d2a9. The newer host integration is tracked separately in
F_20261128_2300_mcp_attachment_host. Its code push must not start another build:
the user is waiting for the colleague to repair the customized Mac build script.
