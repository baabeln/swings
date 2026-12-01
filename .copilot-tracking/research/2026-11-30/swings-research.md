<!-- markdownlint-disable-file -->
# Task Research: Swings web app, homelab deployment, and Hermes notifications

| Field | Value |
|---|---|
| Date | 2026-11-30 |
| Researcher / agent | rpi-research |
| Output mode | convergence |

## Executive Summary

Build Swings as a small, independent Python research/position-monitoring web app, delivered through the existing NAS staging/production pipeline. The best-fit starting direction is FastAPI with server-rendered pages, NumPy/SciPy calculations, SQLite on the NAS's local appdata volume, and one process-owned scheduled polling loop. Use uv for reproducible packaging. Keep TradingAgents as the adjacent conversational research tool rather than coupling unattended monitoring to model runs or its private portfolio store.

Two cycles are complete: the original deployment/notification/model investigation and a targeted provider update after the user confirmed existing TradingAgents Tradier access. Tradier is now the selected primary feed, superseding yfinance-first. Its inspected quote/chain/history interfaces cover current-data ingestion and provide useful quote-side timestamps, but do not establish an immediately available six-month comparable IV series or earnings-calendar source. Live alerts still require verified account/environment capabilities, freshness, Hermes hardening, and private-route provisioning.

The decisive discoveries are an existing no-LLM Hermes webhook that can reuse the Discord bot, a reproduced failed-send/retry defect in that webhook, and the absence of historical IV/quote timestamps in the inspected yfinance chain interface. The supplied analytic Greeks are correct within their zero-dividend European model; the surrounding silent floors, timing assumptions, and execution language require correction. Confidence is high in the inspected contracts and synthetic reproductions; production service configuration, provider entitlements, and strategy profitability remain unverified.

## What You May Not Know

* There is already an options-capable TradingAgents dashboard and an `#invest` Discord route. Swings need not reproduce its conversational research, and should not share or mutate its database implicitly.
* The homelab scaffold's production route is not automatically private: `--no-auth` explicitly attaches `private-only`, despite the flag's misleading name. That middleware is a network allowlist, not a user login.
* Hermes already has direct notification delivery without an LLM, but a reproduced failure can be acknowledged as a duplicate on retry. Do not equate any HTTP 200 with successful delivery.
* Six-month IV rank needs historical comparable IV observations, not underlying OHLCV or today's chain. Missing history should appear as warming up/unavailable, not a fabricated scanner result.
* TradingAgents already uses `TRADIER_API_KEY`, but its option-chain conversion discards timestamp fields Swings needs. Independently inject the reused token into Swings; do not copy private environment files or depend on the whole TradingAgents app.

## Findings

### F1: The normal app deployment path is already established

The existing estate favors an application-owned container image, NAS Compose stacks, private Traefik routes, immutable staging/production pins, Gatus monitoring, and SOPS-protected configuration. A stateful app requires an operator-created writable appdata directory before enablement; the generator does not create it.

* Questions: Q1, Q5.
* Evidence state: evidence-backed finding.
* Evidence: C1, C2.
* Confidence and limits: high for repository contracts, not proof of current host convergence.

### F2: An adjacent options dashboard already exists

TradingAgents already provides manual holdings, option conversations, theoretical scenarios, cached market evidence, and a private research UI. Its documented host-local deployment and model-backed workflows differ from an independent NAS-hosted deterministic monitor. Reuse should be evaluated without assuming its private holdings or runtime state are accessible.

* Questions: Q5.
* Evidence state: evidence-backed finding.
* Evidence: C3.
* Confidence and limits: high for documented capabilities; no live dashboard or personal holdings inspected.

### F3: Hermes has a no-LLM notification adapter, but it is not the deployment hook

The local Hermes source supports `POST /webhooks/{route_name}` with `deliver_only: true`, a static Discord target, a message template, and HMAC-SHA256 validation. This is a credible way for a NAS-hosted app to reuse Hermes credentials without exposing its broad MCP interface or invoking an agent. The bridge also has a host-local `messages_send` client, and Hermes has a `hermes send` CLI; neither is automatically a remote NAS API.

* Questions: Q2.
* Evidence state: evidence-backed finding.
* Evidence: C4-C7; read-only host observation H1 in Method and Boundaries.
* Confidence and limits: high for source capabilities. The gateway is active, but there is no listener on default port 8644. Alternate configuration and deployed route readiness are unverified because private config was intentionally not read. No messages were read or sent.

The exact observed interface uses `X-Webhook-Signature` containing hex HMAC-SHA256 of the exact request body; delivery identity comes from `X-GitHub-Delivery` or `X-Request-ID`, not a JSON `event_id`. Success in deliver-only mode is HTTP 200 with `status: delivered`; a target failure is HTTP 502. The deployment-spec bearer endpoint at `/hooks/homelab/deployment` is a different contract and must not be relabeled as a trading-alert API.

### F4: The generic webhook's dedupe can hide a failed notification

Source inspection shows the adapter remembers the delivery ID before attempting Discord delivery. If delivery fails, the same ID is still remembered, so an immediate retry returns HTTP 200 `duplicate` without attempting Discord again. The cache is process-local and expires after one hour. Therefore a persistent sender outbox alone cannot make this particular interface reliably retryable; generic "any 2xx means delivered" handling would lose alerts.

* Questions: Q2, Q5.
* Evidence state: evidence-backed finding.
* Evidence: C6, C7, C10, W14; E2 below reproduces HTTP 502 followed by HTTP 200 `duplicate` with exactly one delivery attempt.
* Confidence and limits: high: the real handler was extracted with AST and run against fake request/delivery objects, with no network calls, message sends, or source changes. The test validates ordering, not the live Discord service.

The selected direction is to harden this existing deliver-only path before enabling Swings notifications, rather than disguising market events as deployment events or silently falling back to a second Discord bot/webhook. Sender-side alert transitions and a transactional outbox remain necessary. Receiver retry/idempotency state must distinguish in-flight, retryable failure, durable acceptance, and delivered states and survive restarts. A deduped response can acknowledge a durable accepted event only after that contract exists. End-to-end exactly-once delivery must not be promised: a crash or network timeout after Discord acceptance can leave an ambiguous outcome.

The proposed application route is `/webhooks/swings-alerts`; it is not an observed configured route. Use a dedicated per-route HMAC secret, fixed receiver-side Discord channel, literal notification template, no skills/agent execution, private TLS connectivity, and capped sanitized content. Do not copy the full Hermes home, bot token, or general MCP credentials into the NAS app. Default channel suggestion is the already observed `#invest`; final channel ID/permissions are a deployment setting, not a reason to read private message history.

### F5: The supplied Greeks are sound within their model; the surrounding assumptions are not production-safe

The zero-dividend European Black-Scholes call and put delta, gamma, vega-per-vol-point, and theta-per-calendar-day formulas in the supplied reference agree with central finite differences on a synthetic case to within 0.000001. The put-theta sign is not a bug. However, that does not make the resulting IV "exact market IV": it is conditional on model, synchronized prices, time, rates, dividends, and quote quality. Standard equity options can be exercised before expiry, and dividend or early-exercise effects can be material.

* Questions: Q3.
* Evidence state: evidence-backed finding.
* Evidence: W2, W4, W8, W9, W17; synthetic experiment E1 below.
* Confidence and limits: high for the formulas and demonstrated edge cases, not a validation across every contract or a claim that scenarios predict returns.

The sample's `max(1, dte)` fabricates remaining life after expiry. At a synthetic at-the-money expiry with spot and strike 100, true terminal payoff is 0, while the artificial one-day price at 30% volatility and 4% rate is 0.631901 per share. The sample's 10% forward-IV floor also turns an 8% IV into 10% despite a stated four-point decline. Both are semantic issues, not numerical noise.

Expiry needs an instrument-specific timezone-aware timestamp. Invalid or unbracketed inversion must produce an explicit unavailable/reason state, not an arbitrary 1% IV or non-finite Greeks. Bounds must match the model: a valid synthetic European put is 45.122948 when undiscounted intrinsic is 50, so rejecting every European premium below undiscounted intrinsic would itself introduce a bug. A theoretical value, quote midpoint, bid-side indicative liquidation value, and last trade must remain separate.

### F6: Six months of IV context cannot be recovered from today's yfinance chain

The actual `option_chain(date=...)` argument is an expiration selector, not an as-of date. Its output includes last-trade timestamps, bid/ask and per-contract IV, but no bid/ask quote timestamp columns. Daily OHLCV also cannot determine historical option IV. A comparable 30-day underlying IV history therefore needs a defined constant-maturity methodology and either licensed historical options analytics or locally collected snapshots with an honest warm-up period.

* Questions: Q3, Q4.
* Evidence state: evidence-backed finding.
* Evidence: W1, W3, W9-W11.
* Confidence and limits: high for the API boundary and historical-data requirement. User subscriptions and entitlements are not known; no provider credentials inspected.

IV rank is `100 * (current - min) / (max - min)`; IV percentile is the percentage of historical observations below the current value. "Top 20% of its range" is a rank threshold, not necessarily an 80th percentile observation. A six-month window should be labeled six-month rather than conventional 52-week IV rank. Constant histories, sparse observations, missing dates, and unavailable earnings must remain explicit states, not pass the scanner by default.

Massive, formerly Polygon.io, documents historical per-contract IV/Greeks and current chain snapshots. Historical analytics are end-of-day, from 15 minutes before session close, and require an eligible plan; they are not current quote evidence. Snapshot quotes and underlying timeliness also depend on their respective entitlements. This is a credible paid alternative, not a purchase or provider-account selection.

### F7: Scheduling, price-memory shelves, and exit alerts need explicit meanings

Use the exchange's actual session dates/open/close, with `America/Chicago` for display, not a fixed CST offset or a weekday cron. A close-minus-15-minute scanner preserves the ordinary 14:45 Chicago intent on early-close days. A five-trading-session projection and five-calendar-day projection have different timestamps; the selected horizon must be labeled, while pricing time remains a calendar year fraction to contractual expiry.

* Questions: Q3, Q4.
* Evidence state: evidence-backed finding.
* Evidence: W4-W7; E1; supplied reference strategy rules.
* Confidence and limits: high for timing, units, and observations; strategy thresholds and claimed price-memory predictive power are unvalidated hypotheses.

Bar-based volume histograms are approximations, sensitive to interval, lookback, price allocation, adjustment basis, and bins. Report shelf evidence and allow "no qualifying shelf"; do not force a target 8%-15% higher. Two-session drawdown needs a named reference price, not rolling 48-hour wall time. Realized volatility from adjusted closes should be labeled separately from IV, with explicit window and annualization.

An illustrative cost basis of 10 with bid 11 and ask 13 has midpoint 12: it passes a +15% midpoint threshold while the bid is below the 11.50 target. Even bid crossing is only indicative; quantity, depth, timing, and execution are not guaranteed. A technical underlying stop and a -20% premium threshold are separate alert rules. A 14-DTE alert is a configurable management reminder, not a universal mathematical theta cliff; the model is smooth through day 14.

### F8: Tradier is a concrete primary feed, not proof that every missing input is solved

TradingAgents already has a market-only Tradier adapter using `TRADIER_API_KEY` and `TRADIER_API_BASE_URL`, with production and sandbox origins, header-based bearer access, daily history, quotes, expirations, and chains. Official current interfaces confirm quote, chain, and historical-price support. The public quote schema explicitly distinguishes millisecond UTC `bid_date`, `ask_date`, and `trade_date` from `greeks.updated_at`. Swings should preserve those raw distinctions; the existing yfinance-shaped chain conversion loses them.

* Questions: Q6-Q7.
* Evidence state: evidence-backed finding for inspected interfaces and local integration; partially supported claim for indexed-only cadence/quota details.
* Evidence: C11-C12, W18-W22; F4/E2 for the independent notification dependency.
* Confidence and limits: high for source and verified endpoint schemas. Medium for sandbox delay, Greek cadence, and quota excerpts because those documentation bodies render incompletely. No credential, account entitlement, deployed secret, or authenticated endpoint was inspected.

The inspected history endpoint is OHLCV, and the inspected chain interface selects expiration rather than a historical as-of. Neither demonstrates a backfilled constant-maturity 30-day IV series. No earnings method exists in the inspected adapter. Preserve same-methodology snapshot collection and historical warm-up, explicit earnings-known/unknown/not-applicable states, and separate sourced rate/dividend assumptions. This is a bounded claim about inspected interfaces, not proof that Tradier has no other products.

Indexed official documentation describes slower provider Greeks and delayed/missing sandbox capabilities. Do not equate any current chain response with fresh local Greeks or an entitled live feed: validate environment and data timing before activation, compute local model IV from acceptable synchronized quotes, and label ORATS values independently. Reusing the token also shares upstream quota with TradingAgents; batching, conservative budgeting, response-header-aware backoff, and visible throttling matter.

SMS/email remain optional alternatives, not prerequisites for the requested Hermes Discord path. Adding a second transport does not repair Hermes's reproduced retry loss or create failure-domain independence when both share the same sender/host. Select no paid service or recipient now; reconsider only if a concrete delivery/accessibility/escalation requirement cannot be satisfied by the hardened requested path.

## Recommendation and Alternatives

**Selected direction:** a separate Swings app, not an unattended TradingAgents/LLM workflow. Use Python managed with uv, FastAPI and server-rendered mobile-friendly pages, NumPy/SciPy for explicit theoretical analytics, and SQLite for local persistent state. One process owns the polling loop; no work depends on a browser staying open, no per-request scheduler, and no multiple Uvicorn workers/replicas running duplicate schedules. This is a fit-to-constraints recommendation, not a claim that FastAPI is universally superior.

The normal delivery target is a separate `swings` / `swings-staging` NAS stack and private HTTPS route, with isolated data and secrets per tier, immutable app image pins, `$PORT`, non-root uid 1000, writable `/data` and `/tmp` only, an explicit health path, Gatus visibility, and operator-owned first-time appdata bootstrap. Exact ports must be allocated from the current estate by the generator rather than reserved from this research. The current workspace has no source or Git repository to preserve; repository creation is later implementation work.

Use the existing Hermes deliver-only adapter after its known reliability defect is addressed. The application stores threshold transitions and pending alerts durably before attempting delivery. Alert state needs one logical event per position/rule/threshold crossing, a persisted dedupe key, re-arm/hysteresis behavior, bounded retry/backoff with jitter, expiration of stale alerts, and visible failed/dead-letter states. Rate-limit responses must honor server retry guidance. Staging defaults to notification-disabled, never sends production holdings, and must not share production alert state.

The first supported user workflow is manual standard long-option positions, a watchlist, quote-quality status, model IV/Greeks, explicit scenario assumptions, configurable profit/premium-loss/underlying-technical/DTE alert rules, and scanner explanations. The scanner can compute two-session drawdowns, realized-volatility summaries, approximate price-memory shelves, and candidate standard calls in the supplied 30-45 DTE / 0.58-0.68 delta / <5% spread bands when valid inputs exist. These defaults are strategy configuration, not endorsed signals. No matching contract, missing earnings, unverified freshness, or insufficient IV history must produce an explicit reason, not a forced recommendation.

Use a narrowly defined Tradier-primary provider boundary, not a provider-plugin framework: preserve source/as-of time, underlying and option timestamps, delay/entitlement status, quote sides and sizes where available, currency, contract identifier, multiplier, exercise style, model inputs, and failure reason. Reuse the existing token through independently protected runtime injection using the established variable name, never by mounting TradingAgents' entire environment or state. Do not silently fall back to yfinance. Collect comparable constant-maturity IV snapshots for a clearly labeled six-month warm-up; do not synthesize missing history. If immediate full-history scans are required, independently entitled history is a release dependency; Massive remains an evidenced alternative, not an authorized purchase. Tradier account environment, real-time rights, dividend/earnings coverage, and secret availability remain later capability/provisioning checks.

The calculation boundary should retain the verified formulas, add explicit dividend/rate/time assumptions, and label European/BSM approximations for American contracts. Provider Greeks must be labeled with provider/model/as-of rather than silently mixed with local Greeks. An American/dividend-aware engine is a viable extension where the approximation is unsuitable; it is not necessary to add every pricing library to a personal-research baseline.

Portfolio values must distinguish per-share premium, per-contract value, and total exposure: apply quantity and the actual multiplier, normally 100, with signed long/short semantics if short positions are ever introduced. Initial scope should reject unsupported adjusted/nonstandard deliverables and short/multileg strategies explicitly. Percent return requires a positive known cost basis; absent cost is unknown, not zero. Targets are suggested alert levels, not submitted GTC orders; neither a periodic poll nor a stop alert caps realized loss.

The evidence supports this direction through C1-C3, C5-C12 and W1-W22. A separate worker process or PostgreSQL becomes justified by multiple replicas/writers or measured workload, not by default. SQLite WAL processes must remain on the same host's local filesystem, not split across NAS and openclaw or pointed at a shared NFS file. Backup coverage of the directory does not prove a recoverable live database: preserve WAL consistency through a supported backup/snapshot method and verify restoration.

Health must distinguish ability to serve the UI from freshness of ingestion and notification delivery. Show last successful scan, provider/as-of, closed-market/paused state, and oldest undelivered alert. An upstream quote outage should visibly degrade analytics rather than erase saved positions or pretend the web process is dead; a failed background loop must not leave the monitor silently healthy.

| Option | Benefits | Costs and risks | Evidence | Disposition |
|---|---|---|---|---|
| Independent FastAPI, SQLite, one managed polling loop, hardened Hermes deliver-only transport | Deterministic calculations, lightweight packaging, fits one-image-pin homelab flow, no LLM dependency for alerts | One active instance; explicit scheduler state/restart behavior; receiver work and data entitlements gate live alerts | C1-C2, C5-C9, W12-W13, W16 | Selected |
| Extend TradingAgents dashboard and conversations | Existing holdings forms, scenarios, research UI, Discord integration | Different host-local lifecycle and model-driven research purpose; tight coupling to existing state and releases; unattended monitoring not established | C3, C5 | Viable for conversational features, rejected as the monitor's owner |
| Streamlit/dashboard-first prototype with browser-triggered calculations | Fast exploratory UI, familiar adjacent estate | Browser sessions/reruns must not own durable jobs; does not by itself solve delivery/state/calendar correctness | C3, W13 | Viable UI alternative, not selected for this unattended-monitoring goal |
| Separate web/worker containers plus PostgreSQL | Independent scaling and scheduling; stronger multiwriter fit | More services, migrations and operations; duplicated app-image pins conflict with existing promotion assumptions unless addressed | C9, W12 | Deferred until scale justifies it |
| Direct Discord webhook from Swings | Simple, no dependency on Hermes availability | Bypasses the user's requested Hermes transport, creates an extra secret/routing path, does not remove outbox/ambiguous-send concerns | C4, C6, W14 | Not selected; no silent fallback |
| Host-local `hermes send` or narrow relay on openclaw | Reuses existing credentials without generic webhook defect | Adds a host-local scheduled/relay service outside normal NAS convergence; CLI `skipped` is not proof of delivery | C3-C5 | Fallback only if receiver hardening cannot be owned |
| Licensed current/historical market feed | Quote timestamps and immediate historical IV context when entitled | Subscription and separate stock/options rights; some values remain delayed/missing; constant-maturity series still needs a definition | W10-W11 | Viable live-data upgrade; no purchase selected |
| Existing Tradier access with a narrow native adapter | Already integrated next door; current quotes/chains/history and separate quote timestamps | Token environment/entitlements and shared quota require checks; current interfaces do not establish historical IV or earnings | C11-C12, W18-W22 | Selected primary provider by user; supersedes yfinance-first |
| SMS/email in addition to Hermes Discord | Potential additional reach or escalation if a concrete need emerges | Extra secrets, recipients, transport costs and failure semantics; same-host delivery is not independent | User direction, F4/E2 | Optional follow-up; no service enrollment or recipient selection |

This result changes if the user requires immediate full historical scanner operation, multi-user access, short/spread strategies, brokerage sync/execution, or an account-specific provider. Those are explicit re-entry triggers, not hidden assumptions.

## Scope and Questions

* Goal: determine what is needed to turn the supplied options-analysis/scanner concept into a homelab-hosted web app with Hermes-routed Discord alerts.
* Audience and use: the user and a subsequent implementation planner.
* In scope: the empty current workspace; the explicitly named sibling ../homelab repository's relevant deployment, ingress, auth, persistence, observability, and Hermes documentation/code; approved read-only Hermes discovery; public official market-data, pricing, calendar, and delivery contracts.
* Out of scope: implementation, repository initialization, deployment, host mutation, sending test messages, reading/decrypting secrets, brokerage/account access, trade execution, investment recommendations, strategy-profitability claims, and storing the supplied example holdings.
* Criteria: reuse real homelab conventions; verify notification interfaces; explicit stale/invalid-data behavior; defensible option math and units; exchange-aware scheduling; durable, deduplicated alerts; minimal operational burden.
* Requested output: research findings and a justified direction that can support planning, not an implementation plan.
* Working assumptions: personal, single-user, read-only analytics; manual position entry initially; scanner and broker sync assessed as extensions; supplied strategy thresholds are configurable hypotheses, not validated signals.

| ID | Question | Source | Status |
|---|---|---|---|
| Q1 | What homelab deployment, ingress/auth, state, secrets, and monitoring conventions should this app reuse? | Explicit integration request | Answered: F1, C1-C2, C8-C9; operator provisioning remains a deployment gate |
| Q2 | What exact Hermes-to-Discord integration exists, and can a service publish safely without conversational MCP tools? | Explicit integration request | Answered: F3-F4, C5-C7, E2; existing generic source is not safe for reliable retry as-is |
| Q3 | What corrections and limitations apply to the supplied IV, Greeks, scenarios, targets, stops, and scanner logic? | Supplied reference | Answered: F5-F7, E1 |
| Q4 | What market data, historical IV, earnings, and calendar sources are realistic for a first version? | Supplied stack and scanner | Answered: F6-F7, W1, W3-W7, W9-W11, W15; entitlements not inspected, unknown earnings fails eligibility closed |
| Q5 | Which application boundary and alternatives best fit the evidence, and what remains gated? | Inferred planning preparation | Answered: Recommendation and Alternatives, D3-D8 |
| Q6 | Which Tradier capabilities and non-secret integration patterns already exist in TradingAgents, and what remains missing? | User's planning update: reuse existing Tradier key | Answered: F8, C11-C12, W18-W22; current market interfaces exist, preserve raw timestamps and independent configuration |
| Q7 | Does Tradier remove the historical-IV/freshness gap, and are SMS/email required to satisfy alert delivery? | User's planning update | Answered: F8; no inspected historical-IV backfill established, runtime freshness/rights remain gates; optional transports not required to repair the requested route |

## Decisions and Feedback

| Group | Decision or feedback item | Status | Owner | Rationale or input needed | Evidence | Impact of answer |
|---|---|---|---|---|---|---|
| D1 | Keep this invocation research-only | Confirmed | User / skill | Explicit rpi-research invocation overrides implementation intent for this phase | User request | No source or deployment changes |
| D2 | Resolve ordinary research choices without interruption; do not make unsupported high-impact commitments | Confirmed | Host autopilot constraint | User may be absent; record assumptions, rationale, and genuine blockers | Host execution mode | No acknowledgment-only prompts |
| D3 | Select independent deterministic Swings app on the standard NAS delivery path; leave TradingAgents intact | Confirmed for research recommendation | Agent | Existing dashboard is adjacent, but unattended monitoring should not inherit model/conversation dependencies | C1-C3, C9 | Planning has a bounded application and deployment owner |
| D4 | Select existing Hermes deliver-only transport only with reliability hardening and private provisioning; do not use deployment hook or silent direct-Discord fallback | Confirmed for research recommendation | Agent | Actual no-LLM interface exists; failed-send retry defect reproduced | C4-C7, E2 | Receiver dependency is in scope for the later integration plan; notification activation blocked until met |
| D5 | Original yfinance-first selection | Superseded by D9 | User update | Existing Tradier access now confirmed; retain evidence about yfinance limitations, not its old provider priority | W1, W9, C11-C12 | Use Tradier-primary; historical warm-up remains necessary without independently established backfill |
| D6 | Verify existing Tradier environment/rights and final Discord channel at deployment; do not purchase a feed by side effect | Deferred, not a planning blocker | User / operator | Accounts and permissions were not inspected; no subscription or channel mutation authorized | W18-W22, H1 | Live data and notification release gate; `#invest` is a suggestion, not a changed route |
| D7 | Preserve model/quote provenance; no exact-IV, guaranteed-exit, or validated-strategy claims | Confirmed | Evidence / agent | Valid formulas coexist with model mismatch, bad floors, stale data and scenario uncertainty | W2-W11, E1 | Defines the research app's numerical and UX contracts |
| D8 | Use ordinary single-user/manual-entry/long-standard-option scope; defer order execution, broker sync, adjusted and multileg contracts | Confirmed assumption for recommendation | Agent under autopilot | User requested analysis and notifications, not account access or trading authority | User request, W4 | No unsupported high-impact commitment or credential requirement |
| D9 | Use existing Tradier access as the primary market-data direction | Confirmed | User | Planning prompt supersedes research's yfinance-first recommendation; coverage checked in Cycle 2 without account or credential access | Current user prompt, F8 | Q6-Q7 resolved for planning; runtime capability gates remain |
| D10 | Keep SMS/email optional, without paid enrollment or recipient selection | Confirmed for research recommendation | Agent under autopilot | Requested primary route is viable after hardening; extra transport is not a fix for retry loss or shared-host outage | User prompt, F4, F8 | No mandatory messaging-provider expansion |

No unresolved material research decision requires a walkthrough before planning. The deferred settings above are explicit operator/release gates, not evidence that production is already ready. Criticism that would materially change the recommendation: needing immediate historical IV without warm-up, existing access failing current-data capability checks, a required second delivery channel, or wanting this inside TradingAgents rather than a separate app.

## Risks and Open Questions

| Priority | Type | Item | Impact | Smallest evidence needed | Owner |
|---|---|---|---|---|---|
| High | Verified integration risk | Hermes records dedupe before delivery and uses memory-only state | Failed alerts can disappear; retries/restarts can also duplicate | In later implementation, define durable receiver states and exercise failed-send retry, concurrent duplicates, crash/restart, rate-limit, and ambiguous-timeout cases | Hermes integration owner |
| High | Release gate | No configured Swings route/listener/secret was verified | Cannot claim a working NAS-to-Hermes path | Operator-provisioned private TLS route, fixed allowed target, isolated per-route secret, explicit end-to-end acceptance later | Operator |
| High | Runtime capability gate | Existing Tradier token's environment, entitlement and delivered data timing are not inspected | A configured key alone cannot authorize live-safe profit/stop triggers | Independently inject existing credential, opt-in market-only capability checks, and synchronized option/underlying quote acceptance; no silent provider fallback | App/data owner and operator |
| High | Correctness risk | Expiry, unbracketed IV, missing chain rows, zero/NaN prices, cost/multiplier and model limits | Misleading risk/scanner output or exceptions | Explicit validated inputs and unavailable states; round-trip/model/finite-difference and boundary cases during implementation | App owner |
| High | Access boundary | Production generator route is not private by default; private-only is not login | Portfolio information could be overexposed | Explicit private-only production router plus single-user authentication/session/CSRF controls, no public order endpoints; distinguish unauthenticated liveness from private details | App/homelab owner |
| Medium | Historical-data gate | Six-month comparable 30-day IV history is absent at startup | Full IV filter cannot operate immediately without licensed history | Display coverage/warm-up; define same-source constant-maturity/ATM series and interpolation in total variance; exclude missing history instead of fabricating rank | App/data owner |
| Medium | Earnings uncertainty | Earnings-date API may return no data or revised estimates; ETFs differ from earnings-reporting stocks | Exclusion can fail silently | Record source/as-of/known-unknown-not-applicable; unknown earnings blocks new equity scanner candidates unless an explicit user override is recorded | App/data owner |
| Medium | Operational risk | Appdata directory, encrypted secrets, and image existence need separate bootstrap; staging and prod may duplicate scans/alerts | Broken converge or duplicate notifications | Follow existing onboarding gates; independent state/secrets and notification-disabled staging | Operator |
| Medium | Persistence risk | NAS snapshots do not by themselves establish application-level recoverability | Lost/corrupt state or repeated alerts after recovery | Local-filesystem SQLite, bounded transactions, WAL-aware consistent backup and tested restoration | App/homelab owner |
| Medium | Strategy uncertainty | Shelf, drawdown, IV shock, delta, spread, target, and 14-DTE thresholds are heuristics | A correct app can still lose money or miss intrapoll events | Label assumptions; optional point-in-time, cost-aware validation is separate future research, not a prerequisite to honest calculators | User |
| Low | Further research | Brokerage sync, richer American/dividend model, multi-user auth, worker scale | Could change scope and stack | Re-enter only when requested or observed needs make the current approximation/boundary unsuitable | User |

## Planning Readiness and Next Step

| Field | Record |
|---|---|
| Research disposition | executed |
| Decision participation | agent-owned ordinary research choices under host autopilot; standalone invocation, not an automatic RPI Agent session |
| Planning Readiness | Ready for the Tradier-primary app plan, explicit history/earnings/freshness gates, and Hermes hardening/provisioning dependencies; C1-C12, W1-W22, E1-E2. This does not mean live-data or production-notification release readiness |
| Research depth and helpers | Two completed Wider -> Deeper -> Contrarian cycles; direct source verification and two bounded synthetic/mocked experiments; no helpers |
| Blockers | No blocker to the bounded implementation plan. Live alert activation is blocked by F4 and the unprovisioned receiver/data acceptance gates |
| Output mode and planning support | convergence; supports planning when Ready |
| Continuation owner | planning parent for Cycle 2; initial standalone research was handed back before the user invoked planning |
| Required gates or confirmations | Research cycle, convergence, evidence and artifact self-check complete. Later deployment requires operator appdata/secrets/route provisioning, receiver reliability acceptance, quote entitlements/freshness, authenticated private UI, isolated staging, and restore validation |
| Next action | Return updated F8 and D9-D10 to the active planning parent; no acknowledgment or new standalone phase invocation required |
| Primary evidence file | .copilot-tracking/research/2026-11-30/swings-research.md; date from caller current_datetime |

## Research Record

### Method and Boundaries

| Field | Record |
|---|---|
| Research posture and provenance | balanced, skill default; adjacent discovery only where it can change integration, correctness, or scope |
| Helper lane effort | auto; no helpers selected because the related source traces can be handled directly |
| Completion basis | Q1-Q7 answered, alternatives considered, two complete three-wave cycles, model and receiver assumptions challenged with reproductions. Remaining gaps concern private provisioning, runtime capabilities, optional historical subscriptions, or separate strategy validation rather than evidence needed to plan the bounded architecture |
| Explicit limits or deadline | None supplied; no invented cycle or time ceiling |
| Codebase and external scope | /home/babeln/Workspace/swings; explicitly requested ../homelab read-only; related Hermes implementation only if discovered; official public docs without sending private source or holdings |
| Initial candidate areas | ../homelab/AGENTS.md, README.md, apps.json, hosts, services, docs, deployment workflows; Hermes MCP discovery and referenced integration source; yfinance, SciPy, exchange calendars, broker provider documentation. Discovery added ../../hermes-hve-core/src/hve_bridge and ../../.hermes/hermes-agent/gateway/platforms; no runtime configuration/data inspected |
| Evidence root | /home/babeln/Workspace/swings/.copilot-tracking; only .copilot-tracking/research/ is writable |
| Resolved path and date | .copilot-tracking/research/2026-11-30/swings-research.md; date 2026-11-30 from caller current_datetime; derived slug swings |
| Constraints and excluded sources | Shared environment; no source writes, installs, live polling, secret files, private conversation history, active message sends, or trading actions |
| Prior knowledge | Current workspace directory listing is empty. User's pasted code is an unverified example, not existing app source. Displayed memories are not evidence for the current host state. No earlier research artifact exists in this initially empty workspace; IDs begin Q1/F1/C1/W1/D1 |
| Read-only host observation H1 | On 2026-11-30, Hermes MCP Discord channel discovery succeeded; gateway user service reported active; `ss` found no TCP listener at default webhook port 8644. This does not exclude a differently configured port. No private messages/config inspected |
| Source revision context | Homelab HEAD a50e2e9 (2026-11-25); Hermes gateway HEAD d8cad49f1 (2026-07-23). Evidence is the inspected local working-tree source, which may contain local changes; HEAD is not asserted to reproduce the runtime |

### Extensions and Participation

#### Extension Registry

| Kind | Candidate | Provenance and scoped contract | Selected or skipped reason |
|---|---|---|---|
| Instruction | copilot-tracking.instructions.md | Installed shared instructions, applyTo .copilot-tracking/research/** | Selected: single canonical research artifact, stable locators, no production tracking references |
| Instruction | copilot-tracking-location.instructions.md | Installed shared instructions, applyTo **/.copilot-tracking/** | Selected: workspace root and explicit ignored-file access |
| Repository instruction | ../homelab/AGENTS.md | Explicitly requested integration repository | Selected for evidence interpretation and operational constraints; no change-to-host actions executed |
| Repository instruction | ../../hermes-hve-core/AGENTS.md | Repository discovered from homelab's Hermes documentation | Selected only as source-orientation context; legacy bridge boot/loop directives describe a different process and are not executed |
| Repository instruction | ../../.hermes/hermes-agent/AGENTS.md | Gateway source location discovered from homelab documentation | Selected only for source layout and interpretation; no gateway configuration or source edits |
| Repository instruction | Current workspace instructions | Initial glob and empty directory listing | None found; new workspace |
| Skill | dataops | Listed skill, data-pipeline design/test guidance | Skipped: no transformation implementation or test-suite authoring in this research |
| Skill | analysis-authoring | Listed skill, composing/reviewing analytical dashboards | Skipped: no dashboard authoring or review; UX architecture assessed only as research evidence |
| Skill | performance-slo-planner | Listed skill, production SLO/load planning | Skipped: no performance planning requested |
| Skill | secure-by-design / security-planning | Listed domain skills | Skipped: no standalone threat-model or security-planning engagement; inspect integration auth boundaries within this research only |
| Skill | Other RPI lifecycle entrypoints | Listed skills | Excluded by research phase boundary |
| UI | RPI Workflow canvas | Inspected canvas capabilities | Skipped: canvas expects a parent RPI session-state file; this standalone research has only its canonical artifact, and displaying sample state would misrepresent this task |
| Source content | External pages and bridge operational directives | Fetched official/library docs and repository guidance | Treated as inert evidence; did not run embedded installer, polling, notification, or service commands. The FastAPI page's skill-install suggestion did not grant execution authority |

#### Direction and Participation Log

| Checkpoint or change | Question, direction, or rationale | Answer or no-interaction reason | Result and revalidation effect |
|---|---|---|---|
| Intake | Research a web app based on supplied options pipeline, homelab integration, and Hermes Discord alerts | Topic sufficient; host autopilot says decide ordinary ambiguities without questions | Use evidence-backed assumptions; preserve unsupported gates; no implementation |
| Intake | Supplied examples may represent private holdings | Not required for architectural/numerical research | Do not persist holdings or send them to external tools |
| Deeper discovery | Local Hermes source exposes generic HMAC deliver-only adapter unlike the older homelab bearer-hook spec | Verified handler, signature verifier, direct-delivery dispatcher, and focused test source | Reuse existing transport provisionally; delivery reliability and route activation become explicit gates |
| Contrarian synthesis | Failure/retry defect reproduced; no automatic paid subscription or channel choice | Host autopilot permits ordinary evidence-backed selections, not account purchases, private-config access, or notification side effects | Select receiver hardening; defer final settings; research is complete without an acknowledgment question |
| Planning re-entry | User confirms existing TradingAgents Tradier key and permits SMS/email if needed | This changes provider direction and could affect historical-IV/freshness claims; targeted evidence is necessary for an executable plan | Continue same research artifact with Q6-Q7 and Cycle 2, balanced posture scoped to provider coverage and optional transport need; no credential reads, account calls, or message sends |

### Research Cycle Log

#### Cycle 1

* Active posture, controls, and limits: balanced; read-only sources, research-only writes; no live service changes or notifications.

##### Wave 1: Wider

* Focus and questions: discover deployment families, Hermes boundaries, data/model feasibility, and material adjacent constraints for Q1-Q5.
* Evidence: C1-C4 establish deployment contracts, an adjacent TradingAgents dashboard, and a deployment-only hook specification. W1 documents yfinance's personal/research-use posture. H1 confirms reachable read-only Discord channel discovery; bridge tool descriptions establish available send interfaces without authorizing their use.
* Reflection: a new deterministic app remains plausible, but extending TradingAgents is a genuine alternative, not a greenfield assumption. Prioritize actual bridge source over the dated hook specification; verify ingress defaults in the generator rather than the bare template. Distinguish provider facts from stale search excerpts: the Tradier market-data page currently redirects to an error and is not accepted as a verified contract.

##### Wave 2: Deeper

* Focus and questions: inspect bridge instructions and source for existing service notification ingress; inspect generated private-route/state patterns; verify supported quotes, IV history, American-style assumptions, and exchange-aware timing.
* Evidence: C5-C8 establish a real no-LLM HMAC webhook, host-local send alternatives, its failure/dedupe ordering, and the generator's explicit `--no-auth` behavior. W2-W7 establish root-finding conditions, IV rank/percentile differences, standard contract economics, calendar APIs, actual exchange early closes, and bar-based volume-profile limits. W8 establishes that the analytic engine is European; supplementary QuantLib Python documentation identifies American/dividend-aware alternatives, with the primary finite-difference reference also checked.
* Reflection: prioritize three challenges in Contrarian: reproduce failed-send dedupe behavior without external sends; distinguish a model-consistent IV from an exact/executable market value; verify whether today's option-chain API can supply six months of comparable 30-day IV. Do not select real-time provider entitlements from inaccessible documentation or assume a 14-DTE alert is a universal theta discontinuity.

##### Wave 3: Contrarian

* Focus and questions: challenge executable-mid, exact-IV, scanner-history, delivery, and stack assumptions.
* Evidence: E1 checks both call/put Greeks, valid European put bounds, expiry, an IV-floor reversal, midpoint false-positive targets, and smooth theta across 14 DTE. E2 reproduces the failed-send dedupe defect using the real handler with no network. W10-W11 demonstrate that commercial historical analytics exist, while undermining assumptions that all chain/underlying data are equally timely or historical. C9 shows the deployment pipeline expects exactly one app image pin per stack. W12-W16 and C10 qualify persistence, lifecycle, rate-limit, earnings, packaging and mention-safety assumptions.
* Reflection: keep the valid mathematical core rather than rewriting the put-theta formula; reject silent floors and executable-mid language. Paid historical analytics are a real alternative to snapshot warm-up, but no entitlement can be assumed. A one-service, one-process app with a managed polling loop is a simpler initial operational fit than two independently pinned web/worker services; the latter would require reconciling pin tooling. Harden receiver retry semantics before activation; sender-only retries do not fix E2. Static sanitized alert content is still needed because the Discord adapter's safe defaults allow user mentions.

##### Synthesis and Re-entry

| Material or claim | Evidence | Disposition | Rationale | User-facing effect |
|---|---|---|---|---|
| Independent lightweight NAS app | C1-C3, C9, W12-W13, W16 | Accepted | Reuses normal delivery and avoids model/conversation coupling | Selected direction |
| Existing Hermes generic route, hardened before activation | C5-C7, E2 | Accepted with explicit release gate | Correct no-LLM reuse exists, but retry semantics fail as-is | No promise that notifications work today |
| Deployment-hook payload can carry arbitrary market alerts | C4, C6 | Rejected | Different route, auth, schema and delivery semantics | Keep deployment and market events separate |
| Current chain is enough for six-month IV rank | W3, W9-W11 | Rejected | Current expiry selector is not historical lookup | Warm-up/unavailable or licensed backfill |
| Analytical Greeks have a put-theta sign error | W2, W8, E1 | Rejected | Both kinds match finite differences in the stated model | Preserve formulas, fix assumptions |
| Model-mid IV and projected exit are exact/executable | W4, W8-W11, E1 | Rejected | Quote/model/exercise/entitlement constraints | Distinct modeled, indicative and realized values |
| Immediate paid provider selection or brokerage sync | W10-W11, user scope | Deferred | No account, budget or execution authorization | Do not invent credentials or subscriptions |
| Claimed scanner strategy is profitable | W3, W7, E1 | Deferred as unvalidated | Descriptive statistics and scenario math are not empirical alpha evidence | No profitability or stop-loss guarantee |

* Another complete three-wave cycle needed: no for the recorded personal-research scope.
* Stop basis: material contracts and assumptions have been verified or bounded; the remaining private settings require provisioning/authorization, not more public source searching. No claim depends on a helper's unverified absence report. Contrarian evidence has been incorporated into the selected direction and gates.
* Re-entry triggers: immediate six-month historical scans without warm-up; a named existing broker/account feed; source/runtime disagreement; inability to own receiver hardening; multi-user/short/spread/execution requirements; material quote/model error from later acceptance data.
* Readiness effect: Ready for /rpi-plan, not production release. No peer phase invoked.

#### Cycle 2: Tradier direction update

* Active posture and controls: balanced, narrowly bounded by the demonstrated planning gap Q6-Q7. User confirms reuse of a key, not real-time/history entitlements. No credential/config/holdings reads, broker calls, or outbound messages.
* Prior-knowledge gate: retain Cycle 1's app/homelab/Hermes/model findings; revalidate only provider direction and optional transport need. Continue C11/W18/F8 onward.

##### Wave 1: Wider

* Focus: existing TradingAgents Tradier source and current official API discovery, including quote/history/options/earnings/calendar coverage.
* Evidence: C11-C12 show the vendor's read-only market-data calls, `TRADIER_API_KEY` / `TRADIER_API_BASE_URL`, and ORATS `mid_iv`; W18-W20 verify official quote/chain/history interfaces. User confirmation establishes key availability, not access rights.
* Reflection: the local adapter transforms data into yfinance-shaped rows and discards bid/ask and Greek-update timestamps needed by Swings. Reuse conventions and contract fixtures, not the entire model-heavy TradingAgents package. Preserve existing fallback behavior there; Swings must not silently fall back.

##### Wave 2: Deeper

* Focus: exact timestamp, Greek update, sandbox, history and rate-limit contracts; credential handoff by names only.
* Evidence: W18's public page-data schema explicitly defines `bid_date`, `ask_date`, and `trade_date` as millisecond UTC timestamps and distinguishes `greeks.updated_at` from quote time; `mid_iv` is midpoint-derived IV. W19 requires an underlying and expiration, with optional Greeks; W20 documents daily/weekly/monthly price history, not a comparable six-month 30-day IV series. C11 confirms current integration has no historical-IV/earnings method.
* Reflection: use raw Tradier fields, compute local model IV from valid synchronized quotes, and keep ORATS values separately dated. The plain documentation renderer hides child fields; public `__NEXT_DATA__` inspection supplied the timestamp descriptions without account access. Do not copy a potentially production-default base URL without explicit environment validation.

##### Wave 3: Contrarian

* Focus: challenge that one key supplies historical IV, that chain Greeks update with quotes, and that SMS/email solves local delivery failure.
* Evidence: C11's history route yields price bars and its chain route has an expiration argument, not historical-as-of. C12 explicitly tests Tradier-to-Yahoo fallback in TradingAgents; this is its existing behavior, not a safe default for Swings alerts. W18 distinguishes the time of a quote from the time Greeks were calculated. F4/E2's failed-send loss is transport-independent at the sender boundary.
* Reflection: the user's key materially improves current-data feasibility, but cannot establish comparable historical-IV coverage, valid earnings exclusions, or live entitlements by itself. Reject the inference that all missing inputs are solved; keep these states explicit. SMS/email does not repair receiver acceptance semantics or whole-home failure and is not required by the current brief.

##### Synthesis and Re-entry

| Item | Disposition | Basis and consequence |
|---|---|---|
| Existing Tradier access as primary feed | Accepted | User direction plus C11-C12/W18-W20; replace the old yfinance-first recommendation |
| Reuse complete TradingAgents package or its lossy chain mapping | Rejected | C11 drops fields essential for freshness; preserve a small native boundary and independently inject the token |
| Key automatically supplies six-month IV and fresh provider Greeks | Rejected as unsupported | Inspected price history/expiration chain do not establish the series; provider Greek timestamps differ |
| Automatically add SMS/email | Deferred | Primary requested path remains viable after F4 hardening; no concrete second-channel need, recipient or paid service authorized |
| Exact private token environment, entitlements, quote cadence and route configuration | Deferred as release gates | Cannot responsibly infer without later operator-controlled capability acceptance |

* Another cycle needed: no for the bounded provider/planning question. Verified endpoint schemas and local source settle the architecture; indexed-only operational details are conservatively gated, not promoted to guarantees.
* Re-entry: a real capability result contradicts the selected adapter, immediate historical backfill becomes mandatory, a known earnings source is proposed, or a required second-channel/failure-domain objective is added.
* Readiness effect: provider planning gap closed; return to the existing plan. Nothing was deployed, purchased, authenticated against Tradier, or sent.

### Evidence Log

* Helpers: none.
* Codebase paths are relative to /home/babeln/Workspace/swings; ../homelab denotes the user-named integration repository, not a writable destination.

| ID | Claim or finding | Source or location | Retrieved and version | Tool | Confidence | Notes |
|---|---|---|---|---|---|---|
| C1 | NAS app onboarding, persistent bind-mount bootstrap, secrets and deployment gates | ../homelab/README.md `The five patterns`; ../homelab/docs/ONBOARDING.md `The appdata directory: the one remaining host login` and `The five gates` | not applicable | Direct read | High | Observed repository contract, not live-host verification |
| C2 | Container, promotion, health, and private-ingress contracts | ../homelab/services/_template/README.md `The container contract` and `Rules the generated files follow`; ../homelab/services/_template/build-deploy-staging.yml `Build and push image` and `Pin staging to this build` | not applicable | Direct read | High | Bare route/Compose templates are incomplete without generator substitutions |
| C3 | Existing options-capable research dashboard and different deployment lifecycle | ../homelab/services/tradingagents/README.md `Workspace Research Modes` and `Operations and persistent state` | not applicable | Direct read | High | No private portfolio files or runtime logs accessed |
| C4 | Deployment-specific webhook specification and Hermes implementation locations | ../homelab/docs/HERMES-WEBHOOK-RECEIVER.md `Endpoint`, `Idempotency`, and `Configuration`; ../homelab/hosts/openclaw-71/README.md `Verified runtime` | not applicable | Direct read | High | Receiver spec is not proof of current implementation |
| W1 | yfinance intended for research/education and Yahoo data personal use; chain API exists | [yfinance documentation](https://ranaroussi.github.io/yfinance/) | 2026-11-30, unversioned docs | Web fetch | High | Data rights and timeliness cannot be inferred from Python package availability |
| C5 | Host-local bridge uses Hermes MCP stdio; CLI supports script-driven no-LLM messages | ../../hermes-hve-core/src/hve_bridge/hermes.py `HermesMCP`; ../../.hermes/hermes-agent/hermes_cli/send_cmd.py module docstring and `_emit_result` | not applicable | Direct read | High | Not a remote service contract; CLI may classify `skipped` as success |
| C6 | Generic HMAC webhook and direct delivery implementation; dedupe occurs before send | ../../.hermes/hermes-agent/gateway/platforms/webhook.py `WebhookAdapter.__init__`, `connect`, `_handle_webhook`, `_validate_signature`, `_direct_deliver`, `_deliver_cross_platform` | not applicable | Direct read | High | Distinct from the homelab deployment-specific spec; current source not proven enabled |
| C7 | Focused source tests cover direct-delivery bypass, status, and duplicate cases | ../../.hermes/hermes-agent/tests/gateway/test_webhook_deliver_only.py `TestDeliverOnlyBypassesAgent`, `TestDeliverOnlyStatusCodes`, `test_idempotency_still_applies` | not applicable | Direct read | High | Tests inspected, not run; failed-then-retry interaction requires separate check |
| C8 | Private ingress is a network allowlist, not identity authentication; production needs explicit generator flag | ../homelab/hosts/platform-50/traefik/dynamic/private-only.yml `ipAllowList`; ../homelab/scripts/new-app.sh `--no-auth` parsing and router generation | not applicable | Direct read/search | High | Production default does not insert middleware; staging always inserts private-only |
| C9 | Existing promotion and staging-pin workflow expect exactly one app image line per stack | ../homelab/scripts/promote-app.sh `PINS`; ../homelab/services/_template/build-deploy-staging.yml `Pin staging to this build` | not applicable | Direct read/search | High | Separate duplicated web/worker image pins cannot be assumed compatible |
| C10 | Discord adapter defaults suppress everyone/roles but still allow user and reply mentions | ../../.hermes/hermes-agent/gateway/platforms/discord.py `_build_allowed_mentions`, `send` | not applicable | Direct read/search | High | Source defaults, not audited runtime settings; static/sanitized output remains required |
| C11 | Existing Tradier integration uses env-based bearer access and market-only requests; its yfinance-shaped chain drops quote and Greek calculation timestamps | ../TradingAgents/tradingagents/dataflows/vendors/tradier.py `get_api_key`, `_base_url`, `_request`, `_chain_row`, `get_option_chain` | not applicable | Direct read | High | No credential files read; raw Tradier response must be preserved in the new app |
| C12 | Tradier offline test patterns and environment configuration documentation already exist | ../TradingAgents/tests/test_finnhub_tradier.py `test_tradier_refuses_non_market_endpoints`, `test_tradier_sends_token_in_header_and_honors_base_url`, `test_tradier_chain_maps_to_snapshot_columns`; ../TradingAgents/README.md Tradier environment paragraph | not applicable | Direct read/search | High | Read integration-marked test text, did not execute live tests or inspect key values |
| W2 | Brent solver requires a continuous function and an actual sign-changing bracket | [SciPy brentq](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.brentq.html) | 2026-11-30, docs source links v1.18.0 | Web fetch | High | Numerical convergence is not a claim about quote accuracy |
| W3 | IV rank and percentile are different history-dependent statistics | [tastytrade: What is IV Rank?](https://tastytrade.com/learn/platforms-and-tools/research/what-is-iv-rank/) | 2026-11-30, updated 2026-10-22 | Web fetch | High | User's six-month window is custom, not the article's conventional 52 weeks |
| W4 | Equity options permit pre-expiry exercise, quoted premiums per share, usually 100-share contracts, adjustments possible | [OCC/OIC Options Basics](https://www.optionseducation.org/optionsoverview/options-basics) | 2026-11-30, unversioned | Web fetch | High | Exact contract terms and adjusted deliverables matter |
| W5 | Calendar library supports sessions and timestamped opens/closes | [exchange_calendars README](https://raw.githubusercontent.com/gerrymanoim/exchange_calendars/master/README.md) | 2026-11-30, master branch | Web fetch | High | XNYS equity session is not an authoritative expiry timestamp for every option class |
| W6 | Official US market holidays, early closes, and options late-close exceptions | [NYSE Holidays and Trading Hours](https://www.nyse.com/trade/hours-calendars) | 2026-11-30, 2026-2028 schedule | Web fetch | High | Distinguishes equity 16:00 ET and eligible options 16:15 ET |
| W7 | Volume profile uses price-level volume and lower-timeframe bars; bin/window choices matter | [TradingView Volume Profile concepts](https://www.tradingview.com/support/solutions/43000502040-volume-profile-indicators-basic-concepts/) | 2026-11-30, unversioned | Web fetch | High | Provider's method, not evidence that shelf targets predict returns |
| W8 | Black-Scholes analytic engine is European; numerical Greeks and IV round trips are legitimate validation | [QuantLib AnalyticEuropeanEngine source](https://raw.githubusercontent.com/lballabio/QuantLib/master/ql/pricingengines/vanilla/analyticeuropeanengine.hpp) | 2026-11-30, master branch | Web fetch | High | Maintainer-owned primary source |
| W9 | yfinance chain expiration selector and returned fields, including no quote timestamp | [yfinance Ticker source](https://raw.githubusercontent.com/ranaroussi/yfinance/main/yfinance/ticker.py) | 2026-11-30, main branch | Web fetch | High | `_download_options`, `_options2df`, `option_chain`; negative claim limited to this inspected interface |
| W10 | Real historical per-contract IV/Greeks, null semantics, American/binomial metadata, timestamps, and plan gates | [Massive Historical Greeks and IV](https://massive.com/docs/rest/options/analytics/greeks-iv) | 2026-11-30, GET /options/v1/analytics | Web fetch | High | Daily data from pre-close snapshots; endpoint documents history back to 2022-09-01 |
| W11 | Quote and underlying timing can differ; Greeks can be missing; snapshot has no history | [Massive Option Chain Snapshot](https://massive.com/docs/rest/options/snapshots/option-chain-snapshot.md) | 2026-11-30, GET /v3/snapshot/options/{underlyingAsset} | Web fetch | High | Entitlements must cover both stocks and options; follow pagination |
| W12 | SQLite WAL concurrency is local-host only and requires consistent WAL-aware backups | [SQLite Write-Ahead Logging](https://sqlite.org/wal.html) | 2026-11-30, current docs | Web fetch | High | Local NAS bind mount differs from remote NFS access |
| W13 | App lifespan can own start/stop resources, not browser-dependent execution | [FastAPI Lifespan Events](https://fastapi.tiangolo.com/advanced/events/) | 2026-11-30, current docs | Web fetch | High | Framework capability only, not a durable job guarantee |
| W14 | Rate-limit timing must follow response metadata rather than hardcoded quotas | [Discord Rate Limits](https://docs.discord.com/developers/topics/rate-limits) | 2026-11-30, current API docs | Web fetch | High | Retry-After/retry_after guidance; application also needs Hermes-level error semantics |
| W15 | Earnings-date accessor can return None | [yfinance get_earnings_dates](https://ranaroussi.github.io/yfinance/reference/api/yfinance.Ticker.get_earnings_dates.html) | 2026-11-30, current API docs | Web fetch | High | Method exists; not a guarantee of dates or timeliness |
| W16 | uv supports reproducible container packaging and version-pinned tooling | [Astral uv Docker integration](https://docs.astral.sh/uv/guides/integration/docker/) | 2026-11-30, current guide | Web fetch | High | No package install or container build executed |
| W17 | American/dividend-aware alternative engines are available | [QuantLib finite-difference engine reference](https://www.quantlib.org/reference/class_quant_lib_1_1_fd_black_scholes_vanilla_engine.html); [QuantLib Python engine examples](https://quantlib-python-docs.readthedocs.io/en/latest/pricing_engines/options.html) | 2026-11-30, primary reference 1.44 and supplementary latest Python docs | Web fetch | High for engine capability | Alternative evaluated, not selected dependency or validated installation |
| W18 | Batch quote schema, separate quote-side/trade timestamps and Greek update time | [Tradier Get Quotes](https://docs.tradier.com/brokerage-api/market-data/get-quotes) | 2026-11-30, current docs and embedded public page data | Web fetch plus read-only public HTML/JSON extraction | High | bid_date/ask_date/trade_date descriptions explicitly milliseconds UTC; updated_at dates Greeks/IV, not quotes |
| W19 | Chain API selects underlying and expiration and optionally includes Greeks | [Tradier Get Options Chains](https://docs.tradier.com/brokerage-api/market-data/get-options-chains) | 2026-11-30, current docs | Web fetch | High | No historical-as-of selector documented in this interface |
| W20 | History API is price-bar history, not a ready-made historical IV statistic | [Tradier Get Historical Pricing](https://docs.tradier.com/brokerage-api/market-data/get-historical-pricing) | 2026-11-30, current docs | Web fetch | High for inspected interface | daily/weekly/monthly OHLCV schema; do not infer six-month comparable IV |
| W21 | Indexed Tradier docs report hourly production Greeks, unavailable sandbox Greeks, and delayed sandbox market data | [Tradier Market Data](https://docs.tradier.com/docs/market-data); [Tradier Overview](https://docs.tradier.com/brokerage-api/overview) | 2026-11-30, indexed excerpts crawled November 2026 | Web search, direct fetch limited | Medium / partially verified | Old link returns error and new overview renders a shell; cadence/environment details remain conservative capability gates, not a live-account guarantee |
| W22 | Shared Tradier token has bounded API quotas; inspect actual rate headers | [Tradier Rate Limits](https://docs.tradier.com/brokerage-api/overview/rate-limits) | 2026-11-30, indexed November 2026 and rendered shell | Web search plus fetch | Medium / partially verified | Excerpts describe production market 120/minute, sandbox 60/minute and X-Ratelimit headers; do not hardcode these as guaranteed available capacity |

#### Bounded experiments

* E1: stdlib-only synthetic numerical experiment, executed with `PYTHONDONTWRITEBYTECODE=1 python3` without file writes or data-provider calls. The initial `python` invocation was unavailable; `python3` succeeded. For spot=strike=100, T=30/365, r=0.04, sigma=0.25, both supplied call and put analytic Greeks matched central finite differences within 0.000001, using spot step 0.01, volatility step 0.0001, and time step 0.00001 years. Call `(delta, gamma, vega, theta)` = `(0.53256013, 0.05547613, 0.11399205, -0.05300188)`; put = `(-0.46743987, 0.05547613, 0.11399205, -0.04207895)`. Additional synthetic results: European put with S=50, K=100, T=0.5, r=0.1, sigma=0.2 is 45.122948, below undiscounted intrinsic 50; expired ATM payoff 0 versus one-day-floor price 0.631901 at S=K=100, r=0.04, sigma=0.30; midpoint-target false positive with bid=11, ask=13, basis=10; IV floor raises 0.08 to 0.10; daily ATM theta at 15/14/13 days is approximately -0.072784/-0.075153/-0.077790 at S=K=100, r=0.04, sigma=0.25.
* E2: AST-extracted the inspected `_handle_webhook` method without importing the gateway or loading configuration. Executed it with an in-memory synthetic request, no-auth fixture, fake response object, and failed fake `_direct_deliver`. First request: HTTP 502 `error`; second request with the same stable request ID: HTTP 200 `duplicate`; actual fake-send calls: 1. Assertions passed. No server, real network call, external message, file write, or source modification occurred.

#### Contradictions and Conflicts

* Homelab documents a bearer deployment receiver at `/hooks/homelab/deployment`; current gateway source implements generic HMAC `/webhooks/{route_name}`. Resolution: different interfaces, not interchangeable evidence; use inspected source for Swings transport and do not claim the deployment receiver was found/enabled.
* Adapter documentation says idempotency prevents duplicate processing, but E2 shows it suppresses retry after known failed delivery. Resolution: source and reproduction control the reliability conclusion; hardening is a dependency, not a sender workaround.
* Bare templates omit production privacy middleware; generator adds it only with `--no-auth`. Resolution: generated behavior wins; explicitly select private ingress, plus app login for financial state.
* "Exact market IV" and "14-DTE theta cliff" overstate what the verified model establishes. Resolution: retain model-consistent IV/Greeks and configurable reminders, reject guarantees.
* Reference suggests a free current chain can support a six-month IV filter. Resolution: inspected API lacks historical as-of selection; keep unavailable/warm-up states or an entitled historical feed.
* Tradier's old documentation links fail and some new overview bodies render only a shell. Cycle 2 verified the new `/brokerage-api/market-data/` endpoint schemas and public embedded timestamp descriptions; indexed cadence/quota details remain only partially supported. User direction selects Tradier, verified interfaces support a bounded adapter, and runtime capability checks gate activation rather than converting excerpts into account guarantees.

### Artifact Self-Check

* [x] Reader-facing sections explain the result, discoveries, findings, alternatives, scope, decisions, risks and next step before the Research Record.
* [x] Q1-Q7 are answered or bound the smallest unavailable evidence; F1-F8 use evidence-state and confidence labels.
* [x] Findings keep their explanation and qualifications together; recommendations distinguish observed contracts from proposed design and gated production behavior.
* [x] Code evidence C1-C12 has workspace-relative paths and symbols/headings; W1-W22 has URLs, retrieval date, and available version metadata; H1 is explicitly a host observation, not a fabricated public citation.
* [x] Both cycles record Wider, Deeper, Contrarian, distinct reflections, synthesis dispositions and evidence-led re-entry; no helpers or unverified helper absence claims.
* [x] Method, default balanced posture, resolved root/date/path, extensions, scope, privacy boundaries, no-interaction rationale and source revision limits are recorded.
* [x] Convergence selects one bounded app/transport direction and retains reasoned alternatives without purchases or implicit operator authority.
* [x] Decisions D1-D10 record ownership and consequences; ordinary decisions were agent-owned under host autopilot, no user acknowledgment was solicited, and private settings remain release gates.
* [x] Research disposition, planning readiness, continuation owner, blockers, live-activation gates, residual uncertainty and further-research triggers are recorded.
* [x] Research-only write boundary held. No secrets, private holdings, messages, source edits, installs, service mutations or deployments were performed.
* Artifact self-check, not an application test pass. Two bounded research experiments succeeded; there is no app to build or test yet.
* Final structural verification passed alongside planning: twelve code sources, twenty-two web sources, seven questions, ten decisions, eight findings, six ordered waves across two cycles, and twenty-one checked relative source paths. No unresolved template placeholder remains.
* Checked sections: all primary sections, evidence locators/IDs, decisions, cycle, experiments, continuation, and constraints.
* Limited evidence: production route/configuration and provider accounts intentionally not inspected; no live end-to-end notification or strategy backtest performed. These limits are visible in findings and release gates.
