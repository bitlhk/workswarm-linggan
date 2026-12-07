# FlashRSI Lab frontend handoff

Scope: only this frontend directory. No model calls, host installation, commits,
pushes, static analyzers, or upstream source changes were performed.

## Tests

RED: the original 13 Node regressions passed while 8 new DOM / WebSocket /
polling cases failed for missing application functions. The build provenance
case separately failed because the original dist had no CSS or font assets.
An additional stop-state case failed because an unconfirmed stop still showed
running; the implementation now displays stopping until exit confirmation.

GREEN: `npm run test:flash-lab` passed all 25 tests (0 skipped), including the
original 13. New behavior coverage uses jsdom DOM nodes, controlled Gateway
request / response frames, and controlled API records. It checks four routes,
form collection and validation, preview invalidation, explicit create / start,
recorded selection fidelity, unknown usage and gates, lazy calls, sandboxed
HTML reports, sequential event prefixes / retry / pagination / cancellation,
stale route responses, unconfirmed stop, and chunked SHA-256-verified export.

`npm run build:assets` succeeded and produced 23 hashed assets plus build.json.
The build test checks shipped hashes and deterministic repeated builds.
See NOTICE.md and dist/legal/ for upstream attribution and retained licenses.

## Controlled browser check

A separate Playwright Chrome session loaded the actual dist using a local
controlled HTTP + /ws fixture, with no host globals and no model calls.
Overview and the new-experiment page rendered with the upstream stylesheet,
theme and offline fonts. Screenshots:

- output/playwright/overview.png
- output/playwright/new.png

The fixture marks its rows and model references as controlled test data.
These checks are not L5 validation against a real WorkSwarm host. The only
observed browser console error was an unprovided fixture favicon.ico (404).
The detail route was opened but no detail screenshot / visual conclusion is
claimed. Further browser work was stopped at the parent's request.

## Cleanup

The owned flash-lab-smoke browser was closed via playwright-cli (PID 78553
absent after close). The earlier owned flash-lab-ui session was also closed.
The controlled Gateway process was interrupted (exit 130); port 54171 has no
listener. No user Chrome sessions were reused or closed.

## Integration limits

The UI accepts real projector status, plan_digest, usage and artifacts when
provided, with unknown / missing states otherwise. Older projector data falls
back to the plugin run list and persisted events for status. Create receipts
retain the nonsecret plan digest in sessionStorage to allow explicit start.
A missing digest disables start instead of inventing one. Artifacts may be
read from registered event refs; no arbitrary local path is fetched.

Real-host install, real model requests, all native traces, actual export and
stop against a running model, and L5 page acceptance remain with the parent.
The controlled API / socket tests do not prove those external integrations.
