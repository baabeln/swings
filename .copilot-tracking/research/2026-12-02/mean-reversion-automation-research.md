# Research: Mean-reversion automation enhancement plan vs. current Swings

Date: 2026-12-02 · Status: Complete · Posture: balanced · Participation: agent-owned (automatic RPI) · Numbering: new session, starts at C1/F1/D1.

## Executive Summary

The user-supplied "Swings Repository Enhancement Plan" describes four workstreams. The repository already implements more than the plan assumes: a scanner (`src/swings/scanner.py`) with a two-session washout filter, 30-day constant-maturity IV capture, six-month IV rank, realized volatility, volume shelves (8–15 % above spot) and a 0.58–0.68 delta call selector, orchestrated by `MarketWork.scan_symbol` and scheduled once daily at 15:45 ET by `Runtime.expected_jobs`. What is genuinely missing is: (1) the additional signals (SMA Z-score, volatility-scaled washout, Ornstein–Uhlenbeck half-life, POC/HVN profile at ≥ +5 %, flush-low technical stop, IV−RV dislocation, term structure), (2) persisted ENTRY_READY tickets with deduplicated outbox alerts and deep links, (3) multi-leg positions (vertical debit/credit, covered calls), (4) the guided ticket UI, fill logger, close journal and earnings freshness manager, and (5) a post-open scan, a `swings scan` CLI and deployment/backup documentation.

The work fits the existing architecture: pure math in modules without I/O, SQLite transactional outbox, schema-versioned `Store`, server-rendered FastAPI with session CSRF. Postgres migration, automated earnings ingestion and live homelab changes are out of scope (evidence below).

## What You May Not Know

* The plan says "there is no background discovery worker" — false; one exists (C2, C3). Enhancements must extend it rather than add a parallel engine.
* `sanitize_text` removes every link except the bare app origin (C6), so `/tickets/{id}` deep links would be stripped unless the sanitizer is widened deliberately.
* The outbox's relevance check treats `position_id IS NULL` events as always relevant (C6); ticket alerts need their own relevance (ticket still ENTRY_READY and unexpired) or they would be sent after a ticket was filled/expired.
* `Store` holds an exclusive file lease (C4); a `swings scan` CLI cannot run while the server is running. It must be documented as offline-only.
* Tradier's 20 requests/min budget (C7) cannot cover a whole-watchlist scan in one minute (~7–9 requests per symbol); the runtime already scans one symbol per job with 60 s retry, which is the correct pattern to reuse.

## Findings

### F1 — Scanner already exists; extend it (C2, C3)
`screen()` produces filter results (washout, IV rank, earnings, session) and `candidate_calls()` ranks calls by |Δ−0.62|. `scan_symbol` persists a `scan` document per symbol. New signals belong in a pure `signals.py` consumed by `screen()`/`scan_symbol`, preserving existing filter semantics as the default. Confidence: high (read source).

### F2 — Strategy thresholds need additive fields (C1)
`Strategy` has `washout`, `iv_rank`, DTE/delta/spread bands. Plan's alternates (σ-scaled washout `R2d ≤ −k·√2·σ20`, IV30−RV20 ≥ 0.10, half-life ≤ 8) require new fields with defaults; the settings template iterates `Strategy.model_fields`, so new numeric fields render automatically. Saved strategies without new fields validate via defaults. Confidence: high.

### F3 — Tickets need schema v2 (C4, C6)
`Store` creates schema at `user_version=1` and rejects newer. A `tickets` table and an `outbox.ticket_id` column require a v1→v2 migration inside the same transaction. The outbox `UNIQUE(position_id,version,rule,episode)` tolerates NULLs. Confidence: high.

### F4 — Position is a single long-option model used in ~10 call sites (C1, C3, C5, C8)
`Position.model_validate_json` is called in state, monitor, work, web and runtime (runtime reads `symbol` only). A loader `parse_position()` dispatching on a `structure` discriminator (absent → long option, preserving existing rows) keeps backward compatibility. Each structure exposes `symbol`, `expiry`, `contracts`, `label`, `alert_identity`, `analysis_identity`. Confidence: high.

### F5 — Credit-structure alerts invert direction (C5)
Existing `_transition` is direction-agnostic (condition/recovered booleans). Credit spread close debit = short.ask − long.bid; debit spread close credit = long.bid − short.ask; covered-call buyback = short.ask. Profit triggers for credit are "≤ fraction of credit". Hysteresis recovery mirrors upward. Confidence: high.

### F6 — Web/auth patterns (C8)
All mutations use `User` dependency enforcing session CSRF; forms parse via `_text`. New POST routes follow the same pattern; tests use `_login`/`_csrf` helpers in `tests/test_web.py`. Confidence: high.

### F7 — Earnings friction (C9)
`Earnings` caps validity at 7 days by design. A quick-stamp route that sets `checked_at=now`, `valid_until=now+7d` plus a status page (VALID / EXPIRING <48 h / STALE / MISSING) removes friction without weakening the gate. Automated ingestion would need a new provider endpoint and rights verification (Tradier calendars endpoint is beta and not in the `ENDPOINTS` allowlist) — deferred.

### F8 — Scheduling (C3, C10)
`Session.scan_at` = close−15 min. A post-open scan at open+15 min (09:45 ET = 08:45 CT) fits as a separate job id `open-scan:SYM`. To avoid budget waste and readiness noise where it cannot produce tickets, gate it on verified production capability (tickets require it anyway).

### F9 — Deployment (C11)
Compose files live in the homelab repo (`hosts/nas/swings*/compose.yaml`), deployed by CI rewriting image pins. Changing them is an external/shared-system action → out of scope; document backup timer and ingress recommendations in `docs/OPERATIONS.md` instead.

## Recommendation and Alternatives

Recommended (selected, agent-owned D1–D8): extend in place.
* Alternative A: rewrite scanner to the plan's spec (35 bins, replace shelves) — rejected: breaks tested behavior (tests/test_scanner.py) and documented math without evidence of benefit. Add the POC/HVN profile alongside existing shelves.
* Alternative B: Postgres migration — rejected: plan itself allows persistent SQLite; Store lease/WAL and backup tooling are SQLite-specific.
* Alternative C: full discriminated-union refactor of `Position` — rejected in favor of additive models plus a loader, to keep `Position` stable for existing tests and stored rows.

## Scope and Questions

Scope: repository source, tests, docs. Non-goals: brokerage order placement (README invariant), live deployment, homelab repo edits, Postgres, automated earnings ingestion.
Questions: Q1 what exists vs. plan (F1–F4); Q2 how to add tickets/alerts safely (F3, F5); Q3 how to add multi-leg without breaking stored rows (F4); Q4 scheduling/budget (F8); Q5 deployment (F9).

## Decisions and Feedback

| ID | Decision | Status | Evidence |
|----|----------|--------|----------|
| D1 | Extend existing scanner; new pure `signals.py` | agent-selected | F1 |
| D2 | Washout passes on fixed threshold OR σ-scaled; IV filter passes on rank OR IV−RV dislocation; half-life & term structure informational | agent-selected | F2, plan text "or" |
| D3 | Schema v2 migration: `tickets`, `trades` tables, `outbox.ticket_id` | agent-selected | F3 |
| D4 | Additive `VerticalSpread`, `CoveredCall` models + `parse_position` loader | agent-selected | F4 |
| D5 | Ticket alerts: deep link allowed by sanitizer for `/tickets/<uuid>` and `/positions/<uuid>` only; relevance requires ENTRY_READY & unexpired | agent-selected | C6 |
| D6 | Post-open scan gated on verified capability; `swings scan` offline-only | agent-selected | F8, C4 |
| D7 | Earnings quick-stamp UI; ingestion deferred | agent-selected | F7 |
| D8 | Deployment: docs only | agent-selected | F9 |

No user walkthrough required (agent-owned).

## Risks and Open Questions

* Looser OR-filters increase ticket frequency; mitigated by transparent filter reasons and Strategy knobs.
* Multi-leg quotes require both legs to pass `quote_gate` (trade price present); illiquid legs will report unavailable rather than alert — consistent with No Silent Fallbacks.
* Ticket expiry: set to the day's option close; pre-close tickets have ~15 min window by design.

## Planning Readiness and Next Step

Ready. Research disposition: executed. Continue automatically to Plan.

## Research Record

Extensions: none beyond rpi-research; Python conventions from `pyproject.toml` (ruff, mypy strict, pytest `filterwarnings=error`). No helpers used.
Waves: Wider — enumerated all modules/templates/tests/docs; Deeper — read models, scanner, work, monitor, runtime, state, web, calendar, auth, notifications; Contrarian — checked plan claims against code (scanner exists, Store lease, sanitizer, budget) and found F1/F8 contradictions.
Baseline: `uv run pytest` → 135 passed.

| ID | Source |
|----|--------|
| C1 | src/swings/models.py — `Position`, `Rules`, `Strategy`, `ContractIdentity` |
| C2 | src/swings/scanner.py — `screen`, `candidate_calls`, `volume_shelves`, `iv_context` |
| C3 | src/swings/work.py — `MarketWork.scan_symbol`, `poll_positions`, `analyze`; src/swings/runtime.py — `expected_jobs`, `_job` |
| C4 | src/swings/state.py — `Store.__init__` (user_version, lease), `save_position` |
| C5 | src/swings/monitor.py — `_transition`, `evaluate_position`, `event_relevance` |
| C6 | src/swings/monitor.py — `sanitize_text`; src/swings/notifications.py — `Sender._attempt`, `probe` |
| C7 | src/swings/market.py — `Tradier._budget`; src/swings/config.py — `requests_per_minute ≤ 20` |
| C8 | src/swings/web.py — routes; src/swings/auth.py — `authenticated` CSRF |
| C9 | src/swings/calendar.py — `Earnings` |
| C10 | src/swings/calendar.py — `Session.scan_at` |
| C11 | .forgejo/workflows/build-deploy.yml; .dependencies/homelab/hosts/nas/swings/compose.yaml |
