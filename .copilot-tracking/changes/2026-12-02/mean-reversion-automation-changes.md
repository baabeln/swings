# Changes: Mean-reversion automation

Plan: [.copilot-tracking/plans/2026-12-02/mean-reversion-automation-plan.md](../../plans/2026-12-02/mean-reversion-automation-plan.md)
Execution: Complete (full plan) · Review readiness: ready

## Completed work

### Pure mean-reversion signals (P01-T01)

New `signals.py` covers the following, each returning a value or an explicit reason, with no I/O:

* daily σ and the 20-day SMA z-score;
* σ-scaled two-session washout threshold;
* OU half-life;
* 60-session/35-bin volume profile (POC and nearest HVN ≥ 1.05×spot);
* 3-session flush low and technical stop;
* IV30 − RV20, and tenor IV with backwardation.

Files: [src/swings/signals.py](../../../src/swings/signals.py), [tests/test_signals.py](../../../tests/test_signals.py).

### Screen OR-filters and Strategy fields (P01-T02)

`Strategy` gains `washout_sigma=1.5`, `iv_premium=0.10` and `max_half_life=8.0`. Each OR-filter shows both of its reasons:

* Washout passes on the fixed threshold OR the σ-scaled threshold.
* The IV filter passes on custom rank OR IV premium.

Setting an alternative to null disables it. Half-life and term structure are informational. The scan output and settings expose the new signals.

Files: [src/swings/models.py](../../../src/swings/models.py), [src/swings/scanner.py](../../../src/swings/scanner.py), [src/swings/templates/settings.html](../../../src/swings/templates/settings.html).

### Schema v2 with automatic pre-upgrade snapshot (P01-T03)

v1 databases first snapshot to `<stem>.v1-<UTC>.db` and then migrate. The migration adds:

* the `tickets` and `trades` tables;
* `outbox.ticket_id`, with a partial unique index.

Composable helpers `write_position` and `insert_ticket` take the caller's transaction. Store operations, all atomic:

* fill a ticket, which fails on a repeated fill, a symbol mismatch or an expired ticket;
* dismiss, expire and close-with-trade;
* list trades.

Files: [src/swings/state.py](../../../src/swings/state.py), [tests/test_state.py](../../../tests/test_state.py).

### Deduplicated ENTRY_READY tickets and deep-link alerts (P01-T04)

An eligible scan writes one ticket snapshot and one `entry_ready` outbox event in a single transaction:

* The snapshot holds signals, shelf, stop, candidate, Greeks, scenarios and term structure.
* No ticket is written while the symbol is held or already has an open ticket.

Delivery and sanitization:

* `sanitize_text` keeps only application `/tickets|/positions/<uuid>` links.
* `event_relevance` cancels alerts for non-actionable or expired tickets.
* Probe retry ignores ticket events.

Files: [src/swings/work.py](../../../src/swings/work.py), [src/swings/monitor.py](../../../src/swings/monitor.py), [src/swings/notifications.py](../../../src/swings/notifications.py).

### Guided Fidelity execution guide (P02-T01, P03-T04 guide branches)

New pure `guide.py` produces Fidelity Trader+ entry fields for:

* long calls (Buy to Open, limit, Day);
* verticals (Net Debit/Credit);
* covered calls.

Exit plans by structure:

* Debit: Sell to Close targets (GTC single-leg / Day multi-leg), the option stop-limit pair and the `round(entry×0.12, 2)` dollar trail armed after 08:35 CT.
* Credit: Buy to Close at 50%/25% of the credit, plus a loss review and a covered-call roll review.
* All structures: the underlying technical stop.

Files: [src/swings/guide.py](../../../src/swings/guide.py).

### Ticket routes and fill logger (P02-T02)

New routes, all behind session auth and CSRF:

* `/tickets` and `/tickets/{id}` show the signal card, Greeks, scenarios and guide, with an exit-plan preview.
* `/tickets/{id}/fill` atomically creates a position at the actual entry price, with optional shelf and stop overrides.
* `/tickets/{id}/dismiss` retires a ticket.

Files: [src/swings/web.py](../../../src/swings/web.py), [src/swings/templates/tickets.html](../../../src/swings/templates/tickets.html), [src/swings/templates/ticket.html](../../../src/swings/templates/ticket.html).

### Position detail, close with exit price, journal (P02-T03)

`/positions/{id}` shows the exit plan, analysis and close form. Closing with an exit price records realized dollars and return:

* Debit structures: exit − basis.
* Credit structures: basis − exit.

`/journal` summarizes win rate, average winner/loser, expectancy, total and the model projection.

Files: [src/swings/journal.py](../../../src/swings/journal.py), [src/swings/templates/position_detail.html](../../../src/swings/templates/position_detail.html), [src/swings/templates/journal.html](../../../src/swings/templates/journal.html).

### Earnings freshness manager (P02-T04)

`Earnings.freshness` reports VALID, EXPIRING SOON (<48h) or STALE, and MISSING when no record exists. `/earnings` lists watchlist and held symbols with a stamp form (dated knowledge, 7-day validity, source). The dashboard shows a banner for non-valid symbols.

Files: [src/swings/calendar.py](../../../src/swings/calendar.py), [src/swings/templates/earnings.html](../../../src/swings/templates/earnings.html).

### Multi-leg models (P03-T01)

New `VerticalSpread` (bull call debit or bull put credit) and `CoveredCall` models validate:

* strike order;
* premium within the width;
* share coverage;
* OCC identities.

`parse_position` dispatches on `structure`; legacy rows load as `Position`, which is byte-identical. All call sites use it, and a position's structure cannot change on edit.

Files: [src/swings/models.py](../../../src/swings/models.py), [tests/test_structures.py](../../../tests/test_structures.py).

### Spread pricing (P03-T02)

New pricing functions:

* `spread_greeks`, net long − short;
* `spread_scenarios`, the net value of both legs, each repriced at its own IV;
* `credit_levels`.

The bull put signs Δ>0, Θ>0, vega<0 are tested.

Files: [src/swings/pricing.py](../../../src/swings/pricing.py).

### Two-leg executable monitoring and polling (P03-T03)

Every leg must pass `quote_gate`; missing legs produce an explicit reason. Executable values by structure:

* Debit spread value: long.bid − short.ask.
* Credit spread debit to close: short.ask − long.bid.
* Covered call debit to close: short.ask.

Credit profit and loss rules use hysteresis. A covered-call `roll` fires at spot ≥ 0.99×strike. Each poll is one batched quote request covering all legs, and analysis reports net Greeks and scenarios.

Files: [src/swings/monitor.py](../../../src/swings/monitor.py), [src/swings/work.py](../../../src/swings/work.py).

### Structure entry UI and dashboard (P03-T04)

`/structures/new` and `POST /structures` create spreads and covered calls. The dashboard adds:

* multi-leg cards linking to their detail page;
* ENTRY_READY and earnings banners;
* navigation to Tickets, Journal and Earnings.

Editing a non-long position returns 404, since its structure is immutable.

Files: [src/swings/templates/structure.html](../../../src/swings/templates/structure.html), [src/swings/templates/dashboard.html](../../../src/swings/templates/dashboard.html), [src/swings/templates/base.html](../../../src/swings/templates/base.html).

### Post-open scan and ticket expiry sweep (P04-T01)

`open-scan:SYMBOL` jobs run from open+15 minutes until `scan_at`, but only while capability is verified. `_job` routes them to `scan_symbol(daily=False)`, and failures mark the symbol's scan failed. Each step sweeps expired tickets.

Files: [src/swings/runtime.py](../../../src/swings/runtime.py), [tests/test_monitor.py](../../../tests/test_monitor.py).

### `swings scan` CLI (P04-T02)

`swings scan [--symbol S]...` runs one explicit operator scan through the same tickets and outbox. It runs offline, because the database lease allows only one instance. It exits 1 if a symbol fails or Tradier is not configured.

Files: [src/swings/cli.py](../../../src/swings/cli.py).

### Documentation (P04-T03)

* MATH §18–21: signals, tickets, spreads/covered calls and the journal.
* OPERATIONS: scan schedule, tickets/structures/earnings, the `swings scan` caveat, schema v2 snapshot and rollback, the systemd backup timer, and Caddy/Authentik as defense in depth.
* README feature summary.

Files: [docs/MATH.md](../../../docs/MATH.md), [docs/OPERATIONS.md](../../../docs/OPERATIONS.md), [README.md](../../../README.md).

## Validation

| Check | Result |
|---|---|
| `uv run ruff check src tests` | passed |
| `uv run ruff format --check src tests` | passed |
| `uv run mypy src/swings` (strict) | passed |
| `uv run pytest -q` | passed, 148 tests (baseline 135 retained; 13 new) |

## Implementation annotations

* The plan's `insert_position`/`record_trade` are implemented as `write_position` and `close_position(trade=...)`.
* Open-scan jobs need verified capability, so the existing readiness and tick-identity tests keep their job counts (risk mitigation).

## Business Alignment

none

## Blockers

none

## Follow-up items

* Automated earnings ingestion adapter (out of scope; deferred).
* Scanner candidate selection for spreads, which currently ticket long calls only (optional).
* Live staging acceptance: probe, synthetic notification and paper-ticket fill. These are operator-owned and outside the agent's authority.

## Revision: Workstream 4 Compose deliverable

* Added `compose.yaml`: hardened single container (read-only, cap_drop ALL, uid 1000), `/srv/swings/data:/data`, external `platform-net`, port 8080 exposed only on that network.
* Added `deploy/swings.env.example`, `deploy/systemd/swings-backup.{service,timer}` (daily snapshot to `/srv/swings/data/snapshots`, copied to `/srv/backups`), `deploy/Caddyfile.example` (Authentik forward auth, `/healthz` bypass).
* Docs: OPERATIONS.md "Single-host Compose" section; README pointer.
* Validation: `docker compose config --quiet`; `systemd-analyze verify`; live `docker compose up --build` on a throwaway network reached `healthy`, `/healthz` ok, in-container `swings backup` wrote to the mounted snapshot dir, no host port published; torn down afterwards.
