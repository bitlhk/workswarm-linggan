# Linggan desktop releases

Keep the upstream Python version in `[project].version` and the Linggan version in `[tool.jiuwenswarm.release]` in the root pyproject.toml. The build combines them into a release version such as `0.2.9-linggan-0.0.1`. Python and TUI dependencies retain their upstream versions.

Windows titles and shortcuts display “WorkSwarm 灵感版”. The Windows installer defaults to `%LOCALAPPDATA%\Programs\WorkSwarm-Linggan` and launches `WorkSwarm-Linggan.exe`. Select a custom location each time you install if needed. The macOS bundle is `WorkSwarm-Linggan.app`.

Quit the previous client before switching from a build with Chinese paths. The new build uses a separate Electron profile and requires a fresh sign-in. It leaves the previous installation and cached login in place. Model settings, plugins and conversations continue to use `~/.jiuwenswarm-linggan` or the directory specified by `JIUWENSWARM_DATA_DIR`.

GitHub builds Windows x64 installer/portable packages and macOS arm64 DMGs. Releases live at https://gitcode.com/hw_finance_cicd/WorkSwarm-linggan . Windows packages are currently unsigned; macOS packages use ad-hoc signing without notarization. Uploads therefore remain GitCode prereleases until acceptance and a signing decision.

## Setup and delivery

1. Synchronize the source/workflows to the GitHub build repository and GitCode release repository. The same version tag must resolve to the same commit in both repositories.
2. Create the protected GitHub Environment `gitcode-release` and its `GITCODE_RELEASE_TOKEN` secret. Use a dedicated GitCode publisher with access limited to the release repository. Configure permitted refs and required reviewers. GITHUB_TOKEN does not grant GitCode permissions.
3. Commit the downstream version change without `[skip ci]`, create the full version tag, and push it to GitCode first, then GitHub.
4. GitHub tag pushes build both platforms, verify the combined delivery, and publish to GitCode automatically. The tagged revision supplies the workflow; changing the GitHub default branch is unnecessary. Manual dispatch remains available where the workflow is registered.
5. The collector verifies package provenance, size, and SHA-256; generates release-manifest.json and SHA256SUMS.txt; creates a GitCode prerelease and uploads all attachments. An existing release is never overwritten. Promote it manually on GitCode only after acceptance. Partial or failed uploads must not be promoted.

Local commands in the repository Python environment:

```text
python scripts/build_config.py --sync --emit-json
python scripts/linggan_release.py validate-tag --tag 0.2.9-linggan-0.0.1 --ref-type tag
python scripts/linggan_release.py probe
```

The probe makes a read-only request to GitCode. It is anonymous unless an administrator injects the dedicated `GITCODE_RELEASE_READ_TOKEN` into the backend environment. Never embed it in the application or source. It does not reuse the legacy global token or browser cookies. A 403 proves only that this request was denied; authenticated verification is still required.

To test the publishing Secret from a branch without building packages:

```bash
gh workflow run windows-build.yml --repo bitlhk/workswarm-linggan --ref release-linggan -f verify_gitcode=true
```

This mode runs `probe-publish` on Ubuntu, reads an existing release, writes its metadata back unchanged, and verifies metadata and attachment identities. It tests API read/write access without creating a release, uploading packages, or promoting latest. GitHub injects the repository Secret or the matching environment Secret; credentials are never printed.

## User updates and upstream merges

Application-managed gateways start through `jiuwenswarm.server.gateway_entry` to bind the Linggan updater. Starting the dependency entry `agent_gateway.app_gateway` directly does not include this application composition.

The update panel shows the upstream and independent Linggan versions. “Sign in to GitCode to view downloads” opens the GitCode release page in the system browser. Users sign in to GitCode, obtain repository access, download, and install manually. No backend download or automatic install is offered. A denied metadata request (401/403/404) directs users to GitCode, without claiming that the app is current or falling back to upstream releases. Linggan SSO does not grant GitCode permissions.

When merging upstream, retain the downstream configuration and rerun build synchronization. Package names automatically combine the new upstream version and the retained Linggan version; workflow version constants do not need editing. Intel Mac publishing requires explicit changes to both the build job and expected artifact set.

When metadata cannot be read, the latest version says “View on GitCode” and the panel provides neutral sign-in guidance. HTTP 429 means rate limiting, not missing user permissions. The only action is “Sign in to GitCode to view downloads”; the manual check button and countdown are omitted. Backend checks still honor Retry-After and backoff limits. Browser sign-in does not authorize Swarm: view and download the release on GitCode, then install manually.

The Windows release workflow requires Inno Setup 7 or later to support long build and installation paths. If the compiler is missing or too old, the workflow downloads the pinned version, verifies its SHA-256 digest, installs it and checks the version again. The runner's 7-Zip creates the portable archive with UTF-8 file names.

The macOS build checks how the bundled Python runtime runs Skill commands, standard input, modules and scripts. It verifies the working directory, argument handling, sibling imports and access to the bundled standard library. A failed check stops the release.

In the personal edition, open the update panel in the sidebar to check both versions. For example, upstream 0.2.10 and Linggan 0.0.2 correspond to the tag `0.2.10-linggan-0.0.2`. Source edits do not increment the release version. Restart the app after changing backend version code.

## Desktop checks before release

- In team mode, check a successful run and runs that exhaust the session or workflow token budget. The conversation should show the reason for stopping exactly once, including after reopening the session. A successful run should retain its final answer.
- In My Extensions, import a pinned version. Check for distinct messages for a missing package or version, download failure, a local ID conflict, and a built-in ID conflict. Removing or replacing a ZIP or editing the npm reference should clear the previous error.
