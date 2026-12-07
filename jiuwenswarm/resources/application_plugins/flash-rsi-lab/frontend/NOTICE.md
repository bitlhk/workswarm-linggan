# Frontend source attribution

FlashRSI Lab reuses the CO-RSI Lab workbench layout vocabulary (topbar,
workbench-nav, ticker, panel, config-grid, config-column), its styles.css,
fonts.css, theme.js and self-hosted fonts from
`../upstream/co-rsi-lab/frontend/dist/`.

Original bridge framing protocol and the reused theme/assets:
Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.
The upstream LICENSE and Third_Party_Open_Source_Software_Notice.txt are
bundled in dist/legal/. The original font OFL files are retained in dist/fonts/.
The immutable upstream provenance is in ../upstream/co-rsi-lab/source-manifest.json.
The build.json records hashes of the shipped assets and their source paths.

The Flash-specific page, RPC namespace, lifecycle and presentation are adapted
for the Flash runner's persisted task, rubric, model, call and selection contracts.
Upstream runtime app.js and CO algorithm configuration are not loaded.
