# WorkSwarm 0.2.9 · Linggan 0.0.2

This update improves desktop sign-in, release discovery, MCP session recovery, and packaged runtime compatibility over Linggan 0.0.1.

## Features and improvements

- Securely retain the local Linggan sign-in state and validate restored credentials at startup.
- Show the Linggan account ID in the sidebar.
- Use the Linggan release channel consistently, distinguish upstream and edition versions, and direct users to GitCode sign-in for restricted downloads.

## Fixes

- Correct stale installed-version display and gateway handlers using the upstream update source.
- Recover verified expired CRM/MCP sessions within the original call deadline.
- Bound MCP recovery, cancellation, and desktop connection shutdown.
- Fix macOS TLS trust, native editing menus, and shell working directories.
- Preserve frozen Python runtime paths, module dispatch, and executable entry semantics.

## Downloads

- Windows x64 installer: `WorkSwarm-0.2.9-linggan-0.0.2-windows-x64.exe`
- Windows x64 portable: `WorkSwarm-0.2.9-linggan-0.0.2-windows-x64-portable.zip`
- macOS Apple Silicon: `WorkSwarm-0.2.9-linggan-0.0.2-macos-arm64.dmg`

Download from [GitCode Releases](https://gitcode.com/hw_finance_cicd/WorkSwarm-linggan/releases).
Verify files using `SHA256SUMS.txt`; see `release-manifest.json` for source commit, sizes, and digests.

These remain test packages: Windows is unsigned; macOS is ad-hoc signed and not notarized.
Only ARM64 macOS packages are provided. Updates use manual download and installation.

## Build validation

- Source commit: `400a64d61461d7acf7139297497fd95e05eabce9`.
- [Windows workflow](https://github.com/bitlhk/workswarm-linggan/actions/runs/47824873165): installer, portable ZIP, and package receipts succeeded.
- [macOS workflow](https://github.com/bitlhk/workswarm-linggan/actions/runs/47824879654): ARM64 DMG, SSO tests, TLS, and frozen Python/shell checks passed.
- Version, source commit, and SHA-256 checks match across both builds. The release contains three desktop packages and two verification files.
