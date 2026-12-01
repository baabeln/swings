<!-- markdownlint-disable-file -->
# Review: Swings options analysis and alerts

## Executive Summary

* Assessment: The completed local implementation has four substantive defects: one High and three Medium. Full-plan publication/activation acceptance remains unassessed.
* Why this matters: Cached financial displays can describe the wrong edited position or still claim eligibility after their gates lapse; readiness and late-session polling have independent lifecycle gaps.
* Review execution: Partial.
* Assessed outcome: Defects found.
* Validation coverage: Supplied 95 application cases, Ruff/format/mypy, 112 Hermes regressions plus one explicit contract case, 15 homelab checks and image/context/layer/offline smoke evidence. No validation executed during Review.
* Confidence and limitations: Findings follow directly from the source/control flow; their regression cases have not been executed. Actual source CI and protected-host/live acceptance are unavailable. This is not deployment acceptance.

The assessment is advisory. Parent Decision Record contains final decisions and next actions.

## What You May Not Know

Passing isolated formula, rule and persistence tests does not cover edits to already populated analytical caches. Also, removing a symbol from the scanner watchlist must not silently shorten monitoring of an existing position. The explicit review request authorizes evidence comparison, not deployment or changes to the incomplete `P06-T02`/`P06-T03` markers.

## Findings and Proposed Routes

<!-- rpi:review id=RV-001 -->
### RV-001 [High]: Position edits retain analytics for the previous contract and cost basis

The dashboard combines the newly saved position with the old cached analysis. Changing the contract can therefore display the old option's IV, Greeks and scenarios beneath a different option identity; changing cost or quantity leaves cached return and position dollars inconsistent with the newly displayed inputs. With polling paused, the mismatch persists until a successful explicit refresh.

* Related scope: `P01-T02`, `P03-T01`, `P04-T01`; FR-001/FR-003/FR-004/FR-007, NFR-002/NFR-003.
* Expected behavior: Dated analytical values remain bound to the position identity, cost, quantity and projection inputs that produced them; intentional edits cannot relabel a different contract's results.
* Observed behavior and evidence: `src/swings/state.py`, `Store.save_position`, changes the position/rule version and cancels outbox rows but neither invalidates nor versions the `analysis` document. `src/swings/web.py`, `dashboard`, unconditionally joins that document by unchanged position ID. `src/swings/work.py`, `MarketWork.analyze`, caches `return_pct`, `position_value`, IV/Greeks and scenarios. `src/swings/templates/dashboard.html` displays those cached values alongside the newly saved identity/cost/quantity and recomputes scenario returns using the new cost. `tests/test_web.py`, `test_persisted_position_lifecycle_and_validation`, edits an uncaptured position and does not exercise this populated-cache case.
* Impact: Ordinary edits can produce plausible financial results for the wrong contract or position size, without identifying the mismatch.
* Resolution condition: After contract, quantity, cost, shelf or projection changes, the UI either has compatible recomputed results or explicitly unavailable/obsolete analysis; no old-contract result is presented as analysis of the edited position. Focused existing-suite coverage demonstrates edits after a captured analysis.
* Proposed destination: `rpi-implement`.
* Smallest useful next action: Repair analytical input/cache binding while preserving source timestamps and intentional cost-based rule semantics.

<!-- rpi:review id=RV-002 -->
### RV-002 [Medium]: Cached scanner matches remain eligible after their gates become invalid

The scanner page trusts a saved `eligible` boolean without checking whether the inputs or acceptance that justified it still apply. A previously eligible result remains labeled eligible after its quotes become stale, after the provider credential/origin changes, or after the user saves excluding earnings metadata.

* Related scope: `P02-T02`, `P03-T03`, `P04-T01`; FR-002/FR-003/FR-006, NFR-002.
* Expected behavior: Stale or currently unverified inputs and failing saved earnings gates cannot support an eligible candidate claim; a retained historical result is clearly distinguished from current eligibility.
* Observed behavior and evidence: `src/swings/scanner.py`, `screen`, computes session/capability/earnings eligibility once. `src/swings/web.py`, `scanner`, returns saved scan documents without applying current time, configuration-bound capability or earnings; `save_earnings` only replaces its metadata document. `src/swings/templates/scanner.html` directly renders “Eligible research matches” and each candidate as “eligible” from the saved boolean. `src/swings/calendar.py`, `capability_valid`, correctly invalidates changed credentials, but that result is not consulted by this page. The stored scan date is shown, but there is no stale/invalidated qualification.
* Impact: The UI can contradict the current capability or earnings state and present expired quote-based matches as eligible.
* Resolution condition: Clock advancement, credential/origin invalidation and an excluding earnings edit no longer yield an unqualified eligible claim from the old scan; historical results may remain visible with explicit obsolete/provisional status and original provenance.
* Proposed destination: `rpi-implement`.
* Smallest useful next action: Enforce current cache validity at the scanner presentation/settings boundary without adding provider calls to read pages.

<!-- rpi:review id=RV-003 -->
### RV-003 [Medium]: Removed jobs can keep monitor readiness degraded indefinitely

A failed scanner job remains a readiness failure after its symbol is removed, even with no remaining positions/watchlist work. The readiness check does not distinguish irrelevant historical jobs from work currently expected to succeed.

* Related scope: `P04-T01`, `P04-T02`; FR-010, NFR-005.
* Expected behavior: With a healthy loop/store, expected closed, empty or deliberately paused states return `200`; failed currently expected work returns `503`, with historical causes retained privately.
* Observed behavior and evidence: `src/swings/web.py`, `ready`, selects the latest failed row for every job name over all sessions and requires no failures whenever polling is enabled. It does not evaluate current session, active symbols or whether work is presently expected. `src/swings/runtime.py`, `step`, never replaces a removed `scan:SYMBOL` job. Clearing the watchlist and having no active positions therefore cannot clear that old scan failure, even when subsequent empty poll jobs complete.
* Impact: The explicit expected-empty readiness contract fails indefinitely, including outside market sessions; diagnostics and readiness no longer describe distinct historical/current concerns.
* Resolution condition: Removed/irrelevant job failures remain visible in diagnostics but do not alone fail readiness during expected empty/closed states; a failed currently expected job still degrades readiness. Existing web/runtime tests cover both distinctions.
* Proposed destination: `rpi-implement`.
* Smallest useful next action: Bind readiness failure selection to the current expected-work contract.

<!-- rpi:review id=RV-004 -->
### RV-004 [Medium]: Position polling loses an ETF's late session when it is absent from the watchlist

Position monitoring is unintentionally coupled to scanner-watchlist membership. A supported ETF position can stop polling fifteen minutes early after its symbol is removed from the editable watchlist.

* Related scope: `P02-T02`, `P04-T02`; FR-008, NFR-005.
* Expected behavior: Active positions are polled through their supported regular-session close independently of scanner-watchlist membership.
* Observed behavior and evidence: `src/swings/calendar.py`, `Exchange.option_close`/`is_open`, keeps designated ETF regular trading open until `16:15` New York time. `src/swings/runtime.py`, `step`, calculates the polling cutoff from equity close plus only `self.work.watchlist()` symbols; active position symbols are included for daily scanning but not this cutoff. With an active SPY position and an empty/equity-only watchlist, `max(closes)` is `16:00` and no poll is scheduled between `16:00` and `16:15`. `tests/test_monitor.py`, `test_current_tick_identity_restart_missed_ticks_and_closed_sessions`, uses an empty watchlist but no active late-close position.
* Impact: Profit/loss/technical price conditions during the position's supported final fifteen minutes are missed.
* Resolution condition: An active SPY position absent from the watchlist still receives due polling during its late regular session; polling stops at its actual cutoff and ordinary equity-only behavior remains unchanged.
* Proposed destination: `rpi-implement`.
* Smallest useful next action: Derive the polling session envelope from monitored positions as well as watchlist instruments.

## Parent Decision Record

### Current Disposition

* Based on events: RD-001, RD-003 through RD-010.
* Review execution: Partial.
* Final outcome: Defects found; four source-grounded defects in completed local scope, with actual `P06-T02`/`P06-T03` acceptance unassessed. This is not a conformant or deployed result.
* Finding decisions and next actions: RV-001/RV-002/RV-003/RV-004 routes to `rpi-implement` are all deferred, not accepted or rejected. User must accept/change them before a remediation handoff.
* Decision participation and walkthrough: user-owned; finished early because the question tool reported the user unavailable. Zero user-decided findings; all four retained for later disposition. Autopilot did not transfer this authority to the reviewer.
* Decisions still needed: User disposition for RV-001 through RV-004. No stakeholder note, new research/plan stage or automatic implementation authorized.
* Continuation: No accepted-finding implementation handoff. Preserve this finished evidence review and obtain the deferred route decisions; do not start a second review merely to decide them.

### Decision History

| Event | Subject | Decision source | Status or value | Proposed destination | Final destination | Owner | More information needed | Smallest next action | Rationale |
|---|---|---|---|---|---|---|---|---|---|
| RD-001 | participation | user request and standalone context | user-owned | none | none | User | none | Compare evidence before any finding walkthrough | Explicit standalone `/hve-core:rpi-review`; host autopilot is not a confirmed automatic RPI Agent session |
| RD-002 | walkthrough | review parent | in-progress; RV-001 pending | rpi-implement | pending | User | User route decisions | Present RV-001 with suggested remediation route | Comparison set is complete; resolve actionable findings one at a time |
| RD-003 | RV-001 | review parent; question tool reports user unavailable | deferred | rpi-implement | deferred | User | Route decision, not additional technical evidence | Accept or change analytical cache-binding remediation | No user response exists; retain High finding without inventing consent |
| RD-004 | RV-002 | review parent; user unavailable | deferred | rpi-implement | deferred | User | Route decision | Accept or change current scanner eligibility remediation | Do not ask repeated unavailable questions or assume route acceptance |
| RD-005 | RV-003 | review parent; user unavailable | deferred | rpi-implement | deferred | User | Route decision | Accept or change expected-work readiness remediation | Missing user decision does not remove source-grounded defect |
| RD-006 | RV-004 | review parent; user unavailable | deferred | rpi-implement | deferred | User | Route decision | Accept or change active-position session-envelope remediation | No authorized automatic ownership transfer |
| RD-007 | walkthrough | review parent; unavailable-user boundary | finished-early; zero user-decided, RV-001 through RV-004 deferred | none | none | User | All four route dispositions | User reviews retained findings later | Initial question could not be answered; evidence record remains complete for assessed local scope |
| RD-008 | execution | review parent | Partial | none | none | Review parent / operators for missing evidence | Actual source CI and protected-host acceptance | Retain explicit unassessed `P06-T02`/`P06-T03` boundary | Credible local comparison completed; full deployment boundary cannot be assessed |
| RD-009 | outcome | review parent from evidence and deferred findings | Defects found | none | none | Review parent | User dispositions remain separate | Do not describe result as conformant | One High and three Medium verified source/control-flow mismatches; no missing live evidence misclassified as a defect |
| RD-010 | continuation | review parent | deferred; no implementation handoff | rpi-implement if findings accepted | none yet | User; operators retain release gates | Route decisions and separately existing release evidence | Accept/change deferred findings, then authorize the appropriate later stage | Review cannot implement fixes or bypass publication/activation ownership |

## Validation Evidence

| Command or evidence | Scope | Status | Summary |
|---|---|---|---|
| Supplied `uv run ruff check src tests scripts`; `uv run ruff format --check src tests scripts`; `uv run mypy src/swings`; `uv run pytest` | Swings candidate | Passed in implementation | 95 cases, eight modules / 36 definitions; 15 typed modules. Read relevant existing assertions; no edit-with-populated-cache or late-position/removed-job regressions demonstrated |
| Supplied canonical Hermes wrapper, four existing gateway modules | Isolated receiver candidate | Passed in implementation | 83-case baseline; 112 final regressions, optional integration skipped in default selection |
| Supplied `-k real_swings_sender_contract` via canonical wrapper | Real sender/isolated receiver/fake Discord | Passed in implementation | One explicitly selected case; no real delivery |
| Supplied `sh scripts/gen-app-manifest.sh`; `sh scripts/dr-drill.sh --role repo --strict` | Disabled homelab candidate | Passed in implementation | 15 checks, zero warnings/failures/skips |
| Supplied two placeholder Compose renders and patch compatibility check | Tier configuration / receiver distribution | Passed in implementation | Literal password hash and patch compatibility; not real secret installation |
| Supplied final image build and container smoke | Local `swings:03bfc170` | Passed in implementation | Real offline HTTP, login/CSRF, port override, uid/read-only/no-network/process check, restart and snapshot/restore |
| Supplied context/layer and synthetic sizing evidence | Packaging / resource scope | Passed in implementation | 29 permitted context files, seven layers; 1,848-byte constituent fixture; not a live-chain capacity forecast |
| Supplied workflow parse/pin subset/preflight cases | Local CI logic | Passed in implementation | Exactly one existing staging pin required; smoke before push; empty secrets rejected |
| Actual Forgejo check/build/push/pin | `P06-T02` | Unavailable / Pending CI | Scaffold merge and private source/registry/secret bootstrap not performed |
| Actual live capability, receiver installation, visible message, private browser and paired protected-host restore/convergence | `P06-T03` | Unavailable | Operator-controlled provisioning, rights/audience and observed deployment evidence missing |
| New validation execution | Review | Skipped | Review is evidence-only; no tests, builds, live calls or services run |

## Risks, Blockers, and Residual Work

* Blockers: Four implementation findings require route decisions; full-plan production acceptance also lacks actual CI publication and operator-owned activation/recovery evidence.
* Remaining active work: `P06-T02`, `P06-T03` and containing phase `P06`; their unchecked status and operator ownership are accurate, not new implementation defects.
* Missing-evidence route: Existing homelab/source operator reviews/pushes/merges the disabled scaffold and records actual immutable publication/staging pin for `P06-T02`; gateway/data-use/homelab operator then supplies runbook acceptance for `P06-T03`. This is a known action prerequisite, not a request for open-ended research.
* Residual work: Existing optional transport/history/model/backtesting/broker/multi-user/scale follow-ups remain separate, as assessed below. No new residual work or stakeholder note proposed.

## Review Record

### Scope and Evidence

* Task ID: `swings`.
* Review date: `2026-11-30`.
* Review scope: Full task.
* Assessed boundary: Every material contract in the fourteen-task plan; distinguish completed source/local verification from unavailable actual publication, private browser, live capability, receiver installation, delivery and host recovery.
* Review depth and provenance: `standard`; default, no deep-review request.
* Candidate identity: Swings `03bfc170a343a9151ff2ad41c8c84eadcd5c31dd`; isolated Hermes `b485d08151086f97c48e3a7f398fdc7b1152099f`; isolated homelab `6a1da65752bd70f52e3fd422045f6d8d9caf2672`.
* Review execution: Partial.
* Helper use: None; direct comparison.
* Criteria: Python foundational standards, DataOps semantic/provenance/test boundaries, documentation truthfulness and cited ADR constraints.
* Plan: .copilot-tracking/plans/2026-11-30/swings-plan.md
* Plan critique: .copilot-tracking/reviews/plans/2026-11-30/swings-plan-critique.md
* Changes: .copilot-tracking/changes/2026-11-30/swings-changes.md
* Research: .copilot-tracking/research/2026-11-30/swings-research.md
* Other evidence: Source, existing tests, runbooks, disabled homelab tiers/private routes, canonical receiver patch and supplied command output.

### Opening Review State

* Interpreted review goal: Determine what the completed local implementation demonstrates against accepted direction, identify substantive mismatches and separate them from pending operator evidence.
* Review scope: Full task.
* Evidence readiness: One reconciled artifact set exists; twelve tasks are checked, two operator-dependent tasks are unchecked. Sufficient for local comparison, not deployment acceptance.
* Acceptance basis: Task Goals/Requirements/Details, FR-001 through FR-010, NFR-001 through NFR-008, nine resolved critique corrections, cited ADR 0001.
* First comparison boundary: Marker-driven plan-to-source/test/evidence pass; no live calls, execution of tests, source fixes or protected operations.
* Active read-only boundaries: Only this canonical review record may be created or changed.
* Authority: Review parent compares evidence and writes findings; final outcome, routes and continuation are recorded in Parent Decision Record; actionable finding decisions are user-owned.
* Initial blockers: Actual source-main publication/pinning and dependent operator activation/recovery evidence unavailable.

### Acceptance and Change Coverage

| Requirement or scope | Implementation and validation evidence | Assessment | Finding or rationale |
|---|---|---|---|
| `P01-T01`; FR-002/FR-010, NFR-001/NFR-007 | `src/swings/config.py` Config validation, `src/swings/cli.py` explicit commands/one worker, `src/swings/web.py` lifespan and `/healthz`; supplied frozen/lint/type/offline evidence | Met locally | Required secrets, documented origins, default pause and no implicit provider/sender |
| `P01-T02`; FR-001/FR-008/FR-009, NFR-004 | `src/swings/state.py` schema, guard, transaction, capture/retain and snapshot/restore; supplied real SQLite tests | Met for persistence; analytical edit gap | RV-001 concerns retained derived analysis, not episode/outbox atomicity |
| `P02-T01`; FR-002/FR-003, NFR-001/NFR-006 | `src/swings/market.py` allowlisted GET boundary, bounded streams/cache/budget, timestamp/identity normalization and sanitized MarketError | Met locally | Actual token entitlement remains operator-owned |
| `P02-T02`; FR-003/FR-005/FR-006/FR-008, NFR-002/NFR-005 | `src/swings/calendar.py` real sessions, reviewed cutoffs, quote_gate, dated Earnings/Assumptions, configuration-bound capability diagnostic | Met locally | Calendar/rule review windows fail closed; no actual capability inferred |
| `P03-T01`; FR-004/FR-007, NFR-003 | `src/swings/pricing.py` discounted BSM/Brent/Greeks, terminal payoff, dated scenarios and nonincreasing IV floor; `src/swings/work.py` composition | Formula boundary met; edited-position presentation gap | RV-001; supplied independent numerical evidence does not exercise edit/cache binding |
| `P03-T02`; FR-005, NFR-002/NFR-004 | `src/swings/scanner.py` completed-bar/RV/shelf transformations, ATM variance-time interpolation, source constituents and elapsed/first-session/100-point/90-percent coverage | Met locally | No extrapolated/backfilled or mixed-method history |
| `P03-T03`; FR-006/FR-007 | `src/swings/scanner.py` screen/candidate_calls; `tests/test_scanner.py` threshold, earnings, spread and identity assertions | Met at calculation time; presentation gap | RV-002: saved eligibility outlives its gates |
| `P04-T01`; FR-001/FR-003/FR-004/FR-007/FR-010, NFR-001/NFR-003 | `src/swings/auth.py`, `src/swings/web.py` protected routes/CSRF/session/throttling; position/scanner templates and supplied web cases | Gaps | RV-001/RV-002/RV-003; access controls supported locally; actual keyboard/mobile browser evidence unavailable |
| `P04-T02`; FR-008/FR-009/FR-010, NFR-004/NFR-005/NFR-006 | `src/swings/runtime.py` current-tick jobs/deadlines/independent sender, `src/swings/monitor.py` atomic bid-side episodes, two-point re-arm/version/expiry, `tests/test_monitor.py` real SQLite assertions | Gaps in session envelope and readiness; other source contracts supported | RV-003/RV-004; no replay/atomicity defect identified |
| `P05-T01`; FR-009, NFR-001/NFR-004/NFR-006/NFR-007 | `.dependencies/hermes-agent/gateway/platforms/webhook.py` exact narrow opt-in diff; `webhook_receipts.py` route validation, HMAC, transactional leases/digests, commit-before-ack and uncertainty; supplied baseline/regressions/contract | Met locally within standard comparison | Generic route body unchanged; runtime installation unavailable |
| `P05-T02`; FR-009/FR-010, NFR-001/NFR-004/NFR-006/NFR-007 | `src/swings/notifications.py` exact-byte HMAC, matching receipts, timeout/retry/expiry/suspension and acceptance binding; `monitor.py` structured sanitization and relevance; existing notification tests | Met locally within standard comparison | No alternate transport or implied exactly-once; real visible target acceptance not claimed |
| `P06-T01`; FR-010, NFR-001/NFR-004/NFR-005/NFR-008 | `.dependencies/homelab/hosts/nas/swings/compose.yaml`, staging equivalent, tracked disabled markers, both private Traefik routes; `docs/OPERATIONS.md` recovery/rollout; scoped diff inventory and supplied strict checks | Met for disabled definitions/procedures | Separate state and staging forced pause; actual backup enrollment belongs to pending `P06-T03` |
| `P06-T02`; NFR-001/NFR-003/NFR-007/NFR-008 | `Dockerfile`, `.dockerignore`, `.forgejo/workflows/build-deploy.yml`, `scripts/container-smoke.py`; supplied final local image/context/layer and workflow subset evidence | Local portion supported; actual publication Not assessed | Check job gates build; one immutable staging rewrite, no production promotion. Unpublished `latest` scaffold placeholders are intentionally disabled, not proof of mutable production deployment |
| `P06-T03`; FR-002 through FR-010, NFR-001 through NFR-008 | Changes record Blockers/Remaining Work; `docs/OPERATIONS.md` ordered acceptance and exact host commands | Not assessed | No live rights/capability/delivery, running gateway/version, actual browser/host or protected paired recovery evidence; existing operator gates remain |
| All cited source constraints: ADR 0001 C1, `../homelab/docs/planning/adrs/0001-adopt-gatus-discord-and-healthchecks-for-monitoring.md` | Accepted, decider `homelab operator`, null supersession; both Traefik routes use `private-only`, app data routes use authenticated dependency | Met in definitions | Actual private reachability remains Not assessed |
| ADR 0001 C2, same source | Both tier `env_file: [.env]`; Config/CLI protected bootstrap; runbook SOPS/root-only ownership and no bot/private holdings mounts; supplied image/redaction checks | Met locally | Actual host permissions/secrets remain Not assessed |
| ADR 0001 C3, same source | Sender HTTPS to fixed private Hermes route; receiver direct fixed Discord target; no alternate ingress or bot credential in app | Met in source/definitions | Actual delivery remains Not assessed |
| ADR 0001 C4, same source | Existing private HTTPS router/middleware; no public service or tunnel added by scoped homelab diff | Met in definitions | No observed-host claim |
| ADR 0001 C5, same source | Scoped homelab diff adds app/routes/inventory only; pending/staging Gatus exemptions preserved; no metrics-scale stack | Met in definitions | No business-source drift or stale/source-gap alert justified |
| NFR-007 test ownership/budgets | Tracked eight `tests/test_*.py` modules plus conftest; supplied 36-definition total; existing Hermes module extended, no new homelab test harness | Met as supplied/inventoried | Prior tests pass but do not establish the four missing lifecycle boundaries |
| Material implementation-time updates | Changes record canonical Hermes wrapper/isolation, restored exact watchlist, reviewed cutoff distinctions, state/sender pointers, context exclusion correction and operator-bound closeout; matching current task guidance | Supported | Evidence-backed clarifications preserve requirements/dependencies/map; source bugs are findings, not approved divergences |

### Critique and Follow-Up Assessment

| Critique or decision | Assessment |
|---|---|
| PC-001 / D16 | New wire/retry/redaction/test contract is explicit and supplied joint contract passed; no default sibling import. No additional finding adopted here |
| PC-002 / D15 | Entered-cost formula correction is present and numerically tested. RV-001 identifies a distinct later edit/cache inconsistency, not a missing denominator decision |
| PC-003 / D17 | Config and receiver enforce tier route/environment; staging has independent state and forced automatic pause. Actual secrets/targets remain operator-owned |
| PC-004 / D14/D20 | Seven-month faithful selected constituents versus seven-day full batches, versioned IV warm-up and first-capture coverage are consistent; fixture sizing is explicitly non-live |
| PC-005 / D16/D18 | Isolated Hermes base/commit and focused baseline/regressions recorded; runbook pause-first rollback/receipt recovery and non-sending installed-route checks are present but not claimed executed |
| PC-006 | `/healthz` is consistent across app, image, generated metadata/private route and promotion runbook; readiness remains separate but RV-003 finds incorrect current-work selection |
| PC-007 / D18 | Disabled scaffold precedes actual source publication; publication/host/browser work remains unchecked; no dependent operator work falsely marked complete |
| PC-008 / D13/D19 | Pinned Python/uv, frozen check dependency and actual tokenless no-network smoke replace undefined fixture mode. Actual CI is separately pending |
| PC-009 / D11/D18 | Read-only diagnostic, source-time checks, outbound allowlist and visible/private/right attestation implemented. RV-002 identifies failure to apply current acceptance at cached scanner presentation |
| Other confirmed direction | No accounts/orders, holdings import, paid provider/channel purchase or LLM action added; conservative threshold defaults remain research rules, not profitability evidence |

* Latest critique remains the original completed `Revise` plus nine planner correction dispositions; no invented second-critique Pass.
* Material revisions: Supported evidence clarifications and downstream pointers; no requirement/dependency/business-source departure requiring an unrecorded user decision.
* Dependent-work pause assessment: Scaffold merge/publication/activation barriers retained; unchecked work is not presented as deployed.
* Business Alignment reconciliation: The changes record's no-divergence statement is supported for cited ADR C1-C5 in local source/definitions. No actual-host conformance inferred; source accepted/current, no stakeholder note needed.

| Follow-up item | Why outside immediate scope | Owner or next action | Assessment and route |
|---|---|---|---|
| Optional SMS/email | Existing requested Hermes path retained; no recipient/provider/cost authorization | User/operator supplies a concrete later channel need | Distinct optional follow-up; not a defect or fallback |
| Immediate historical IV backfill | No compatible entitled historical series established; explicit six-month warm-up accepted | User/app owner requests and supplies compatibility evidence before separate planning | Distinct follow-up; not fabricated into current eligibility |
| American/dividend-aware engines and backtesting | Model approximation and unvalidated strategy are disclosed; no such first-release requirement | User/app owner requests separate model/empirical work | Distinct follow-up, not evidence that present European formulas are wrong |
| Broker/order sync | Explicitly excluded read-only/manual boundary | User requests separately scoped authority/design | Distinct follow-up; no current action |
| Multi-user access / independent worker / PostgreSQL scale | Initial accepted architecture is private single-user, one process/local SQLite | App owner supplies new requirements or measured scale evidence | Distinct follow-up; not active-plan work |

### Reviewer Self-Check

* [x] Every supplied material requirement, marker, update, critique disposition, validation, blocker and follow-up assessed or explicitly limited.
* [x] Findings substantive, evidence-grounded, severity-graded, stable and individually routed.
* [x] Assessed execution/outcome, validation limits and route proposals internally consistent; final parent decisions remain pending walkthrough.
* [x] Missing evidence distinguished from demonstrated defects.
* [x] Standard comparison bounded; no cosmetic suggestions or exhaustive strengths.
* [x] Only this review record changed; no validation executed; no helpers used.
* Checked boundary: Completed local source/definitions, supplied validation, fourteen task markers, eighteen requirement IDs, material plan updates, nine critique corrections, cited ADR constraints and every plan follow-up.
* Missing or limited evidence: Actual `P06-T02` source CI/publication/pin and `P06-T03` protected deployment/browser/live/right/audience/paired recovery; source-identified regression cases not executed in Review.
