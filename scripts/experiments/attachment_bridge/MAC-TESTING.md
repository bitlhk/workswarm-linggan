# Private macOS build

Repository: https://github.com/bitlhk/workswarm-mac-test (private).
Branch: `test/mcp-file-bridge`.
Upstream: `EagleZhou/jiuwenswarm`, `feat/npm-plugin-import`.

Run the `macOS private test package` workflow manually with `arm64` for Apple
Silicon or `x86_64` for Intel. The workflow uses the upstream macOS build script.
Download the run's artifact within seven days. It includes the DMG, source
commit, build platform, dependency lock, tool versions and SHA-256 checksums.
Private GitHub Actions macOS usage may incur charges.

This is a packaging trial, not a completed attachment-authorization feature.
The experiment is not imported by application startup. Do not use this build
to claim that chat uploads have been authorized for installed MCP plugins.

The test build uses ad-hoc signing, not Apple Developer ID or notarization.
Do not disable Gatekeeper globally. The application still uses the upstream
application name and data configuration. Test in a separate macOS user account
to avoid replacing the regular app or sharing its application data. Do not
overwrite an existing installation to test this preliminary package.

Before a functional acceptance package: finish trusted upload-event wiring,
plugin authorization, per-call context and revocation/lifecycle handling; test
both first-message attachments and uploads into an existing conversation.
Only submit the colleague PR after the user approves Mac functional testing.
