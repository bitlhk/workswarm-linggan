---
id: B_20261127_1740_uag-receipt-origin
title: Remove business route coupling from gateway receipts
type: B
author: yansuqing
author_email: yansuqing@huawei.com
modules: [jiuwenswarm/common]
files: [jiuwenswarm/common/uag_audit.py, tests/unit_tests/common/test_uag_audit_binding.py, docs/zh/desktop-sso.md, docs/en/desktop-sso.md]
designs: []
design_note: User accepted PR 5 review comment 204657413; narrowly scoped receipt association correction.
---

# Gateway receipt origin matching

## Cause and decision

At 677f442fb, the sidebar required a hard-coded four-route list or JIUWENSWARM_UAG_AGENT_ROUTES. UAG routing changes could therefore hide valid receipts. Remove the list and path suffix inference. Use the existing HTTPS trusted-origin matcher, the current tool conversation, the MCP transport's explicit tools/call marker, and a valid X-UAG-Call-Id. Query permissions remain enforced by UAG under the current employee and workbench. A separate tool origin must be explicitly trusted; no wildcard or automatic redirect trust is added.

## Verification

60 identity and audit tests passed in the existing offline Python environment. Checks cover arbitrary routes, separate trusted origins, untrusted host suffixes, wrong ports, missing tool context, per-conversation reads, current workbench header and real MCP client initialization versus tools/call. Frontend build passed. No identity injection or mcp_config change.

## Limits

Local persistence is partitioned by audit endpoint, tenant and workbench, then by conversation. Employee-wide local isolation belongs to a later cross-data-space change. Development partitions need no migration. Same-version online employee/model/four-MCP/UI acceptance is in progress and is not claimed by these tests.
