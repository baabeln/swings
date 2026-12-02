# Implementation Plan: Mean-reversion automation

Task ID: `mean-reversion-automation` · Plan status: Ready · Participation: agent-owned (automatic RPI, choice 1) · Critique: standard

## Executive Summary

Extend the existing Swings scanner and monitor rather than rebuild them. The work adds:

* Pure signals: SMA Z-score, σ-scaled washout, Ornstein–Uhlenbeck half-life, POC/HVN volume profile, flush-low stop, IV−RV dislocation and term structure.
* Persisted ENTRY_READY tickets with deduplicated outbox deep-link alerts.
* Vertical spread and covered-call positions with two-leg executable alert rules.
* A guided ticket page with Fidelity instructions and a fill logger.
* A close journal and an earnings freshness manager.
* A capability-gated post-open scan, an offline `swings scan` CLI, and documentation for backup and ingress.

The application stays read-only and places no orders.

## What You May Not Know

* The scanner, the IV history and the 15:45 ET scan already exist. This plan adds tickets and signals on top of them.
* Store schema moves from version 1 to version 2. Older binaries refuse to open a version 2 database, so restore from a pre-upgrade backup before any rollback.
* `swings scan` works only while the server is stopped, because the database holds a single-writer lease.

## Phase Checklist

### After

```mermaid
flowchart LR
  subgraph Pure
    SIG[signals.py P01]:::new
    SCN[scanner.screen P01]:::chg
    PRC[pricing spreads P03]:::chg
    MOD[models structures P03]:::chg
    GDE[guide.py P02]:::new
  end
  subgraph IO
    WRK[work.scan_symbol / poll P01 P03]:::chg
    RT[runtime jobs P04]:::chg
    CLI[cli scan P04]:::chg
    WEB[web tickets/journal/earnings P02 P03]:::chg
    ST[(Store v2 tickets trades P01 P02)]:::chg
    MON[monitor rules + relevance P01 P03]:::chg
  end
  RT --> WRK
  CLI --> WRK
  WRK --> SCN
  SCN --> SIG
  WRK --> ST
  WRK --> MON
  MON --> PRC
  MON --> ST
  WEB --> ST
  WEB --> GDE
  GDE --> MOD
  classDef new stroke-width:3px,stroke-dasharray:4;
  classDef chg stroke-width:3px;
```

### [x] P01: Signals, tickets and ticket alerts

Goals: eligible scans produce exactly one actionable ENTRY_READY ticket per symbol, with an outbox alert that deep-links to it. The new signals are visible in the scan rationale.

* [x] P01-T01: Pure `signals.py`
  * Goals: deterministic functions for the 2-day return, the 20-day SMA Z-score, σ-scaled washout, OU half-life, the 60-session/35-bin volume profile (POC plus nearest HVN ≥ 1.05×spot), the 3-session flush low, IV dislocation and term structure.
  * Requirements: FR-001, NFR-001, NFR-002
  * Details: price signals take `scanner.History`. `iv_dislocation(current_iv, rv20)` and `term_structure(front_iv, back_iv)` take floats; `scan_symbol` derives 14-day and 45-day IVs from its existing `TenorIV` points and persists them in the scan output. Insufficient data yields a reason string. No I/O imports (PC-005).
  * References: [src/swings/scanner.py](../../../src/swings/scanner.py)
  * Dependencies: none
* [x] P01-T02: Strategy fields and screen integration
  * Goals: the washout filter passes on the fixed threshold OR σ-scaled washout. The IV filter passes on rank OR dislocation. Half-life, Z-score, POC/HVN and flush stop are recorded in the scan output.
  * Requirements: FR-002, NFR-003
  * Details: add `washout_sigma=1.5`, `iv_premium=0.10` and `max_half_life=8.0` to `Strategy`. The OR defaults follow the user's plan ("default <= -0.07 or R2d <= -1.5√2σ"; "IV_30 - RV_20 >= 0.10 or IV Rank"). Setting `washout_sigma`/`iv_premium` to `null` disables each alternative (PC-012). Existing tests keep passing.
  * References: [src/swings/models.py](../../../src/swings/models.py)
  * Dependencies: P01-T01
* [x] P01-T03: Store schema v2
  * Goals: v1 databases migrate in place. Adds tables `tickets(id, symbol, status, body, created_at, expires_at, position_id)` and `trades(position_id, body, closed_at)`, plus nullable column `outbox.ticket_id`.
  * Requirements: FR-003, NFR-004
  * Details: add a `version == 1` migration branch inside the existing `BEGIN IMMEDIATE`: snapshot to `<stem>.v1-<timestamp>.db` first (fail closed), then create `tickets`, `trades` and `outbox.ticket_id`, plus a partial unique index `outbox(ticket_id) WHERE ticket_id IS NOT NULL`, and set `user_version=2`. Guard becomes `> 2`. Update the `tests/test_state.py` assertion to 2, a planned exception to NFR-003 (PC-002, PC-007, PC-010). Writes use connection-taking helpers (`insert_position(connection, …)`, `insert_ticket(connection, …)`) so callers compose one transaction. `fill_ticket` runs `UPDATE … SET status='FILLED' WHERE id=? AND status='ENTRY_READY' AND expires_at>now`, requires rowcount 1, and inserts the position in the same connection. A repeated fill fails (PC-001). `create_ticket` is skipped when the symbol has an open position or an unexpired ENTRY_READY ticket. Other methods: `ticket`, `tickets`, `dismiss_ticket`, `expire_tickets`, `record_trade`, `trades`.
  * References: [src/swings/state.py](../../../src/swings/state.py)
  * Guidance: implemented as module-level `write_position(connection, …)` and `insert_ticket(connection, …)`; `Store.close_position(..., trade=...)` records the trade, so there is no separate `record_trade`.
  * Dependencies: none
* [x] P01-T04: Ticket creation and alert
  * Goals: `scan_symbol` creates a ticket from an eligible scan and inserts an outbox event (`ticket_id` set, rule `entry_ready`) in the same transaction. The text includes `{app_link}/tickets/{uuid}`. `sanitize_text` keeps only `app_link` or `app_link/(tickets|positions)/<uuid>`. `event_relevance` checks `ticket_id` before the null-position branch: a ticket no longer ENTRY_READY is cancelled, and an expired ticket is expired. Probe identification additionally requires `ticket_id IS NULL` (PC-007, PC-009).
  * Requirements: FR-004, NFR-005
  * References: [src/swings/work.py](../../../src/swings/work.py), [src/swings/monitor.py](../../../src/swings/monitor.py)
  * Dependencies: P01-T02, P01-T03

Dependencies: none · Changes in the map: SIG, SCN, WRK, ST, MON

### [x] P02: Guided ticket UI, fill, journal, earnings

Goals: tapping the alert opens a guided execution page. Logging a fill creates a monitored position, closing records realized P/L, and earnings knowledge can be refreshed in one click.

* [x] P02-T01: `guide.py`
  * Goals: pure Fidelity Trader+ entry and exit instructions for the long option. Structure branches are added in P03-T04 (PC-003): limit at midpoint, TIF, the 12% dollar trail `round(entry*0.12,2)` armed after 08:35 CT, the option stop-limit pair, and the underlying technical stop.
  * Requirements: FR-005
  * Dependencies: none
* [x] P02-T02: Ticket routes
  * Goals: `GET /tickets`, `GET /tickets/{id}`, `POST /tickets/{id}/fill` and `POST /tickets/{id}/dismiss`, all CSRF-protected. A fill creates the Position and marks the ticket FILLED.
  * Requirements: FR-006, NFR-006
  * Dependencies: P01-T03, P02-T01
* [x] P02-T03: Position detail, close with exit price, journal
  * Goals: `GET /positions/{id}` shows the exit guide. `/positions/{id}/close` accepts optional `exit_price` and records the trade. `GET /journal` shows win rate, average winner and loser %, and expectancy.
  * Requirements: FR-007
  * Dependencies: P01-T03
* [x] P02-T04: Earnings manager
  * Goals: `GET /earnings` shows VALID, EXPIRING SOON (<48h), STALE or MISSING for watchlist and position symbols. `POST /earnings/{symbol}` stamps known_none_until or event_at with a source, valid for 7 days.
  * Requirements: FR-008
  * References: [src/swings/calendar.py](../../../src/swings/calendar.py)
  * Dependencies: none

Dependencies: P01 · Changes in the map: GDE, WEB, ST

### [x] P03: Multi-leg structures

Goals: users can record and monitor bull call debit spreads, bull put credit spreads and covered calls with conservative executable rules. Single-leg behavior is unchanged.

* [x] P03-T01: Models
  * Goals: add `VerticalSpread` and `CoveredCall` models with validation (strike order per type, 0 < |premium| < width, shares ≥ contracts×100) and a `parse_position` loader. Existing rows without `structure` load as long options. `Position` is unchanged so its `analysis_identity` stays byte-identical (PC-011). Every new model has top-level `symbol`, `expiry`, `rules`, `contracts`. All call sites (`state.save_position`, `monitor.evaluate_position`/`event_relevance`, `work.poll_positions`/`analyze`, `web` dashboard/edit, `runtime.expected_jobs`) go through `parse_position`. A mixed-book test covers one long option and one spread (PC-008).
  * Requirements: FR-009, NFR-004
  * Dependencies: none
* [x] P03-T02: Spread pricing
  * Goals: `spread_greeks` returns long minus short. `spread_scenarios` computes net value. Tests check the signs: for a bull put credit spread, Δ>0, Θ>0, V<0.
  * Requirements: FR-010
  * Dependencies: none
* [x] P03-T03: Monitor and polling
  * Goals: both legs must pass `quote_gate`. Credit spread: close = short.ask − long.bid. Rules gain `credit_first=0.50`, `credit_second=0.25` and `credit_loss=1.0`. Profit fires when close ≤ credit×credit_first (then credit_second), recovering at close ≥ threshold + credit×hysteresis. Loss fires at close ≥ credit×(1+credit_loss), recovering below threshold − credit×hysteresis. Debit spread: close value = long.bid − short.ask, using the existing profit_first/second/loss_fraction semantics on net debit. Covered call: buyback = short.ask with the credit rules, plus `roll` when spot ≥ 0.99×strike (recover below 0.99×strike×(1−hysteresis)). DTE uses the existing `dte` rule with dte_days. `analyze` for structures reports net bid/ask-based value and spread Greeks (PC-004).
  * Requirements: FR-011, NFR-001
  * Dependencies: P03-T01
* [x] P03-T04: Web entry form for structures
  * Goals: a create form for spreads and covered calls. The dashboard lists all structures. `guide.py` gains vertical (debit/credit) and covered-call branches (PC-003).
  * Requirements: FR-012
  * Dependencies: P03-T01, P02-T03

Dependencies: P02 · Changes in the map: MOD, PRC, MON, WRK, WEB

### [x] P04: Runtime, CLI, docs

Goals: a post-open scan at open+15 minutes, gated on capability. The `swings scan` CLI and ticket expiry sweep are added, and the documentation is updated.

* [x] P04-T01: Runtime `open-scan:SYM` jobs at open+15 minutes, gated on `capability_valid`. `_job` routes `open-scan:` explicitly to `scan_symbol(daily=False)`. Failure and retry handling cover the prefix, and a test asserts the routing. Ticket expiry is swept each step (PC-006). Requirements: FR-013. Dependencies: P01-T04
* [x] P04-T02: `swings scan [--symbol]` CLI (offline lease). Requirements: FR-014. Dependencies: P01-T04
* [x] P04-T03: Documentation in MATH (signals, spreads), OPERATIONS (scan schedule, backup systemd timer, Caddy/Authentik) and README. Requirements: FR-015. Dependencies: P01–P03

Dependencies: P01, P03 · Changes in the map: RT, CLI

## User Decisions and Requirements

* The user supplied the enhancement plan with four workstreams. Mode is automatic with agent-owned decisions.
* Decisions D1–D8 are in the research artifact.

## Requirements

| ID | Requirement |
|----|-------------|
| FR-001 | Signals per plan WS1 formulas |
| FR-002 | Screen OR-filters with transparent reasons |
| FR-003 | Schema v2 tickets/trades |
| FR-004 | Deduplicated ticket alert with deep link |
| FR-005 | Fidelity guide |
| FR-006 | Ticket routes and fill |
| FR-007 | Close journal |
| FR-008 | Earnings manager |
| FR-009 | Multi-leg models |
| FR-010 | Spread Greeks and scenarios |
| FR-011 | Two-leg executable rules |
| FR-012 | Structure entry UI |
| FR-013 | Open scan job |
| FR-014 | scan CLI |
| FR-015 | Documentation |
| NFR-001 | No silent fallbacks: explicit reasons |
| NFR-002 | Pure math without I/O |
| NFR-003 | Existing 135 tests pass |
| NFR-004 | Backward-compatible stored data |
| NFR-005 | Outbox expiry/relevance discipline |
| NFR-006 | CSRF/auth on all POSTs |

Validation for every phase: `uv run ruff check src tests && uv run ruff format --check src tests && uv run mypy src/swings && uv run pytest`. Tests are added to the existing test files plus a new `tests/test_signals.py`. No tests are removed.

## Scope

Out of scope: order placement, Postgres, automated earnings ingestion, edits to the homelab repo, and live deployment.

## Risks

| Risk | Task | Mitigation |
|------|------|-----------|
| Schema v2 cannot be rolled back | P01-T03 | Document a backup before upgrade |
| OR-filters raise the ticket count | P01-T02 | Strategy knobs |
| Readiness test affected by the open-scan job | P04-T01 | Capability gate |

## Follow-Up Items

* Automated earnings ingestion adapter (deferred).

## Critique Disposition

Setting: standard (session default). Execution: Complete. Verdict: Revise → corrections applied. Record: `.copilot-tracking/reviews/plans/2026-12-02/mean-reversion-automation-plan-critique.md`

| Finding | Disposition |
|---------|-------------|
| PC-001 | resolved: P01-T03 helpers and conditional fill |
| PC-002 | resolved: P01-T03 migration branch, planned test-assertion update |
| PC-003 | resolved: P02-T01 long-only, P03-T04 structures |
| PC-004 | resolved: P03-T03 formulas |
| PC-005 | resolved: P01-T01 inputs |
| PC-006 | resolved: P04-T01 routing |
| PC-007 | resolved: partial unique index, UUID sanitizer |
| PC-008 | resolved: P03-T01 call sites and mixed-book test |
| PC-009 | resolved: P01-T04 relevance and probe identity |
| PC-010 | resolved: pre-migration snapshot |
| PC-011 | resolved: Position unchanged |
| PC-012 | rejected in part: user plan specifies OR defaults; `null` disables each alternative |
| PC-013 | merged into PC-001 |
