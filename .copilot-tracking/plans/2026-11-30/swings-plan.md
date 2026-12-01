<!-- markdownlint-disable-file -->
# RPI Plan: Swings options analysis and alerts

## Task Metadata

* Task ID: `swings`
* Task slug: `swings`
* Plan date: `2026-11-30`, from the caller's current date.
* Plan path: `.copilot-tracking/plans/2026-11-30/swings-plan.md`.
* Participation: agent-owned ordinary planning decisions under host autopilot; standalone invocation, not an automatic RPI Agent session.

## Executive Summary

The plan defines an independent, private Swings web app: manual positions and watchlists, Tradier market data, model IV/Greeks and five-day scenarios, a transparent scanner, and persistent Hermes Discord alerts. Python/uv, FastAPI with server-rendered pages, NumPy/SciPy, and local SQLite fit the existing single-image NAS staging/production flow without bringing TradingAgents' model workflows or private holdings into the monitor.

Planning is complete. **Local RV-001 through RV-004 implementation is verified; full-plan execution remains operator-blocked.** The implementation restored the contracts of `P01-T02`, `P03-T03`, `P04-T01` and `P04-T02`; all twelve eligible local tasks are checked. Aggregate checks passed 105 cases within the existing 36-definition budget. An earlier image passed offline smoke with temporary local backing storage before the final scanner-error clarification; that image was not rebuilt for the clarification. The workstation had 498 GiB available on 2026-12-01. Actual CI publication and dependent `P06-T03` remain unchecked. Six phases/fourteen tasks, all nine resolved critique findings, architecture, safety boundaries and activation gates are unchanged.

### What You May Not Know

* The earlier research reproduced a Hermes failed-delivery retry defect. Reliable notifications require that dependency to be addressed, not just another sender retry.
* Tradier supplies the inspected current-data interfaces, but its existing TradingAgents mapping drops timestamps Swings needs. The token will be injected independently; no private environment files will be mounted or copied.
* No six-month historical 30-day IV series or earnings-calendar source has been established. Collection starts at the first successful scheduled capture after operator enablement, not during planning; full eligibility is no earlier than six calendar months later with sufficient coverage. Dated manual earnings metadata is a planned input.
* Prices and Greeks are model-dependent research estimates, not executable orders. Targets use an indicative bid-side crossing, never a midpoint-only claim of a sell fill.
* NAS bootstrap, secrets, Forgejo merges, channel activation, and production promotion require the operator. SMS/email is optional follow-up, not a new account or paid service in this release.

## Phase Checklist

### After

```mermaid
flowchart LR
    accTitle: After - private Swings analysis and durable Hermes alerts
    accDescr: Homelab runs a private web app and monitor which use local state, analytics, Tradier market data, and a hardened Hermes receiver to reach Discord.
    person["Private user"]
    subgraph homelab["<code>../homelab/hosts/</code>"]
        deploy["`**Swings deployment**
        isolates staging and production
        new - P06`"]
    end
    subgraph app["`<code>src/swings/</code>
    new folder - P01, P02, P03, P04, P05`"]
        web["`**Web app**
        protects and explains positions
        new - P01, P04`"]
        worker["`**Monitor and sender**
        persists jobs and alert transitions
        new - P04, P05`"]
        adapter["`**Tradier adapter**
        preserves dated market evidence
        new - P02`"]
        math["`**Analytics**
        prices and screens explicitly
        new - P03`"]
    end
    db["`**Local SQLite**
    retains state and delivery evidence
    new - P01`"]
    tradier["Tradier market API"]
    subgraph gateway["<code>../../.hermes/hermes-agent/gateway/platforms/</code>"]
        receiver["`**Webhook receiver**
        durably distinguishes delivery outcomes
        changed - P05`"]
    end
    discord["Discord"]
    person -->|uses| web
    deploy -->|runs| web
    deploy -->|runs| worker
    web -->|reads and saves| db
    web -->|requests refresh from| worker
    web -->|calls| math
    worker -->|reads and saves| db
    worker -->|calls| math
    worker -->|fetches through| adapter
    adapter -->|reads| tradier
    worker -->|posts signed events to| receiver
    receiver -->|sends fixed-target messages to| discord
    classDef new stroke-dasharray: 6 4,stroke-width:2px
    classDef changed stroke-width:3px
    class deploy,app,web,worker,adapter,math,db new
    class receiver changed
```

Key: arrows point from a part to what it uses; dashed border, new; thick border, changed; each tag names the phases making the change.

Homelab deploys the new web app and monitor (P06); they use local SQLite (P01), a dated Tradier adapter (P02), and explicit analytics (P03). The monitor/outbox (P04) sends signed events only through the hardened Hermes receiver (P05), which retains the fixed Discord destination. This is greenfield wiring plus in-place receiver hardening, not replacement of an existing integration, so no Before diagram applies. A light/dark renderer was not available; syntax and map contracts are checked textually.

<!-- rpi:phase id=P01 -->
### [x] P01: Establish the private application and persistent state

Goals:
* A reproducible application can start safely, retain user state across restarts, and expose liveness without disclosing positions.

Dependencies:
* None.

Changes in the map: adds the Web app foundation and Local SQLite.

<!-- rpi:task id=P01-T01 -->
#### [x] P01-T01: Establish runtime, configuration, and application boundaries

Goals:
* Swings has a runnable, typed Python package with explicit safe configuration and no dependency on a browser or TradingAgents process.

Requirements:
* FR-001, FR-002, FR-010; NFR-001, NFR-003, NFR-007; research F1-F2, F8, D3, D8-D9.
* `uv` owns the lockfile; one Uvicorn process owns lifespan resources. Required authentication/session secrets fail closed; an absent Tradier key is a visible provider-not-configured state, not an automatic fallback.
* Neither startup nor tests read TradingAgents' private configuration, discover broker accounts, or send messages. Notifications default off.
* Default container port is `8080`, overridable by `$PORT`. `GET /healthz` returns exactly `200` when the process serves requests, regardless of provider availability; it requires no app login but is reachable only through private ingress/container health networking and never exposes user data.

Details:
* Create the source repository/project locally without publishing it as a side effect. Proposed new targets are `pyproject.toml`, `uv.lock`, `.python-version`, `src/swings/`, `.gitignore`, and `README.md`; implementation chooses small module boundaries.
* Declare Python/runtime/dev tooling in the manifest, then resolve dependencies. Use FastAPI/Jinja, NumPy/SciPy, a bounded HTTP client, an exchange calendar, standard SQLite, and established password/session helpers rather than custom cryptography.
* Validate environment selection and redact errors; accept only the two documented Tradier origins, never an arbitrary user-supplied host or redirect carrying the token. Support the established `TRADIER_API_KEY` name; validate `TRADIER_API_BASE_URL` if supplied.
* Use the Python 3.12 line with matching `requires-python`; resolve and pin its exact supported patch in `.python-version` and the container at implementation. Pin uv via the immutable build-tool/CI environment and record the actual version, rather than relying on whichever `python` alias exists on this host.
* Choose Ruff and mypy explicitly. Repository checks are `uv run ruff check src tests`, `uv run ruff format --check src tests`, `uv run mypy src/swings`, and `uv run pytest`; source CI restores the frozen lock and gates build on them. Keep configuration checks in `tests/test_state.py`; do not test library accessors/constants.

References:
* [.copilot-tracking/research/2026-11-30/swings-research.md](../../research/2026-11-30/swings-research.md): F1-F2, F8 and selected application boundary.
* [../TradingAgents/tradingagents/dataflows/vendors/tradier.py](../../../../TradingAgents/tradingagents/dataflows/vendors/tradier.py): configuration names and read-only prior art, not a package dependency.
* [../homelab/services/_template/README.md](../../../../homelab/services/_template/README.md): runtime contract.

Dependencies:
* None.

<!-- rpi:task id=P01-T02 -->
#### [x] P01-T02: Preserve positions, provenance, jobs, and alerts transactionally

Goals:
* Restarted instances recover the same positions, rules, historical observations, and undelivered events without duplicating logical work.

Requirements:
* FR-001, FR-003, FR-005, FR-008, FR-009; NFR-001, NFR-004, NFR-007; research F4-F8, D7-D8.
* Versioned migrations and uniqueness constraints cover positions/rules, snapshot/IV-method identity, scheduled runs, and logical alert episodes. A rule transition and its outbox insertion commit together.
* SQLite resides on the NAS-local `/data` filesystem, never a remote-shared database file. Backup and restore use SQLite-supported consistency, not copying a live database without its WAL.

Details:
* Persist manual long-position identity, positive quantity/cost, rule versions, watchlist, dated earnings and model assumptions, bounded source payloads, normalized observations, scheduler watermarks, and immutable serialized outbox bodies. No user portfolio examples belong in fixtures.
* Keep captured market responses separate from validated analytic records, retaining provenance and rejection reasons. Full raw batches have seven-day default retention. Daily normalized IV observations and their faithful underlying/selected-option source objects, expiry selection evidence and dated assumptions are retained for at least seven calendar months.
* No data-lake tiers are assigned to this transactional app. Retained source copies support revised validation and recovery after transformation bugs. Seven-day full-batch expiry deliberately limits later reselection/replay of unretained chain members; never claim complete historical reconstruction. A correction that cannot reconstruct comparable old points starts a new method-version warm-up, without mixing invalid history.
* Size the small daily archive separately from full chains: six symbols, roughly 150 sessions and three 4-KiB source objects per symbol/day is about 11 MiB before metadata/SQLite overhead. This is an illustrative budget, not measured provider size; record actual fixture sizes/retention at packaging.
* Use short transactions, bounded busy handling, and a single active-instance guard. Run migration/restart/transaction/restore checks against temporary real SQLite files in `tests/test_state.py`; do not mock away transactional behavior.

References:
* [.copilot-tracking/research/2026-11-30/swings-research.md](../../research/2026-11-30/swings-research.md): F4, F6-F8, W12 and persistence recommendation.
* [../homelab/docs/ONBOARDING.md](../../../../homelab/docs/ONBOARDING.md): local appdata ownership and bootstrap boundary.

Dependencies:
* P01-T01.

<!-- rpi:phase id=P02 -->
### [x] P02: Ingest trustworthy Tradier and session evidence

Goals:
* Every calculation and potential price alert can distinguish current usable market evidence from stale, delayed, unsupported, or unknown input.

Dependencies:
* P01.

Changes in the map: adds the Tradier adapter.

<!-- rpi:task id=P02-T01 -->
#### [x] P02-T01: Read and normalize Tradier market data without losing timestamps

Goals:
* Quotes, option identities/chains, and daily history reach Swings with their original data-quality evidence intact.

Requirements:
* FR-002, FR-003; NFR-001, NFR-002, NFR-006, NFR-007; research F6, F8, D9.
* Only allowlisted read-only market GETs are possible: quotes, history, expirations, and chains. No account/order routes, automatic provider substitution, token-in-URL, or private TradingAgents imports.
* Normalize singleton/list/null payloads and numeric units explicitly; preserve bid/ask/trade time, separate Greek update time, sizes where present, contract identity/multiplier, source environment, receive time and rejection reasons.

Details:
* Reference the existing adapter and offline fixtures, but implement a small native boundary rather than its lossy DataFrame conversion. Parse documented quote-side millisecond UTC values separately from `greeks.updated_at`; do not guess an undocumented Greek timestamp format from magnitude.
* Batch quote requests, cache daily history/expirations, bound concurrent requests and response sizes, and debounce manual refreshes. Start Swings at no more than 20 market requests/minute, adjustable downward; staging has no automatic polling by default.
* This is a conservative local budget, not reserved capacity: TradingAgents shares the token. Honor actual remaining/reset/retry headers; classify authentication, throttling, timeout, malformed schema and missing-contract failures visibly.
* Use `tests/test_market_data.py` with fake HTTP transport and small inline source-shaped inputs. Check authorization/origin/endpoint restrictions and error classes as well as schema/timestamp preservation. Assert a fake token and source response bodies do not appear in captured errors/logs. No live Tradier test runs in default CI.

Guidance:
* Use [src/swings/state.py](../../../src/swings/state.py) `Store.capture` for faithful bounded responses and its existing transaction/schema for normalized state.

References:
* [../TradingAgents/tradingagents/dataflows/vendors/tradier.py](../../../../TradingAgents/tradingagents/dataflows/vendors/tradier.py): C11 methods and normalization.
* [../TradingAgents/tests/test_finnhub_tradier.py](../../../../TradingAgents/tests/test_finnhub_tradier.py): C12 offline transport tests; do not run its live-marked tests.
* [.copilot-tracking/research/2026-11-30/swings-research.md](../../research/2026-11-30/swings-research.md): F8, W18-W22 and their confidence limits.

Dependencies:
* P01-T02.

<!-- rpi:task id=P02-T02 -->
#### [x] P02-T02: Make sessions, freshness, expiry, and missing metadata explicit

Goals:
* Holiday/early-close scheduling and eligibility decisions use real timestamps and documented instrument rules rather than weekday/CST assumptions.

Requirements:
* FR-003, FR-005, FR-006, FR-008; NFR-002, NFR-005, NFR-007; research F5-F8, D7.
* Use exchange sessions in UTC internally and `America/Chicago` for display. A daily scanner runs once at equity-session close minus 15 minutes; polling follows supported instruments' actual regular-session hours.
* Live price crossings require a verified production-data capability setting, an open supported session, positive noncrossed quote sides, and fresh synchronized inputs. Defaults: quote/trade ages at most 120 seconds, underlying/option skew at most 60 seconds, and at most five seconds future clock skew.
* Expiry is an instrument-specific timezone-aware timestamp. Unsupported cutoff/deliverable metadata is explicit unavailable, not guessed midnight, a fabricated extra day, or automatically 16:00 for every option class.

Details:
* Use a maintained exchange calendar and verify supported equity/ETF option cutoffs against exchange specifications during implementation, including late-close exceptions. Fail closed when the library's date horizon or required instrument rule is missing.
* Verified implementation boundary: Cboe notice `C2026100602` and its current extended-hours FAQ distinguish designated ETF `16:15 ET` regular closes from single-stock `16:00 ET` regular closes; designated single-stock expiry trading can continue in Curb until `16:15 ET` (early-close `13:15 ET`, effective `2026-11-16`). Support the notice's explicit symbol set with versioned cutoff metadata through the next semiannual review boundary; unknown classes/dates fail closed. Poll only regular sessions, not GTH/Curb, and distinguish the expiry cutoff from the regular-session monitor close.
* Record production/sandbox and known/unknown delay separately from quote age. Sandbox/unknown entitlement can display research values but cannot pass live-price-alert gating. Provider Greek age does not establish quote age.
* Provide an explicitly invoked market-only capability diagnostic: during a supported open session fetch a liquid underlying quote and a standard option quote/chain, recording environment, received/check time, bid/ask/trade timestamps and separate Greek time if present. Apply the same age/skew/identity gates as live monitoring; missing evidence is failure, not a successful toggle.
* Persist a sanitized capability receipt tied to current credential/origin configuration and operator rights confirmation. Invalidate it on token/origin change or authentication rejection; every subsequent poll still rechecks actual freshness/delay. No account/profile endpoint or logged key/fingerprint is needed.
* Dated manual earnings metadata is the initial source where Tradier coverage is unestablished: date/time or explicit known-none horizon, source, checked-at and valid-until. Default knowledge expires after seven calendar days; ETFs can be verified not-applicable. Unknown/stale equity earnings excludes new scanner eligibility; an intentional user override must be visible and saved.
* Rates and continuous dividend yield are user-supplied dated assumptions, defaulting to the reference's `r=0.042`, `q=0` with conspicuous assumption labels, not claimed live data.
* `tests/test_calendar.py` owns frozen-clock holiday, DST, early-close, expiry-cutoff and freshness/metadata boundaries. Test conditions parametrically without sleeping or calling the provider.

References:
* [.copilot-tracking/research/2026-11-30/swings-research.md](../../research/2026-11-30/swings-research.md): F5-F8, W5-W6, W18 and the explicit unknown-earnings policy.
* [Cboe notice C2026100602](https://www.cboe.com/notices/content/?id=62044) and [current regular/GTH/Curb FAQ](https://www.cboe.com/document/tech-spec/content/technical-specifications/equity-options-extended-trading-hours-faq/regular-trading-hours-vs.-globalcurb-trading-hours), verified `2026-11-30`: explicit designated symbols and holiday/early-close expiry exceptions.

Dependencies:
* P02-T01.

<!-- rpi:phase id=P03 -->
### [x] P03: Produce honest prices, scenarios, and scanner explanations

Goals:
* The supplied analysis is available as deterministic, independently checkable calculations with explicit assumptions and missing-data reasons.

Dependencies:
* P02.

Changes in the map: adds Analytics.

<!-- rpi:task id=P03-T01 -->
#### [x] P03-T01: Price options and scenarios with model-consistent boundaries

Goals:
* Valid inputs yield model IV, Greeks and dated scenario values; invalid or expired inputs cannot silently yield plausible analytics.

Requirements:
* FR-004, FR-007; NFR-002, NFR-003, NFR-007; research F5, F7, D7.
* Implement dividend-aware European BSM, Brent inversion with model-consistent discounted bounds, delta/gamma, theta per calendar day and vega per one volatility point. Label American equity/ETF outputs as European approximations, not exact market values.
* At or after expiry, price is terminal payoff and unavailable Greeks/IV carry a reason. No arbitrary 1% IV or non-finite downstream value is allowed; preserve the valid European-put-below-undiscounted-intrinsic case.
* The default projection is five calendar days, explicitly dated; offer a separately labeled five-trading-session horizon. Remaining model time is ACT/365 calendar time to the verified expiry timestamp, clamped only at zero.
* A default four-volatility-point decrease cannot raise IV; a small positive computational floor is explicitly shown when binding. Show steady, +5% bounce, and a supplied/detected shelf only when it exists.

Details:
* Keep pure calculations separate from data access. Expose r/q, current/projected IV, horizon convention, model and source timestamps alongside results. Provider ORATS Greeks remain a separate dated comparison.
* Maintain premium-per-share, per-contract and total-position units; quantity and supported actual multiplier determine dollars. Suggested +15%/+25% targets and -20% premium floor are editable levels, never submitted GTC orders or guaranteed losses.
* Saved-position returns, percentage targets/floors and price-rule hysteresis use the entered positive **per-share entry cost**, never today's midpoint. Only unsaved scanner candidates use their indicative proposed-entry midpoint; label the two bases explicitly. Quote refresh cannot change entry cost.
* `tests/test_pricing.py` owns known values, round-trip IV, independent finite differences and model inequalities, q=0/nonzero q, invalid inputs, expiry, and nonincreasing forward-IV floor cases. Use analytical tolerances documented in tests; research E1's 1e-6 comparison is a starting point, not a universal near-expiry tolerance.

References:
* [.copilot-tracking/research/2026-11-30/swings-research.md](../../research/2026-11-30/swings-research.md): F5/F7, E1, W2/W4/W8/W17.

Dependencies:
* P02-T02.

<!-- rpi:task id=P03-T02 -->
#### [x] P03-T02: Derive volume shelves, realized volatility, and comparable IV history

Goals:
* The app explains price-memory evidence and historical IV coverage without presenting guessed or incompatible history as complete.

Requirements:
* FR-005, FR-006; NFR-002, NFR-004, NFR-007; research F6-F8, D7, D9.
* Realized volatility uses 20/60 completed-session log-return windows and `sqrt(252)` annualization with adjustment provenance. It is not IV or guaranteed total-return volatility.
* Default shelf method: 60 completed daily sessions, 40 equal-width price bins, each bar's volume allocated at `(high+low+close)/3`. Report approximate local volume peaks 8%-15% above spot, bin/window details, deterministic ties, or no qualifying shelf.
* Define a versioned 30-calendar-day ATM-call model-IV series: nearest valid ATM call at each tenor, variance-time interpolation between maturities bracketing 30 days, or the exact 30-day maturity. No tenor extrapolation or cross-method/provider mixing.
* A full six-calendar-month window requires coverage from its first eligible session, at least 100 valid daily observations, and at least 90% of expected session observations. Otherwise show warming-up/insufficient coverage and do not pass the IV filter.

Details:
* Capture one daily observation per symbol/method at close minus 15 minutes, with constituent contracts/quotes, model assumptions and quality. Bracketing history tenors need not equal the separate 30-45 DTE candidate band.
* Use the current valid observation plus that six-month window for min/max IV rank; percentile separately counts prior observations strictly below current. A constant range makes rank unavailable. Identify this as custom six-month context rather than 52-week IV rank.
* Display the coverage start, missing-session count and ready estimate. No fabricated backfill, automatic data purchase or generic import framework. A later supplied historical series needs separate compatibility evidence.
* The coverage clock starts with the first successful enabled daily capture. Earliest readiness is that start plus six calendar months, subject to complete-window/90%/100-observation checks; an incompatible method reset moves the estimate. Retained constituents can re-run compatible calculations, not invent missing chain alternatives.
* Split/corporate-action ambiguity is visible; known inconsistent bars cannot feed drawdown/RV/shelf eligibility. Label price-return volatility and bar-based volume approximation.
* Use `tests/test_scanner.py` for fixed OHLCV transformations, interpolation/no-extrapolation, rank-versus-percentile and sparse/constant history. Run transformations for real; fake only data-access/time boundaries.

References:
* [.copilot-tracking/research/2026-11-30/swings-research.md](../../research/2026-11-30/swings-research.md): F6-F8, W3/W7/W18-W20 and warm-up decision.

Dependencies:
* P03-T01.

<!-- rpi:task id=P03-T03 -->
#### [x] P03-T03: Explain washout screening and standard-call candidates

Goals:
* Each watchlist scan gives reproducible pass/fail/unavailable reasons and a bounded list of candidates, never a forced recommendation.

Requirements:
* FR-005, FR-006, FR-007; NFR-002, NFR-003, NFR-007; research F5-F8, D7-D9.
* Default washout is current session spot versus the close two sessions earlier, return at most -7%; the IV filter is six-month rank at least 80, not an interchangeable percentile threshold.
* Exclude an equity with earnings in the next seven calendar days unless the user's explicit override is saved; unknown/stale earnings also excludes it. Show partial filter results while history warms.
* Candidate calls require 30-45 calendar DTE, local model delta 0.58-0.68, and positive bid/ask with `(ask-bid)/mid < 0.05`, supported standard identity/multiplier and acceptable synchronized quotes. Respect no-match, missing-tenor and missing-metadata outcomes.
* Show the indicative entry midpoint and +15%/+25% suggested exit premiums based on it, alongside bid/ask and assumptions. Apply a verified price increment when known; otherwise identify the entry as not order-ready rather than inventing a tradable tick.

Details:
* Start with the requested watchlist `NVDA`, `AMD`, `CRWV`, `SPY`, `AAPL`, `MSFT` as editable configuration, not loaded holdings. Expose all strategy thresholds as named settings with conservative validation. The non-designated `CRWV` class uses the generic Cboe equity regular/expiry close; the current explicit extended-hours designation list does not include it.
* The supplied 0.62-delta idea is represented by the band, with closest-to-0.62 ranking and spread then contract identity as deterministic ties; do not add an allocation/order-sizing engine.
* Extend `tests/test_scanner.py` for two-session reference semantics, inclusive/exclusive threshold edges, earnings states, candidate ranking and no-match. These are rule-semantics tests, not backtests or evidence of profitability.

References:
* [.copilot-tracking/research/2026-11-30/swings-research.md](../../research/2026-11-30/swings-research.md): F5-F8 and supplied strategy interpretation.

Dependencies:
* P03-T02.

<!-- rpi:phase id=P04 -->
### [x] P04: Deliver the private UI and unattended alert lifecycle

Goals:
* The user can manage positions and understand the monitor while one background loop creates durable, non-spamming alert events.

Dependencies:
* P03.

Changes in the map: completes Web app and adds Monitor and sender's scheduling/outbox behavior.

<!-- rpi:task id=P04-T01 -->
#### [x] P04-T01: Provide authenticated position, watchlist, and diagnostic workflows

Goals:
* Mobile and desktop users can enter/edit/close positions, configure rules and review dated analytics without exposing portfolio state anonymously.

Requirements:
* FR-001, FR-003-FR-007, FR-010; NFR-001, NFR-002, NFR-003, NFR-007; research F1, F5-F8, D7-D8.
* Protect all position, scanner, settings, diagnostics and export-like responses with single-user authentication. Use a password hash, expiring secure HttpOnly/SameSite sessions, logout invalidation, login throttling, and CSRF on mutations; no GET mutation.
* Unauthenticated `/healthz` is private-network-only and contains no symbols, positions, secrets or delivery content; create no Internet-facing router. A LAN/Tailscale allowlist does not replace login for user data.
* Separate non-sensitive `/readyz` reports local-store/background-loop/provider-job readiness: expected closed, empty or deliberately paused states remain `200`; failed expected work or a dead loop is `503`. Detailed causes and quote/position data stay behind authenticated diagnostics. It is not the container or promotion liveness path.
* Missing/stale data, European-model limitations, units, delayed sandbox mode and alert-disabled state remain visible; preserve saved positions during upstream failures.

Details:
* Server-rendered pages keep the initial frontend small. Use labeled controls, keyboard-operable workflows, semantic tables/status text, non-color-only warnings and a usable narrow viewport.
* Default forms accept only standard long calls/puts, positive integer quantity and positive known cost. Reject unsupported/adjusted contracts explicitly. No account sync, order button or LLM action is added.
* Explain +15%/+25% profit targets, premium-loss floor, separate underlying technical stop, and configurable 14-calendar-DTE reminder; show observed/estimated values distinctly.
* `tests/test_web.py` covers unauthenticated access, session/CSRF failures, form errors and persisted position lifecycle, and a minimal render/error state. P06 owns manual/browser keyboard and narrow-viewport evidence; no separate frontend framework is required.

References:
* [.copilot-tracking/research/2026-11-30/swings-research.md](../../research/2026-11-30/swings-research.md): F1, F5-F8, C8.
* [../homelab/hosts/platform-50/traefik/dynamic/private-only.yml](../../../../homelab/hosts/platform-50/traefik/dynamic/private-only.yml): network boundary, not identity.

Dependencies:
* P03-T03.

<!-- rpi:task id=P04-T02 -->
#### [x] P04-T02: Persist scheduled runs, threshold episodes, and the outbox

Goals:
* Monitoring continues without an open browser and recovers safely from restarts, missed sessions and stale data.

Requirements:
* FR-008, FR-009, FR-010; NFR-002, NFR-004-NFR-007; research F4, F7, D4, D7.
* Default monitoring interval is ten minutes, configurable within 5-15 minutes during supported sessions; scanner cadence is P02-T02's close-minus-15-minute schedule. Staging is unscheduled unless explicitly enabled.
* One active process owns jobs; persisted `(job, session)` completion identity and the instance guard prevent duplicate runs. Restart never replays every missed polling tick or generates historical price crossings.
* Fresh bid-side indicative value triggers profit/premium-loss rules; a midpoint-only crossing cannot trigger a sell-target event. Underlying technical stop and DTE reminder are separate rule kinds.
* For a saved position, target premium is `entry_cost_per_share * (1 + target_fraction)` and loss floor is `entry_cost_per_share * (1 - loss_fraction)`; compare the eligible bid to those levels. An intentional cost/rule edit increments its rule version and invalidates obsolete unsent events.
* Persist rule version, episode and event identity transactionally. Re-arm price rules only after a two-percentage-point-of-basis recovery beyond their threshold by default; technical-stop hysteresis uses its underlying level. DTE reminders fire once per rule version, including a position newly entered inside the threshold.

Details:
* A first valid observation already beyond a threshold may create one clearly labeled current-condition event, not an invented prior crossing. Invalid, stale, closed-session or zero-bid/illiquid quotes cannot be substituted with last trade or modeled prices; surface why price monitoring is unavailable.
* Position closure/rule disablement invalidates unsent related price events. Default expiry is 30 minutes for price events and 24 hours for still-relevant DTE reminders. Recheck position/rule version and expiry before every send.
* Persist job success/failure, last usable observation and oldest outbox age; expose a private diagnostics page and a non-sensitive monitor-readiness result. A stopped loop is degraded even when HTTP liveness passes.
* `tests/test_monitor.py` uses frozen clocks and a real temporary store for restart, missed-run, concurrent/duplicate, crossing/re-arm, stale-data suppression and outbox-transaction behavior. No test waits ten minutes or sends a real message.

Guidance:
* Use [src/swings/state.py](../../../src/swings/state.py) `Store.transaction` and existing `jobs`, `rule_state` and immutable-body `outbox` tables; do not introduce a second scheduler store.
* [src/swings/runtime.py](../../../src/swings/runtime.py) `Runtime.expected_jobs(now)` now supplies both dispatch and monitor-readiness identities; keep position/watchlist session-envelope changes in this shared boundary.

References:
* [.copilot-tracking/research/2026-11-30/swings-research.md](../../research/2026-11-30/swings-research.md): F4/F7, E1 midpoint example, W5/W13.

Dependencies:
* P04-T01.

<!-- rpi:phase id=P05 -->
### [x] P05: Make Hermes notification receipt safe to retry

Goals:
* Failed Discord sends remain retryable and persisted receipts, rather than a generic HTTP 200, determine delivery status.

Dependencies:
* P04; ownership of the focused Hermes source change is within the requested integration scope. Actual route/secrets/channel activation remains P06 operator work.

Changes in the map: completes Monitor and sender delivery and changes Webhook receiver.

<!-- rpi:task id=P05-T01 -->
#### [x] P05-T01: Harden the receiver's opt-in deliver-only receipt semantics

Goals:
* The Swings route can survive a known failed send, concurrent retries and receiver restart without silently acknowledging a lost alert.

Requirements:
* FR-009; NFR-001, NFR-004, NFR-006, NFR-007; research F3-F4, D4.
* Scope durable behavior to an explicitly enabled deliver-only route. Preserve existing non-opted-in agent, dynamic-route, HMAC and rate-limit contracts; no full gateway rewrite or deployment-hook impersonation.
* Before edits, inspect repository instructions/worktree status and record the actual base revision. Develop in an isolated worktree/environment, not the running gateway checkout; preserve unrelated changes and stop the affected work if overlapping local changes need owner reconciliation. Canonical-source references below are locators, not permission to modify a live installation.
* Use a receiver-local persistent receipt store keyed by `(route, request_id)` and payload digest. Same-ID/different-body is a conflict; one in-flight attempt per key is allowed. Known failed sends remain retryable; a delivered receipt survives restart and is retained at least seven days.
* This is the new Swings-specific acknowledgment contract: `200` with `schema_version=1`, `status=delivered` and matching `event_id` proves a persisted delivered receipt; a duplicate of that receipt returns the same fields with `duplicate=true`. `202 status=pending` is not delivered. Known transient send failure returns `502 status=retryable_failure`; conflict is `409`. All opted-in responses carry the protocol version and event ID when a valid ID was received. Legacy `200 status=duplicate` is never sufficient.
* Delivered response shape is contractual; this event ID is illustrative:

```json
{"schema_version": 1, "status": "delivered", "event_id": "production:123e4567-e89b-42d3-a456-426614174000", "duplicate": false}
```

* A crash after Discord acceptance but before receipt commit is explicitly uncertain and may cause a duplicate on retry. Do not promise exactly-once delivery or treat every uncertain send as a known failure.

Details:
* Modify the canonical gateway source, not a copied handler in Swings. A private writable Hermes-local database is sufficient; do not share the NAS database or add a new public service.
* Durable in-flight leases coordinate bounded send deadlines, concurrent requests and restart recovery; expose uncertain state. Swings remains retry owner, so no second independent receiver retry queue is required.
* Authenticate before accepting a receipt. The opted-in route requires `X-Request-ID` matching body `event_id`, and uses it instead of `X-GitHub-Delivery`; check durable state before the legacy memory cache. “Caller ID” means this request identity, not a new unimplemented caller field.
* Signed malformed/schema/identity failures return `400`; exceeded body/text limits return `413`; expired events return `410 status=expired`, without sending. Keep `401` authentication and `429` rate behavior. Opted-in pending/transient responses provide `Retry-After` when known. Ignore caller-supplied destinations and never invoke an agent; old generic payloads/routes remain unchanged.
* Extend the existing deliver-only module within its eight-definition budget for research E2's retry, durable duplicate/concurrency/conflict/uncertain recovery, plus parameterized bad-signature, missing/mismatched ID, malformed/oversize/text/expiry, fixed-target and opt-in-isolation cases. Keep existing tests; adjust only new opted-in expectations.
* Record the interpreter/revision and a baseline before changing receiver code, then run `uv run --no-sync bash scripts/run_tests.sh -j 2 tests/gateway/test_webhook_deliver_only.py tests/gateway/test_webhook_signature_rate_limit.py tests/gateway/test_webhook_adapter.py tests/gateway/test_webhook_dynamic_routes.py` in that isolated Hermes project environment. This uses the repository-mandated hermetic per-file wrapper rather than bypassing it with direct pytest. Resolve missing development dependencies there, never in the running installation. Any unrelated baseline failure is recorded, not silently attributed to the patch.
* Operator deployment records previous/new gateway revisions, a consistent receipt-store backup and protected route-configuration recovery path. After restart verify gateway health and non-sending readiness/auth rejection for previously configured generic routes, without exercising the distinct deployment hook or invoking agents.
* Gateway rollback first pauses Swings sending, then restores the previous gateway/configuration while disabling the incompatible Swings route; preserve the receipt store/outbox for later reconciliation. Only re-enable Swings after the durable contract passes again. A source patch or green unit test is not runtime installation proof.

References:
* [../../.hermes/hermes-agent/gateway/platforms/webhook.py](../../../../../.hermes/hermes-agent/gateway/platforms/webhook.py): C6 actual handler and current pre-send memory cache.
* [../../.hermes/hermes-agent/tests/gateway/test_webhook_deliver_only.py](../../../../../.hermes/hermes-agent/tests/gateway/test_webhook_deliver_only.py): canonical tests to extend.
* [../../.hermes/hermes-agent/tests/gateway/test_webhook_signature_rate_limit.py](../../../../../.hermes/hermes-agent/tests/gateway/test_webhook_signature_rate_limit.py): existing authentication/rate regressions.
* [.copilot-tracking/research/2026-11-30/swings-research.md](../../research/2026-11-30/swings-research.md): F3-F4 and E2.

Dependencies:
* P04-T02.

<!-- rpi:task id=P05-T02 -->
#### [x] P05-T02: Send immutable signed events and expose delivery outcomes

Goals:
* Swings retries the same logical event safely, distinguishes pending/failed/delivered status, and never enables a silent alternate channel.

Requirements:
* FR-009, FR-010; NFR-001, NFR-004, NFR-006, NFR-007; research F3-F4, F8, D4, D10.
* Production proposes `POST /webhooks/swings-alerts`; optional staged testing proposes `/webhooks/swings-alerts-staging`. Neither is currently provisioned. Use private TLS, an independent secret and fixed target per route, exact stored request bytes, hex HMAC-SHA256 in `X-Webhook-Signature`, and stable `X-Request-ID`.
* The binding version-1 JSON body contains `schema_version`, `event_id`, `occurred_at`, `expires_at`, `environment`, and sanitized `text`. Its ID must match the request header. Maximum body is 8 KiB and text 1,800 UTF-16 code units, within Discord's message limit.
* Body field names/types are contractual. Values below illustrate a synthetic event, not replayable test credentials or actual position content; real tests generate current timestamps and a new ID:

```json
{
  "schema_version": 1,
  "event_id": "production:123e4567-e89b-42d3-a456-426614174000",
  "occurred_at": "2026-11-30T20:45:00Z",
  "expires_at": "2026-11-30T21:15:00Z",
  "environment": "production",
  "text": "Synthetic integration check; no position data."
}
```

* Treat only P05-T01's matching delivered receipt as delivery. Preserve pending, transient, terminal, expired, dead-letter and uncertain states; a malformed/mismatched/legacy acknowledgment cannot clear the outbox.
* Dispatch due outbox work independently of ten-minute market polls, with a five-second maximum idle dispatch interval. Use exponential delays from two seconds capped at five minutes with jitter, up to eight attempts before expiry; honor retry guidance when present and use this fallback when absent. Longer server guidance may expire an event rather than force eight attempts. Authentication/configuration failures suspend visibly; permanent validation/conflict responses are terminal.

Details:
* Save the exact serialized body once; retrying the same ID with regenerated timestamps would correctly conflict. Match acknowledgment event ID and protocol version/capability before enabling live delivery.
* Use environment-prefixed random event IDs, such as `production:<uuid>`; validate body environment against the configured route before receipt lookup/send. Staging must not authenticate against or use the production route/target.
* Binding runtime names: `SWINGS_ENV`, `SWINGS_POLLING_ENABLED`, `SWINGS_NOTIFICATIONS_ENABLED`, `SWINGS_PASSWORD_HASH`, `SWINGS_SESSION_SECRET`, `TRADIER_API_KEY`, validated `TRADIER_API_BASE_URL`, `SWINGS_HERMES_URL`, `SWINGS_HERMES_HMAC_SECRET` and optional `SWINGS_HERMES_CA_FILE`. Trust system CAs or the explicit operator-managed CA file; never disable TLS verification.
* Each tier has its own password/session and HMAC values in protected Swings runtime configuration. The matching route receives only its HMAC on Hermes; bot credentials remain there. Operator bootstrap uses an app-owned password-hash helper with hidden terminal input, no password in argv/history/logs, and protected output; document password/session/HMAC rotation without touching TradingAgents state. The market token is the deliberately reused exception.
* Fixed receiver-side Discord channel, literal template, no tool/skill dispatch and no caller-selected destination. Suppress mention syntax/user/role/everyone pings and links from user text; use capped structured values, source/as-of time and a private app reference. Do not include full holdings, credentials or message bodies in operational logs.
* Outbound allowlist: environment/event ID, symbol, option side/strike/expiry, rule label/threshold, indicative observed price, provider/as-of, and a static private app link. Exclude quantity, entered cost, portfolio totals/P&L, freeform notes and user-provided URLs. The fixed `deliver_extra` target contains no payload/template placeholders.
* Notifications remain off until P06 records the provisioned receiver contract and one deliberate synthetic end-to-end send. UI retry cannot silently bypass event expiry or send to an unconfigured SMS/email transport.
* `tests/test_notifications.py` owns signature exact bytes, acknowledgment classification, independent due-retry timing/expiry, default-disabled behavior and parameterized user/role/everyone/link sanitization. Each repository's default CI tests its side independently; neither imports an uninstalled sibling checkout.
* Before P05-T02 completes, run one explicitly enabled contract case using the existing receiver module's aiohttp `TestServer`/fake-target pattern and the real Swings sender. Use an isolated disposable development environment containing both packages, temporary Hermes state, and loopback/test-only transport; never modify the running Hermes environment. An optional import inside that case is skipped in default CI. Record the exact command and package revisions; missing worktrees are an explicit integration blocker, not silent skipped evidence.

Guidance:
* [src/swings/runtime.py](../../../src/swings/runtime.py) owns the independent five-second `dispatch` callback. Reuse [src/swings/monitor.py](../../../src/swings/monitor.py) immutable version-1 bodies, `expire_events` and `event_relevance` for send-time invalidation rather than regenerating events.
* Isolated canonical Hermes worktree [.dependencies/hermes-agent/](../../../.dependencies/hermes-agent/) uses route keys `durable_receipts: true`, tier `environment`, literal `prompt: "{text}"`, genuine HMAC secret and fixed numeric Discord `deliver_extra.chat_id` (optional fixed `thread_id`). Receipts live at profile-aware `HERMES_HOME/webhook_receipts.db`. Extend its existing deliver-only module with the eighth and final test definition for the explicitly enabled sender/receiver contract case.

| Tier | Proposed route | Allowed body environment | Destination and enablement |
|---|---|---|---|
| Production | `/webhooks/swings-alerts` | `production` | Operator-confirmed private target; disabled until acceptance |
| Staging | `/webhooks/swings-alerts-staging` | `staging` | Explicit isolated test target; no scheduled sends, deliberate test only |

References:
* [.copilot-tracking/research/2026-11-30/swings-research.md](../../research/2026-11-30/swings-research.md): F3-F4, F8, C6/C10, W14 and D4/D10.
* [../../.hermes/hermes-agent/gateway/platforms/discord.py](../../../../../.hermes/hermes-agent/gateway/platforms/discord.py): current mention defaults do not suppress every mention kind.
* [../homelab/docs/HERMES-WEBHOOK-RECEIVER.md](../../../../homelab/docs/HERMES-WEBHOOK-RECEIVER.md): different deployment-only endpoint; keep separate.

Dependencies:
* P05-T01.

<!-- rpi:phase id=P06 -->
### [ ] P06: Package, stage, and gate homelab production activation

Goals:
* Reproducible code and repository configuration reach isolated staging first; production claims require actual operator acceptance and recoverable state.

Dependencies:
* P05.

Changes in the map: adds Swings deployment, including image CI, private routing, declarative monitoring and operator procedures.

<!-- rpi:task id=P06-T01 -->
#### [x] P06-T01: Define disabled private stacks, monitoring, and recovery procedures

Goals:
* Homelab has reviewable Swings staging/production definitions and exact operator bootstrap/restore instructions without prematurely enabling them.

Requirements:
* FR-010; NFR-001, NFR-004, NFR-005, NFR-008; research F1, F3-F4, D3-D4.
* ADR 0001 C1-C5 ([../homelab/docs/planning/adrs/0001-adopt-gatus-discord-and-healthchecks-for-monitoring.md](../../../../homelab/docs/planning/adrs/0001-adopt-gatus-discord-and-healthchecks-for-monitoring.md)): private access, SOPS/root-only secrets, outbound alerting, no public ingress, no unjustified monitoring stack.
* Separate `swings` / `swings-staging` appdata, session/HMAC secrets and alert state; both stacks start `.deploy-disabled`. Production and staging both attach `private-only`, with app login retained.
* Use `/healthz` for the canonical Gatus liveness/promotion contract and separate `/readyz` for monitor state. Retain `gatus-exempt: pending-enable` for disabled production and the staging exemption; add no premature probe. Any additional readiness check starts only after enable, with expected closed/paused behavior.
* Treat generated `apps.json` as generated output. No edits to generator/promotion semantics or unrelated stacks are required.

Details:
* Fetch/check homelab status, preserve unrelated edits, and branch from current `origin/main` as its instructions require. From the named homelab checkout, first dry-run `sh scripts/new-app.sh swings --container-port 8080 --health-path /healthz --needs-secrets --staging --no-auth --app-repo /home/babeln/Workspace/swings --dry-run`; then generate without `--dry-run` after inspecting outputs. Omit `--port` so the generator allocates free production/staging host ports from current inventory; record the chosen pair.
* Canonical outputs are disabled NAS tier Compose files, private platform routes, Glance/inventory/service documentation, and the initial source-CI template. `--needs-secrets` enables the protected env-file contract. No host starts and no active Gatus endpoint is added by scaffolding.
* Inject Tradier by established variable name through Swings-specific SOPS/root-only runtime material. Do not mount TradingAgents' environment/holdings, Hermes home, or bot token. Keep live polling off in staging and production notifications off until acceptance.
* `README.md` and `docs/OPERATIONS.md` cover local run, defaults/units/model limits, provider diagnostics without token output, upgrade/migrate, pause/retry/expiry, backup/restore and rollback. Backup includes SQLite-consistent snapshots and Hermes receipt state; do not rely on an untested directory copy.
* Homelab validation uses `sh scripts/gen-app-manifest.sh`, then `sh scripts/dr-drill.sh --role repo --strict`; retain sensitivity/schema checks owned by that harness. Compose rendering uses placeholders and must not echo expanded secrets. Prepare the scoped commit/push and operator PR/merge handoff; do not open/merge it as an agent.
* Extend the existing state test for restore correctness rather than adding a second suite. Define consistent snapshot/recovery ownership and have the operator confirm the actual backup job/destination includes those artifacts; do not infer coverage from a volume label. Browser/staging-runtime evidence belongs to P06-T03, after enable.

Guidance:
* [src/swings/cli.py](../../../src/swings/cli.py) now provides explicit `notification-test --confirm-rights --confirm-private-audience` and a separate `notification-accept --event-id ID --confirm-visible --confirm-rights --confirm-private-audience`. The database must not concurrently be owned by the web server; receiver URL/HMAC/session/CA changes invalidate acceptance. Retrying a synthetic probe uses `notification-test --event-id ID`, preserving its immutable body and due/expiry limits.
* Isolated Hermes branch `feat/swings-durable-receipts` is committed at `b485d08151086f97c48e3a7f398fdc7b1152099f`, based on `d8cad49f1c84c67bb0b153db101e33b79a6bab62`. Package a scoped patch for operator installation; do not update the running checkout. Sender implementation source snapshot is local Swings commit `660412ca6910ccf4308559000a493d6036203647`.

References:
* [../homelab/AGENTS.md](../../../../homelab/AGENTS.md): agent/operator authority and source-versus-runtime distinction.
* [../homelab/scripts/new-app.sh](../../../../homelab/scripts/new-app.sh): generator and privacy behavior.
* [../homelab/scripts/promote-app.sh](../../../../homelab/scripts/promote-app.sh): explicit promotion.
* [../homelab/scripts/dr-drill.sh](../../../../homelab/scripts/dr-drill.sh): existing repository checks.
* [../homelab/docs/ONBOARDING.md](../../../../homelab/docs/ONBOARDING.md): bootstrap gates.
* [.copilot-tracking/research/2026-11-30/swings-research.md](../../research/2026-11-30/swings-research.md): F1/F4, C8-C9, W12.

Dependencies:
* P05-T02.

<!-- rpi:task id=P06-T02 -->
#### [ ] P06-T02: Build one immutable application image through gated source CI

Goals:
* A validated source revision produces a compatible image and updates only an already-existing staging pin.

Requirements:
* NFR-001, NFR-003, NFR-007, NFR-008; research F1, D3.
* Container listens on `$PORT` (default `8080`), runs as uid 1000 with read-only root and writable `/data`/`/tmp`, declares health, and starts exactly one application process whose lifespan owns monitoring/sending.
* Use `/healthz` for Docker HEALTHCHECK, generator/Compose health metadata, promotion and canonical Gatus liveness, never authenticated `/` or `/readyz`.
* Build/publish depends on a successful CI check job. Publish only immutable revision tags and update exactly one existing staging pin; no separate web/worker image lines, `latest`, SSH credentials or automatic production promotion.
* ADR 0001 C2/C4/C5 ([../homelab/docs/planning/adrs/0001-adopt-gatus-discord-and-healthchecks-for-monitoring.md](../../../../homelab/docs/planning/adrs/0001-adopt-gatus-discord-and-healthchecks-for-monitoring.md)): protected secrets, no public ingress or new metrics-scale stack.

Details:
* Add `Dockerfile`/`.dockerignore` and extend the source workflow generated in P06-T01. A check job restores the frozen uv environment and runs Ruff, format check, mypy and pytest; the build job explicitly `needs` that job. Keep existing secret preflight, immutable push and generated-manifest-aware staging-pin behavior.
* Use the template's existing Forgejo CI/DinD environment for build and read-only/non-root container smoke; do not assume Docker is installed on the current workstation. A local Docker-capable development environment may provide the same preliminary evidence.
* Offline smoke has **no `TRADIER_API_KEY`**, polling and notifications off, and throwaway authentication/session values. Verify `/healthz`, visible provider-not-configured state and synthetic persisted state across restart without external data calls. There is no undefined fixture provider mode.
* Verify image layers/build context exclude secrets, private data and test artifacts. Pin runtime Python/base image and uv tooling consistently with P01. The operator owns repository/registry bootstrap; missing runner or merge evidence leaves publication pending.

Guidance:
* Local source revision `03bfc170a343a9151ff2ad41c8c84eadcd5c31dd` produces verified local image `swings:03bfc170`; [scripts/container-smoke.py](../../../scripts/container-smoke.py) exercises actual offline HTTP, containment, process ownership, restart and snapshot/restore. Local context/layer and isolated workflow-pin checks passed; these do not replace the required source-main CI run after scaffold merge.
* After applicable Review fixes, the uncommitted seven-file candidate on that base passed 105 cases/static checks and built local image `swings:rv-fixes-20261130`, ID `sha256:ef0f83477506a1860a8b7681e50d83262fb4a0aaafc606bc53680da39eb3d6b3`. Shared-disk exhaustion blocked the default volume venue; unchanged smoke assertions passed with a private temporary local bind backing, including restart/restore. This is not a new immutable source revision or actual CI publication.

References:
* [../homelab/services/_template/build-deploy-staging.yml](../../../../homelab/services/_template/build-deploy-staging.yml): CI venue, protected DinD and one-pin staging logic.
* [../homelab/services/_template/README.md](../../../../homelab/services/_template/README.md): container contract.
* [.copilot-tracking/research/2026-11-30/swings-research.md](../../research/2026-11-30/swings-research.md): F1, C9, W16.

Dependencies:
* P06-T01.
* Operator merges the disabled homelab scaffold before the first source `main` publication/pin run. Until then only local/check-only work is eligible; do not run a first pipeline against a nonexistent staging stack.

<!-- rpi:task id=P06-T03 -->
#### [ ] P06-T03: Record operator-controlled capability, delivery, and rollout evidence

Goals:
* Production is called active only after the actual private app, data feed, receiver, alerts and recovery path have been demonstrated.

Requirements:
* FR-002-FR-010; NFR-001-NFR-008; research F1, F3-F8, D4, D6, D9-D10.
* ADR 0001 C1-C5 ([../homelab/docs/planning/adrs/0001-adopt-gatus-discord-and-healthchecks-for-monitoring.md](../../../../homelab/docs/planning/adrs/0001-adopt-gatus-discord-and-healthchecks-for-monitoring.md)): retain the established private/protected/outbound monitoring boundaries during activation.
* Operator gates are not agent-completed by inference: repository/registry access and Forgejo merge, NAS appdata ownership/secrets, gateway version and durable route, private HTTPS reachability, fixed channel permission, image existence, and actual host revision/convergence.
* Opt-in authenticated validation is limited to read-only market data, confirming production/sandbox and stock/options freshness. No profile/account/order calls or credential output; unverified historical IV/earnings remain visibly unavailable, not a reason to fake a full scan.
* Before enable, the operator confirms the destination's intended private audience and applicable Tradier personal-display/derived-notification rights. Do not assume a key or a channel permission authorizes redistribution; unresolved audience/use rights keep sending disabled without blocking local calculators.
* One deliberate synthetic test proves NAS-to-Hermes-to-Discord receipt and visible message before notifications are enabled. Verify failed-send recovery and replay with local/mocked tests, not repeated real messages.

Details:
* Provide exact runbook commands against the final generated files, with correct platform/NAS `sudo` forms from the repository. Agents do not SSH to `.50` or `.69`, open/merge Forgejo PRs, restart protected services or decrypt secrets.
* Confirm the disabled scaffold merge exists before the first source-main image/pin pipeline. Review changed homelab paths and expected path-filtered NAS/platform convergence before each merge; no unrelated pending changes may hitchhike.
* Use canonical `enable-stack` for staging only after its image/appdata/secrets gates, then prove offline not-configured behavior with polling/notifications off. A bounded live read may use the reused production token only when explicitly enabled by the operator; no automatic stage poller shares its quota.
* After staging actually responds, record keyboard/narrow-viewport and anonymous-data browser evidence alongside authenticated CRUD, model display, timestamps, closed/fresh/stale states, restart/restore and backlog visibility. Record versions/times, not holdings or message bodies.
* Run P02-T02's bounded capability diagnostic with explicit operator opt-in, saving only its sanitized receipt/configuration identity and pass/fail. An after-hours deployment waits for an open session before live-price alerts pass; fresh provider Greeks are not required for local model calculations.
* Deliberately promote the accepted immutable image, then use canonical production enable so Gatus replaces its pending-enable exemption with the real `/healthz` probe. Verify changed host revisions/convergence and private route before enabling scheduled work; do not manually delete markers and leave monitoring inconsistent.
* Staging never shares production positions or sends automatic production alerts. Only the first successful enabled production capture starts historical coverage; IV-filter eligibility can remain warming while calculators and position monitoring operate.
* If operator evidence is unavailable, implementation stops with this task pending and a precise handoff; report code complete/deployment pending, not fully deployed. Compatible historical-IV warm-up may legitimately remain in progress after core app activation, while full IV-filter scanner eligibility stays gated.

Guidance:
* [docs/OPERATIONS.md](../../../docs/OPERATIONS.md) contains exact ordered bootstrap, diagnostic, synthetic test/acceptance, snapshot/restore, promote/enable and host-proof commands, plus measured synthetic sizing and live-volume limitations. Both generated disabled tier definitions and private routes are committed locally in [.dependencies/homelab/](../../../.dependencies/homelab/) on `feat/swings-private-stacks`, revision `6a1da65752bd70f52e3fd422045f6d8d9caf2672`, ports `8185`/`8186`; the operator must push/review/merge before source-main publication.
* [integrations/hermes/swings-receipts.patch](../../../integrations/hermes/swings-receipts.patch) matches isolated Hermes revision `b485d08151086f97c48e3a7f398fdc7b1152099f`. Installation, private target and receipt backup are not performed by shipping this patch.

References:
* [../homelab/AGENTS.md](../../../../homelab/AGENTS.md): exact prohibited agent actions and required host proof.
* [../homelab/docs/ONBOARDING.md](../../../../homelab/docs/ONBOARDING.md): image/appdata/secrets/enablement gates.
* [.copilot-tracking/research/2026-11-30/swings-research.md](../../research/2026-11-30/swings-research.md): F3-F4/F8, H1 and unresolved deployment-only settings.

Dependencies:
* P06-T02.

## User Decisions and Requirements

### Confirmed User Direction

* Plan the app described in the supplied options pipeline: IV inversion, Greeks, dated forward scenarios, target/stop/DTE alerts, price-memory/volatility scanner, and watchlist/position UI.
* Integrate with the existing homelab web-app deployment and Hermes Discord notifications.
* Reuse the Tradier API credential already used by TradingAgents. The credential itself stays out of artifacts, source, logs, prompts, and tool output.
* SMS or email may be set up if needed; Discord/Hermes remains the requested primary path.
* The standalone implementation invocation authorizes local source implementation of the full plan. Deployment, trades, channel activation, holdings inspection and broker-account access remain excluded or operator-controlled.
* The subsequent standalone `/rpi-implement` invocation resumes applicable `RV-001` through `RV-004` findings from [.copilot-tracking/reviews/logs/2026-11-30/swings-review.md](../../reviews/logs/2026-11-30/swings-review.md) as ordinary work against existing requirements. No narrower scope or deployment authorization was given; the prior review remains an unchanged historical assessment.
* On 2026-12-01 the user requested fixes, commit and push. The application and disabled scaffold were published on feature branches because source-main publication would otherwise precede the required scaffold merge.

### Planning Decisions and Feedback

| Group | Decision or feedback item | Status | Owner | Rationale or input needed | Evidence | Planning impact |
|---|---|---|---|---|---|---|
| D11 | Tradier is primary, with independently protected reuse of the existing token | Confirmed | User / agent | User selects provider; source names/config conventions are verified without reading a key | Research F8/D9, current prompt | P02-T01; no silent yfinance fallback or full TradingAgents dependency |
| D12 | SMS/email stays optional follow-up | Resolved | Agent under autopilot | Requested Hermes path is viable after hardening; no second-channel objective, recipient or paid enrollment is established | Research F4/F8/D10 | P05-T02 and follow-up only; no automatic alternative sends |
| D13 | Independent deterministic FastAPI/SQLite app, one active process and standard long options | Resolved | Agent under autopilot | Fits NAS single-pin flow and avoids model/private-portfolio coupling | Research F1-F2/D3/D8 | P01, P04, P06 |
| D14 | Collect comparable historical IV; fail closed on insufficient history or earnings | Resolved | Agent under autopilot | Current Tradier interfaces do not establish backfill or earnings source | Research F6/F8 | P02-T02, P03-T02/T03; immediate partial scan explanations, not fabricated eligibility |
| D15 | Five calendar days by default, explicit trading-session alternative; BSM with dated r/q | Resolved | Agent under autopilot | Matches supplied reference horizon while correcting expiry/floor semantics | Research F5/F7/D7 | P03-T01; show European approximation and independent provider Greeks |
| D16 | Harden an opt-in Hermes deliver-only route before activation | Resolved | Agent under autopilot | Reproduced retry-loss defect cannot be fixed by a sender workaround; preserve unrelated routes | Research F3-F4/D4 | P05; persistent receipts, at-least-once uncertainty, no exactly-once claim |
| D17 | Private network plus app login; isolated disabled staging/production | Resolved | Agent under autopilot | Scaffold middleware is a network filter, not identity; production default must be corrected explicitly | Research F1/C8, ADR 0001 C1-C4 | P04-T01, P06-T01/T03 |
| D18 | Exact token capabilities, channel/audience/use rights and host activation remain operator gates | Deferred release settings, not planning blockers | Operator | No credential/private config inspected; no recipient/right is invented; agents lack NAS/platform SSH/Forgejo-merge authority | Research F1/F3/F8, homelab instructions; PC-009 | P06-T03 stays pending until sanitized capability and intended-audience/rights evidence exists |
| D19 | Data-quality and strategy defaults are configurable engineering choices, not validated trading thresholds | Resolved | Agent under autopilot | Numerical correctness does not demonstrate profitability or universal feed latency | Research F5-F8/D7 | P02-P04; frozen-clock/semantic tests and explicit UI assumptions |
| D20 | Keep seven-month daily source constituents, but not every full intraday chain | Resolved | Agent under autopilot | Protect the expensive comparable-IV warm-up while bounding storage; complete-chain replay beyond seven days is not promised | PC-004; research F6/F8 | P01-T02/P03-T02; incompatible unreconstructable history starts a new version/window |

No material question needs an acknowledgment prompt. Unsupported account/provisioning choices remain explicit release gates.

## Planning Readiness and Next Step

| Field | Record |
|---|---|
| Planning execution and readiness | Complete / Ready for implementation; PC-001-PC-009 all resolved, including both High findings |
| Decision participation | Agent-owned ordinary choices under host autopilot; user direction overrides previous research recommendations |
| Blockers | No unresolved implementation-design blocker; actual account/provisioning and host checks are explicit P06-T03 release gates |
| Latest critique | [.copilot-tracking/reviews/plans/2026-11-30/swings-plan-critique.md](../../reviews/plans/2026-11-30/swings-plan-critique.md): Complete / original Revise; all nine planner corrections resolved below, no second critique |
| Relevant research | [.copilot-tracking/research/2026-11-30/swings-research.md](../../research/2026-11-30/swings-research.md) |
| Plan | `.copilot-tracking/plans/2026-11-30/swings-plan.md` |
| Changes-record role | [.copilot-tracking/changes/2026-11-30/swings-changes.md](../../changes/2026-11-30/swings-changes.md) is the current execution/validation/blocker evidence |
| Continuation owner | User, standalone invocation |
| Required gates or confirmations | Planning evidence/structure/links and critique dispositions complete; operator-controlled secrets, scaffold merge, capability/audience, receiver installation, restore and live activation remain implementation release gates |
| Implementation state and next action | RV-001 through RV-004 repairs completed; twelve local tasks checked and 105 cases/static checks passed. Earlier offline image smoke predates the final scanner-error clarification. Existing scaffold merge/publication and activation gates still block `P06-T02`/`P06-T03`; no full-plan Review handoff or mandatory repeat Review |

## Goals

* Deliver dependable, understandable options analytics and transparent data-quality status in a private web app.
* Reuse Tradier and existing homelab/Hermes operations rather than duplicating accounts or trading infrastructure.
* Make the difference between planning, local implementation, and operator-verified production activation explicit.
* Return useful calculations and partial scanner explanations immediately while unavailable historical/earnings inputs remain honest and gated.

## Scope and Non-Goals

### In Scope

* New Swings source repository, manual standard long-option positions, watchlist, pricing/scanner UI, market-aware polling, durable alert state, and homelab packaging.
* Tradier read-only market-data adapter; secure independent runtime secret injection.
* Focused Hermes reliability changes and a private fixed-target market-alert route as a cross-repository dependency.
* Focused automated checks, offline fixtures, later opt-in live-read/send acceptance, and operator rollout/restore instructions.

### Non-Goals

* Order placement or cancellation, brokerage position sync, copying TradingAgents holdings, strategy-profitability claims, multileg/short/nonstandard option support, multi-user access, and paid service enrollment.
* Refactoring the whole Hermes gateway or homelab deployment machinery.
* Production changes or account/network credential validation in this planning phase.
* Automatic historical-data purchasing/backfill, immediate six-month scanner eligibility without compatible data, paid SMS/email enrollment, a generic provider/transport framework, and large new observability infrastructure.

## Functional Requirements

* FR-001: Create/edit/close manual standard long-call/put positions and manage watchlist, dated assumptions, earnings metadata and editable alert/strategy settings; validate identity, multiplier, quantity and cost.
* FR-002: Independently configure the reused Tradier credential for allowlisted read-only market data; expose explicit provider/environment/capability status and failure reasons without accessing accounts/orders.
* FR-003: Preserve market-data provenance, quote sides/ages, trade/Greek times, contract terms, session/expiry status and unavailable states through persistence, analytics and UI.
* FR-004: Compute model-consistent IV/BSM Greeks and expiry behavior, with distinct source/model values and per-share/per-contract/position units.
* FR-005: Derive explicit two-session drawdowns, 20/60-session RV, approximate volume shelves and comparable six-month 30-day-IV rank/percentile with coverage and warm-up states.
* FR-006: Explain each scanner filter and no-match state, applying earnings, IV-history, standard-contract, 30-45 DTE, 0.58-0.68 delta and <5% spread rules before any eligible candidate claim.
* FR-007: Display dated five-day scenarios, assumptions, suggested indicative entry/exit levels, and distinct profit, premium-loss, underlying technical-stop and DTE-reminder meanings; never submit an order.
* FR-008: Run market/session-aware jobs without browser presence, recover scheduler state across restart and persist one logical rule event per episode with explicit re-arm/version handling.
* FR-009: Persist outbox events before delivery, authenticate a fixed Hermes deliver-only route and track pending/retryable/delivered/uncertain/expired/dead-letter outcomes across sender and receiver restarts.
* FR-010: Show private operational diagnostics and non-sensitive liveness/readiness, pause/disabled/closed states, last scan/data times, delivery backlog and actionable failures without discarding positions.

## Non-Functional Requirements

* NFR-001: Zero credential/holdings leakage in unauthenticated responses, tracked source, image layers or operational logs; private-only ingress plus authenticated session/CSRF controls; fixed-target signed notification scope; verify with access/redaction checks and image/config review.
* NFR-002: Zero eligible scanner/price-alert claims from failed input gates. Distinguish invalid/stale/delayed/unknown inputs and models; exercise the exact time/quote/history boundary matrix in deterministic tests.
* NFR-003: Explicit financial units, timestamp/horizon/model assumptions and finite numerical results; BSM reference values, IV round trips and independent finite differences pass documented tolerances, with expiry/discounted-bound regressions.
* NFR-004: Restart/replay preserves positions, logical alert identity and receiver receipts; transitions/outbox commit atomically, concurrent requests do not create concurrent same-ID sends, consistent backup/restore is demonstrated. Ambiguous external acceptance can duplicate, never an exactly-once promise.
* NFR-005: One active scheduler, holiday/DST/early-close correctness, ten-minute default polling and daily close-minus-15-minute scan; frozen-clock checks prove missed runs do not fabricate historical crossings and expected closed/paused state does not become an outage.
* NFR-006: Bounded request/send concurrency, timeouts, retries and retention; shared-token budgeting and actual rate guidance override local scheduling. Failure stops neither saved-state access nor explicit degraded reporting.
* NFR-007: Reproducible uv lock/build and typed/linted code; default automated checks use no external credentials/network, run real calculation/normalization logic and real temporary SQLite where state semantics matter; no correctness/profitability claim from snapshots alone.
* NFR-008: Single non-root `$PORT` image with constrained writable paths and health, exactly one image pin per stack, isolated staging, immutable staging-first delivery, explicit operator promotion and observed host-convergence evidence.

### Test and Evidence Ownership

Exact test removals: **none**. Preserve all existing Hermes and homelab tests. New tests cover introduced behavior or a reproduced defect, not constants, dependency internals or speculative future features. Limits count test definitions, not parameter rows; raise a limit only through a recorded plan update with a concrete missing behavior.

| Owner | Canonical test target | Maximum additions | Semantic coverage and evidence |
|---|---|---|---|
| P01-T01/T02; P06-T01 | `tests/test_state.py` | One module, five definitions | Safe config, migrations, atomic state/outbox, instance/restart and consistent restore using real temporary SQLite |
| P02-T01 | `tests/test_market_data.py` | One module, five definitions | Mock HTTP only; environment/endpoint/header safety, fake-token/body redaction, normalization/timestamps and error/rate handling |
| P02-T02 | `tests/test_calendar.py` | One module, four definitions | Frozen-clock session/DST/early-close, supported expiry and data/metadata eligibility boundaries |
| P03-T01 | `tests/test_pricing.py` | One module, five definitions | Real formulas, independent reference/finite differences, IV boundaries, horizon/forward-IV and cost-versus-candidate-midpoint cases |
| P03-T02/T03 | `tests/test_scanner.py` | One module, five definitions | Real deterministic transformations; shelves/RV, constant-maturity/history coverage and filter/candidate rules |
| P04-T01 | `tests/test_web.py` | One module, four definitions | Access/session/CSRF, lifecycle/form errors and missing-data rendering; later manual keyboard/mobile evidence |
| P04-T02 | `tests/test_monitor.py` | One module, four definitions | Real state with fake clock/quotes; schedule/restart, episodes/re-arm and no stale/midpoint false crossings |
| P05-T02 | `tests/test_notifications.py` | One module, four definitions | Real signing/state, fake transport; receipt/retry/expiry and mention/link sanitization matrices. Required real sender/receiver contract case lives in the existing Hermes module and is explicitly run in an isolated environment, not default CI |
| P05-T01/T02 | [../../.hermes/hermes-agent/tests/gateway/test_webhook_deliver_only.py](../../../../../.hermes/hermes-agent/tests/gateway/test_webhook_deliver_only.py) | Eight definitions in existing module including the opt-in contract case; at most one fixture helper | Failed-send retry, durable receipts/concurrency/conflict/uncertain recovery, auth/ID/size/expiry/destination validation and route isolation; existing signature/rate/agent/dynamic behavior is regression coverage |
| P06-T01/T02/T03 | Existing homelab repo harness, source CI and operator runbook | No new homelab test harness or test modules | Build/read-only container, generated manifest/private route isolation, restore, one deliberate real notification and actual staged/promotion/host evidence |

Swings maximum: eight test modules and 36 focused definitions, plus one shared `tests/conftest.py` if fixtures warrant it. Do not add a separate snapshot suite. Default `uv run pytest` excludes authenticated live reads/sends; those are opt-in operator runbook checks, not tests secretly triggered by an inherited environment.

Canonical source is `src/swings/`, migration definitions, `pyproject.toml`, container/source-CI files, and generator-owned homelab stack/config sources plus the Hermes gateway. Generated artifacts are `uv.lock` via uv, homelab `apps.json` via its existing generator, images and runtime databases; databases, source payloads, secrets, test reports and compiled output never become tracked source. New app documentation is canonical, not generated.

Implementation records command, scope and outcome in the current changes record: focused tests while changing a task; aggregate Ruff/format/type/pytest and container smoke at P06; existing focused Hermes tests after P05; existing homelab repository checks after configuration generation. Local evidence is now recorded; actual source CI and operator-owned live acceptance remain pending, not inferred from local results.

## Risks and Open Questions

| Priority | Type | Risk, question, or planning item | Affected work | Impact | Smallest action or evidence needed | Owner |
|---|---|---|---|---|---|---|
| High | Verified defect | Hermes pre-send memory dedupe loses known failed-send retries | P05-T01/T02 | Silent notification loss | Durable opted-in receipt contract and E2 regression; no activation before focused tests and operator version proof | Hermes implementer/operator |
| High | Runtime capability gate | Token environment, equity/options entitlement and actual quote timing are not inspected | P02-T01/T02, P06-T03 | Existing key may serve delayed/incomplete data | Opt-in market-only capability evidence, source/as-of and conservative live gate; never infer from key presence | Operator |
| High | Cross-repository ownership | Installed Hermes source may be locally modified or updated independently | P05-T01, P06-T03 | Patch may be overwritten or never loaded | Inspect worktree/instructions before changes; preserve unrelated edits, record exact built/installed version and restart proof | Implementer/operator |
| High | Access boundary | Production default middleware is insufficient; network privacy is not authentication | P04-T01, P06-T01/T03 | Portfolio exposure | Explicit private-only router plus login/session/CSRF and anonymous-data checks | Implementer/operator |
| Medium | Historical-data gate | No established six-month comparable IV backfill | P03-T02/T03, P06-T03 | Full IV-filter candidates unavailable at startup | Collect versioned daily observations; show coverage/partial results; request independent compatible history only if immediate readiness becomes mandatory | App owner/user |
| Medium | Metadata gap | Earnings, dividend assumptions, contract increments and exact supported expiry cutoffs need provenance | P02-T02, P03-T01/T03 | Incorrect exclusion/model/order-readiness claim | Dated manual inputs and explicit unknown/not-applicable states; verify supported instrument cutoffs before enabling | Implementer/user |
| Medium | Shared quota | TradingAgents and Swings share the same token; local budget is not reserved | P02-T01, P06-T03 | Intermittent throttling or stale scans | Batch/cache/debounce, no stage polling, obey actual headers and surface delay; do not modify TradingAgents to claim coordination | Implementer/operator |
| Medium | External delivery ambiguity | Receiver crash after Discord acceptance may duplicate | P05-T01/T02 | No atomic transaction spans Discord and both local stores | Stable visible event identity, durable uncertain state and bounded at-least-once retry; accepted residual duplicate risk | App/Hermes owner |
| Medium | Persistence/rollback | WAL-unaware backup or old image against migrated schema can corrupt recovery | P01-T02, P06-T01/T03 | State loss or replayed events | Consistent backup/restore, schema-compatible image rollback or restore from pre-upgrade backup; expire stale restored events | Operator |
| Medium | Operator authority | NAS/platform bootstrap, Forgejo merge and live channel enablement unavailable to agent | P06-T01/T02/T03 | Local code cannot prove deployment | Exact commands, required evidence and pending task; no SSH/merge/secret access workaround | Operator |
| Medium | Strategy/model limitation | American/dividend exercise differences, heuristic filters and intrapoll movement remain | P03-T01/T03, P04-T01/T02 | Correct software can still misestimate or miss levels | Model/assumption labels, no order/stop guarantees or profitability claims; empirical strategy validation outside scope | User |
| Low | Evidence/preview limitation | Tradier overview cadence/quota bodies partially render; diagram not visually previewed | P02-T01/T02, P06-T03; plan map | Operational constants/render overlap not independently confirmed | Conservative capability gates and actual headers; Mermaid syntax/text contract checked, visual preview limitation retained | Implementer/planner |

## Dependencies

* P01 establishes state/configuration; P02 validates source/session evidence; P03 owns analytics; P04 combines UI and durable jobs; P05 establishes the real retry-safe transport contract; P06 owns packaging and staged operator activation.
* Tradier token exists per user; reuse requires independent secret injection and later market-only capability acceptance, not TradingAgents source changes or private config reads.
* Six-month IV history is an ongoing data dependency, not a prerequisite to calculators or truthful partial scans. Missing earnings/tick/cutoff facts gate only the affected eligibility/output.
* Hermes receiver changes and its writable local receipt store must be installed before notification enablement. Sender-local success cannot replace that dependency.
* NAS-local appdata, private route, fixed Discord destination, SOPS/root-only secrets, repository/registry access and actual host convergence are operator-owned. No paid service or public ingress is assumed.

## Sources

* [.copilot-tracking/research/2026-11-30/swings-research.md](../../research/2026-11-30/swings-research.md): two completed cycles, F1-F8, C1-C12/W1-W22, E1-E2 and current Tradier-primary recommendation. Current provider direction supersedes original yfinance-first D5.
* Current prompt: reuse the existing Tradier key; optional SMS/email.
* Business-source quick search: no BRD/PRD/ADR in the empty Swings workspace. Searched TradingAgents and homelab Markdown/frontmatter for `brd_id`, `prd_id`, Tradier, options, alerts, monitoring and deployment titles/headings; no relevant BRD/PRD found and none supplied.
* [../homelab/docs/planning/adrs/0001-adopt-gatus-discord-and-healthchecks-for-monitoring.md](../../../../homelab/docs/planning/adrs/0001-adopt-gatus-discord-and-healthchecks-for-monitoring.md): `id: 0001`, `status: accepted`, null supersession fields; current source verified, constraints C1-C5 cited in affected P06 Requirements. It governs infrastructure monitoring, not a claim that trading messages should bypass Hermes.
* [../TradingAgents/tradingagents/dataflows/vendors/tradier.py](../../../../TradingAgents/tradingagents/dataflows/vendors/tradier.py) and [../TradingAgents/tests/test_finnhub_tradier.py](../../../../TradingAgents/tests/test_finnhub_tradier.py): existing non-secret integration and offline test conventions; no app/runtime dependency or source change planned there.
* Planning extensions: `dataops` selected for transformation/I/O separation, faithful replay, semantic validation and test ownership. The skill paraphrases the Microsoft CSE [Data and DataOps Fundamentals](https://microsoft.github.io/code-with-engineering-playbook/design/design-patterns/data-heavy-design-guidance/) and [DS/MLOps testing guidance](https://microsoft.github.io/code-with-engineering-playbook/ml-and-ai-projects/testing-data-science-and-mlops-code/); this plan applies the principles to a transactional app, not an assigned lake-tier architecture or ML-accuracy assessment. Thresholds, seven-day retention and SQLite schema choices are plan-owned, not upstream requirements.
* Other extension disposition: formal accessibility/performance/security/privacy/backlog engagements are outside this planning request; basic access, usability and reliability requirements remain explicit. `analysis-authoring` is not selected because this invocation authors a plan, not an EDA/dashboard. No external analysis tool received private source, holdings or credentials.

## Critique Disposition

* Critique setting and provenance: `standard`, skill default; no deep-critique request or skip direction.
* Critique status: `Complete`.
* Latest critique and verdict: [.copilot-tracking/reviews/plans/2026-11-30/swings-plan-critique.md](../../reviews/plans/2026-11-30/swings-plan-critique.md), initial `Revise`; Critical 0, High 2, Medium 7, Low 0.
* Earlier critiques: none.
* Limitations: read-only critique cannot prove private/live capabilities or deployment; map rendering was not previewed. Lens effort used host defaults. Its original Revise verdict is preserved; planner corrections are the readiness evidence, not an invented re-critique Pass.
* Test ownership, exact removals (`none`), maximum additions, canonical/generated targets, semantic/regression boundaries and required validation evidence are fixed in Non-Functional Requirements / Test and Evidence Ownership.

| Finding | Disposition | Action owner | Exact resolving evidence | Decision route | Plan response or residual risk |
|---|---|---|---|---|---|
| PC-001 Medium | resolved | Planner | P02-T01 redaction assertion; P05-T01/T02 rejection/status/ID, independent dispatch, sanitization and isolated aiohttp real-contract check; updated ownership table | Direct correction | Existing test budgets preserved; no live bot or sibling import in default CI |
| PC-002 Medium | resolved | Planner | P03-T01 distinguishes entry cost from unsaved candidate midpoint; P04-T02 specifies target/floor formulas and edited-rule versioning; pricing ownership includes differing-base case | Direct correction | Supplied cost-based analysis preserved; no automatic cost reset |
| PC-003 Medium | resolved | Planner | P05-T02 tier route/configuration table, per-tier password/session/HMAC bootstrap, verified TLS and environment-scoped ID/body validation | Direct correction | Stage never uses the production route; provider token reuse is intentional |
| PC-004 Medium | resolved | Planner | P01-T02 seven-month daily raw constituents versus seven-day batch limits; P03-T02 version/reset and first-capture coverage clock; summary and D20 agree | Direct correction | Full-chain reselection outside retention may require new warm-up; no fabricated repair |
| PC-005 Medium | resolved | Planner | P05-T01 isolated worktree/base precondition, exact baseline/regression modules, previous/new revision and receipt backup, non-sending old-route smoke, pause-first rollback | Direct correction | Operator-only installation/restart; old gateway cannot silently receive active Swings retries |
| PC-006 High | resolved | Planner | P01-T01 port/200 `/healthz`; P04-T01 private-only liveness and separate closed/paused-aware `/readyz`; P06 container/scaffold/promotion/Gatus path binding | Direct correction | Release wiring clarified, no architecture/scope change or public ingress |
| PC-007 High | resolved | Planner | Reordered P06-T01 disabled scaffold before P06-T02 build/pin; explicit operator merge prerequisite, strict repo workflow, pending-enable Gatus and post-enable P06-T03 browser/convergence proof | Direct correction | Ordering correction only, not a new architecture/scope; first source-main push cannot precede scaffold |
| PC-008 Medium | resolved | Planner | P01-T01 Python-line/exact-patch/uv pinning and named checks; P06-T02 check-job dependency, existing DinD venue and tokenless/polling-off/notifications-off smoke; P06-T03 same offline stage start | Direct correction | No invented fixture provider or assumed workstation Docker |
| PC-009 Medium | resolved | Planner | P02-T02 opt-in quote/chain capability receipt and invalidation; P05-T02 outbound allowlist/static destination; P06-T03 operator audience/use-rights and open-session acceptance gates; D18 | Direct correction | No entitlement/recipient assumed and no private account probe or disclosure now |

## Artifact Self-Check

* [x] Executive Summary and Phase Checklist precede supporting sections; confirmed direction and Tradier-primary evidence agree.
* [x] Six phases and fourteen tasks have stable markers, required blocks, concrete dependencies and outcome-oriented goals.
* [x] Every functional/non-functional requirement is cited by task Requirements; source and research references are attached where consumed.
* [x] No unanswered material design decision or assumed entitlement; release-only unknowns have owners and exact clearing evidence.
* [x] Test ownership, removals, additions, canonical/generated targets and semantic/regression/operational evidence are explicit before critique.
* [x] After map has ten parts/three boxes, active caller-to-used arrows, border classes and phase-matching tags. No old path is replaced; visual rendering limitation is recorded.
* [x] Required standard critique exists and every finding is dispositioned; Critical/High findings resolved.
* [x] Structural, requirement, dependency, JSON-contract and relative-link checks passed: six ordered phases, fourteen tasks, eighteen covered requirements, forty-five local links; research has eight findings/two cycles and twenty-one checked source paths.
* [x] Executive summary, readiness, original critique result plus all resolved dispositions, and standalone implementation handoff agree. No second critique was run.
* Planning artifacts only; no application test, live capability, notification or deployment success is implied.

## Follow-Up Items

* SMS/email: optional later transport/escalation work only if a concrete requirement emerges; user/operator chooses recipient, existing provider and any cost authorization.
* Immediate historical IV backfill, alternative American/dividend-aware engines, strategy backtesting, brokerage sync/order execution, multi-user access, and independent worker/PostgreSQL scale: outside this first-release boundary; replan only when requested or current evidence makes one necessary.
* Shared workstation storage: the earlier `ENOSPC` incident was no longer observed on 2026-12-01, when 498 GiB was available. No global pruning or unrelated deletion was performed.

## Handoff

* Authoritative implementation state: full-plan standalone execution has completed all eligible local work. `P01`-`P05` and `P06-T01` are checked; `P06`/`P06-T02`/`P06-T03` remain unchecked for actual publication and operator activation.
* Current candidate includes the four applicable Review repairs and fresh 105-case/static evidence. Earlier image smoke predates the final scanner-error clarification. Application commit `923f5ce46b9f46dd11f9bc409560f558ca1e40d3` was pushed to `fix/swings-review-findings`; the original Review is preserved, not reclassified or rerun.
* Current changes record: [.copilot-tracking/changes/2026-11-30/swings-changes.md](../../changes/2026-11-30/swings-changes.md).
* Operator reviews and merges the published homelab branch `feat/swings-private-stacks` at `6a1da65752bd70f52e3fd422045f6d8d9caf2672`, proves the merge, bootstraps private source/registry/CI secrets, then records actual passing immutable publication/staging-pin evidence for `P06-T02`. Continue `P06-T03` in the exact runbook order only afterward.
* Full-plan Review is not ready while those requirements lack evidence. No live provider read/message, protected host action, source-main/image publication or deployment occurred; no business-source divergence or unresolved design decision was introduced.
