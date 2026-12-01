<!-- markdownlint-disable-file -->
# RPI Plan Critique: Swings options analysis and alerts

## Metadata

* Task ID: `swings`
* Critique date: `2026-11-30`
* Plan: .copilot-tracking/plans/2026-11-30/swings-plan.md
* Critique execution: Complete
* Critique depth: standard
* Depth provenance: skill default; no request for deep critique or skip.
* Critique type: initial
* Earlier critique: not applicable.

## Inputs and Criterion Boundary

* Task context: plan a private options-analysis app with IV inversion, Greeks, five-day scenarios, target/stop/DTE alerts, volume shelves, washout/IV scanner and strike candidates; integrate existing homelab and Hermes Discord; reuse TradingAgents' Tradier credential; SMS/email optional.
* Primary evidence: .copilot-tracking/research/2026-11-30/swings-research.md, F1-F8, C1-C12/W1-W22, E1-E2.
* Supplied code/document evidence: ../TradingAgents/tradingagents/dataflows/vendors/tradier.py; ../TradingAgents/tests/test_finnhub_tradier.py; ../homelab/AGENTS.md; ../homelab/docs/ONBOARDING.md; ../homelab/services/_template/README.md; ../homelab/services/_template/build-deploy-staging.yml; ../homelab/scripts/new-app.sh; ../homelab/scripts/promote-app.sh; ../homelab/docs/planning/adrs/0001-adopt-gatus-discord-and-healthchecks-for-monitoring.md; ../../.hermes/hermes-agent/gateway/platforms/webhook.py; ../../.hermes/hermes-agent/tests/gateway/test_webhook_deliver_only.py.
* Decisions and requirements: complete plan, D11-D19, FR-001-FR-010, NFR-001-NFR-008; six phases/fourteen tasks including their Goals, Requirements, Details, References and dependencies.
* Boundary: assess the supplied implementation plan, not implemented software or financial profitability. No source edits, open-ended research, credentials/private config/holdings reads, live provider/account calls, notification sends or host mutation.
* Subagents: four read-only RPI Plan Critic lenses required for this multi-phase standard assessment. Runtime selects model and reasoning effort; no user-specified override exists.

## Lens Assessments

| Lens | Scope | Reasoning effort and source | Status | Candidates |
|---|---|---|---|---|
| Coverage | All requirements, phases and tasks against confirmed user direction | Host default; runtime override policy | Complete | Notification validation/redaction and pre-release contract evidence adopted into PC-001. Other candidates rejected as requirement restatement or already-covered composition; details below |
| Evidence | Complete plan against supplied research and source contracts | Host default; runtime override policy | Complete | Position-cost ambiguity adopted as PC-002. Parent closed the critic's Partial source-context gap against the original user prompt; attribution candidates contradicted by that prompt |
| Executability | All phase/task dependencies, environments, checks and budgets | Host default; runtime override policy | Complete | Adopted health PC-006, scaffold ordering PC-007, offline/tooling mode PC-008; merged wire/contract PC-001, tier provisioning PC-003, capture-start PC-004, gateway baseline PC-005 and capability evidence PC-009. Other candidates rejected below |
| Risk | Shared-system, external effects, operational gates and material residual risk | Host default; runtime override policy | Complete | Adopted environment isolation PC-003, replay-window limits PC-004, shared-gateway rollback PC-005, enable timing PC-007, and audience/use-rights gate PC-009; other candidates rejected or merged as explained below |

## Coverage Assessment

| Requirement, research, phase, or task ID | Coverage | Evidence or concern |
|---|---|---|
| FR-001-FR-010, NFR-001-NFR-008 | Covered with corrections below | Every requirement has task ownership; identified wire/basis/health/bootstrap gaps are scoped to PC findings |
| P01-P03, research F5-F8 | Partial | Cost denominator and long-window replay/start semantics need PC-002/PC-004 |
| P04 | Covered | Authenticated UI, session-aware jobs, state/outbox and explicit eligibility; health wiring clarified by PC-006 |
| P05, research F3-F4 | Partial | PC-001/PC-003/PC-005 make new wire semantics, tier isolation and shared deployment checkable |
| P06, research F1 | Partial | PC-006-PC-009 resolve health, scaffold-before-pin, offline checks and operator capability/audience gates |
| User Tradier and optional SMS/email direction | Covered | Primary provider selected without credential reads; optional transport remains outside mandatory first release |

## Verdict

* Verdict: Revise.
* Rationale: two High release-wiring/order gaps and seven Medium corrections need the planning parent's direct revisions. No Critical finding or current user-decision blocker.

## Findings

<!-- rpi:critique id=PC-001 -->
### PC-001 [Medium]: Make the new notification boundary checkable end to end

* Related IDs: FR-009, NFR-001/NFR-004/NFR-006/NFR-007, P02-T01, P05-T01/T02.
* Evidence: plan P05 requires expiry/size/identity/destination checks and sanitization, but its test ownership names receipt/retry states without those boundary cases; the real sender/receiver check is conditional. Existing gateway tests already provide an aiohttp server and fake target.
* Concern: the newly invented opt-in wire contract needs explicit rejection semantics and a named semantic test owner, not only independent happy-path receipts. Provider-error redaction also needs a concrete assertion; image inspection is already assigned and is not a separate gap.
* Impact: malformed, oversized or mention-bearing input and a sender/receiver mismatch could reach operator activation without focused semantic evidence.
* Smallest useful change: assign parameterized receiver validation and sender sanitization/redaction checks within current budgets; define rejection statuses and request-ID precedence; require one isolated local real-sender/real-receiver/fake-Discord check without a default-CI sibling dependency. State how due retries run independently of market polling.
* Action owner: planning parent.
* Exact resolving evidence: P05 contract/test ownership names the rejection matrix, immutable ID/body and bounded retry driver; P02 owns redaction assertions; P05-T02 has a reproducible isolated contract-check boundary.
* Decision route: direct planner correction; no new channel or execution authority.

Coverage candidate disposition: rejected the shelf dependency claim because the pure scenario function accepts an optional target and later composition already depends on shelf detection. FR-001 and P04-T01 already own watchlist/settings/dated inputs and authenticated diagnostics; demanding repeated form inventories is not missing coverage. DTE/hysteresis/expiry, retention/budgets, liveness and release checks already have owning task Requirements; blanket demands to enumerate every parameter row or repeat requirements per operator gate do not establish an acceptance gap. The eight-module/36-definition arithmetic is valid.

<!-- rpi:critique id=PC-002 -->
### PC-002 [Medium]: Distinguish saved-position cost from a candidate entry midpoint

* Related IDs: FR-001/FR-007/FR-008, P03-T01/T03, P04-T02, research F7.
* Evidence: candidate targets explicitly use indicative entry midpoint; monitor Requirements say bid-side values trigger profit/loss rules without expressly defining the saved position's percentage denominator.
* Concern: the two valid bases are not joined by an explicit saved-position rule.
* Impact: an implementation could apply current midpoint-based candidate targets to an existing position instead of its entered cost.
* Smallest useful change: saved-position targets/floors and percentage returns use positive per-share entered cost; midpoint-based levels apply only to unsaved candidates. Quote edits cannot reset cost or its rule baseline.
* Action owner: planning parent.
* Exact resolving evidence: P03-T01 and P04-T02 state the cost basis and one focused differing-cost/midpoint case is owned by existing pricing/monitor tests.
* Decision route: direct planner correction; implements the supplied reference.

Evidence candidate disposition: the original user-pasted reference explicitly contains +25%, -7%, r=0.042, seven-day earnings, the 0.62-delta idea and `dte - 5` calendar-day arithmetic. Missing repetition in research is not evidence that these user requirements are unsupported; those attribution findings are rejected. The executive summary describes the planned app, not an already existing manual-earnings implementation. The critic's Partial status reflected missing original-prompt context; the parent closed that narrow gap directly. Already-verified source observations remain bounded by the research's runtime limitations.

<!-- rpi:critique id=PC-003 -->
### PC-003 [Medium]: Isolate the staged notification route and configuration

* Related IDs: FR-009, NFR-001/NFR-008, P05-T02, P06-T02/T03.
* Evidence: P05 names only `/webhooks/swings-alerts`; P06 simultaneously requires separate tier HMAC secrets and alert state.
* Concern: one configured route cannot use two independent secrets/fixed destinations with the stated receiver contract.
* Impact: enabling a staged send could fail authentication or mix production/staging events.
* Smallest useful change: production and optional staging use distinct route names, secrets and receipt namespaces; staging stays unscheduled/notification-disabled and any deliberate test uses an explicit isolated target. Define tier configuration names and password/session/HMAC bootstrap ownership.
* Action owner: planning parent.
* Exact resolving evidence: per-tier route/configuration table, environment-scoped request IDs and activation check reject mismatched environments; no secret values.
* Decision route: direct planner correction within existing isolation intent.

<!-- rpi:critique id=PC-004 -->
### PC-004 [Medium]: Bound historical replay claims and the start of warm-up

* Related IDs: FR-005, NFR-002/NFR-004, P01-T02, P03-T02, P06-T03.
* Evidence: raw payloads expire after seven days while normalized IV history spans six months; the summary says collection starts immediately although all schedulers remain disabled until activation.
* Concern: a normalization bug discovered later cannot necessarily rebuild a six-month comparable series, and the collection clock has no actual start before activation.
* Impact: unexpected loss of historical eligibility or an overstated ready date.
* Smallest useful change: preserve the faithful daily source constituents needed for retained IV observations beyond the full-batch retention window, or explicitly accept limited replay and restart incompatible history. Start coverage at the first successful scheduled capture after operator enablement.
* Action owner: planning parent.
* Exact resolving evidence: retention/method-version/recovery trade-off and coverage-start semantics agree in state, analytics, summary and release gate.
* Decision route: direct planner correction; no historical-data purchase.

<!-- rpi:critique id=PC-005 -->
### PC-005 [Medium]: Give shared-gateway changes an explicit rollback boundary

* Related IDs: FR-009, NFR-004/NFR-007, P05-T01, P06-T03.
* Evidence: the receiver is shared Hermes source; risk rows require worktree inspection but the deployment gate names only gateway version/route, not prior revision, rollback or unchanged-route post-restart checks.
* Concern: a locally tested opted-in path does not prove a safe shared-gateway restart.
* Impact: unrelated Hermes routes could remain degraded after activation without a rehearsed recovery boundary.
* Smallest useful change: carry pre-edit worktree/base checks into P05, name focused baseline/regression modules, and assign operator previous-version/receipt-backup/rollback plus non-sending existing-route readiness checks.
* Action owner: planning parent.
* Exact resolving evidence: P05 and P06 distinguish isolated development from operator installation/restart, preserve local edits and old route behavior, and document rollback evidence.
* Decision route: direct planner correction, not permission to edit/restart a running installation during planning.

Risk candidate disposition: the asserted High pre-edit ownership omission is rejected as a separate finding because the risk table and repository instructions already require inspection/preservation; its useful operational boundary is included in PC-005. A weekly manual earnings owner and override already exist in FR-001/P02/P03 and the metadata risk row. Historical warm-up is explicitly disclosed, no immediate-history deadline was requested, and inventing a paid feed would conflict with current direction; no acknowledgment-only decision is required. Existing backup destinations are uninspected, so no claim of actual off-site disclosure or unsafe copy is adopted. Private-only applies to every route; “public liveness” does not establish an Internet router. Rotation enhancement and theoretical test-budget concerns do not justify separate standard findings.

<!-- rpi:critique id=PC-006 -->
### PC-006 [High]: Bind one unauthenticated private liveness path across homelab

* Related IDs: FR-010, NFR-001/NFR-008, P01-T01, P04-T01, P06-T01/T02/T03.
* Evidence: new-app defaults `--health-path` to `/`; promote-app reads `# homelab-health` and requires exactly HTTP 200. The planned root UI requires login, but no concrete health path joins the container, generator and promotion contracts.
* Concern: default scaffold wiring can probe a login redirect rather than process liveness.
* Impact: promotion fails or Gatus monitors the wrong condition despite a healthy application.
* Smallest useful change: use `/healthz` returning 200 without app login but only inside the private network; wire Docker HEALTHCHECK, generator flag, promotion comment and Gatus consistently. Keep monitor readiness separate.
* Action owner: planning parent.
* Exact resolving evidence: task Requirements and generator invocation name `/healthz`, `/readyz` has separate closed/paused/degraded semantics, and health/auth checks prove neither leaks position state.
* Decision route: direct planner correction within the confirmed private deployment.

<!-- rpi:critique id=PC-007 -->
### PC-007 [High]: Scaffold before source CI attempts to pin staging

* Related IDs: NFR-008, P06-T01/T02/T03, research F1/C9.
* Evidence: the supplied build-deploy template exits unless the staged Compose file already exists with one pin. The assessed plan makes stack scaffolding depend on the CI/image task that requires this pin. Onboarding defers Gatus enrollment until enable; browser evidence requires a running stage.
* Concern: the first source-main pipeline has a missing prerequisite and some evidence is scheduled before its environment exists.
* Impact: first publication/pin fails, or the implementer bypasses gates and creates premature monitoring.
* Smallest useful change: order disabled scaffolding and operator merge before first source-main publication/pinning, then stage enable/browser acceptance, then promotion/production enable. Retain pending-enable Gatus and its canonical enable helper, and respect strict repo checks/changed-path convergence.
* Action owner: planning parent.
* Exact resolving evidence: coherent P06 task order/dependencies, explicit first-push prerequisite, no browser proof in a definitions-only task, and operator enable/revision evidence rather than manual marker deletion.
* Decision route: direct planner correction; no new architecture or production authority.

<!-- rpi:critique id=PC-008 -->
### PC-008 [Medium]: Define the offline smoke and CI check boundary

* Related IDs: NFR-003/NFR-007/NFR-008, P01-T01, P06-T01/T02/T03.
* Evidence: “fixture mode” is used for container/staging smoke without a corresponding runtime mode, while the copied CI template only builds/pushes/pins and the type checker remains unnamed until a mypy command appears.
* Concern: a required check depends on invented configuration or may not gate publication.
* Impact: rework to build/stage safely, or unvalidated artifacts reach staging.
* Smallest useful change: smoke without a market token and with polling/notifications off, exercising explicit not-configured behavior; choose mypy, pin the project interpreter/toolchain, and add a real check job which build/publish depends on. Name the existing CI/DinD venue without assuming local Docker.
* Action owner: planning parent.
* Exact resolving evidence: P01 runtime/tool choice and P06 offline/CI requirements agree; no undefined fixture provider and no default live calls.
* Decision route: direct planner correction.

<!-- rpi:critique id=PC-009 -->
### PC-009 [Medium]: Bound activation evidence and outbound disclosure

* Related IDs: FR-002/FR-009, NFR-001/NFR-002, P02-T02, P05-T02, P06-T03.
* Evidence: the plan defers capability/channel settings but does not state minimal outbound fields, an audience/use-rights check, or the specific market-only evidence that makes a capability setting verified.
* Concern: permissions for a destination and possession of a key do not establish which derived information may be sent or demonstrate the live-data gate.
* Impact: a broad channel or a bare capability toggle can undermine the intended private, freshness-gated release.
* Smallest useful change: default to minimal contract/rule/as-of fields without quantity/cost/portfolio totals; operator confirms intended audience and applicable personal-display/notification rights before enable. Store one bounded underlying quote and option quote/chain capability result with source times/environment/checked-at; fail closed on ambiguity.
* Action owner: planning parent for gate wording; operator for later evidence.
* Exact resolving evidence: P05 field allowlist, fixed target with no payload placeholders, and P06 opt-in market-only/audience/rights checklist; no credential/account/message-history inspection now.
* Decision route: direct planner correction preserving deferred operator settings; no response required during planning.

Executability candidate disposition: the diagram shows code roles inside one source box, not separate containers; explicit single-process/single-pin requirements control it. Request identity is already supplied by X-Request-ID/event_id, so no new caller field is justified; PC-001 clarifies terminology/precedence. Default backup producer/destination and live Docker availability are uninspected, so no actual unsafe backup or missing host tool is inferred; backup/restore already has P01/P06 owners. Git initialization/publication ownership and image inspection are assigned already. Exact keystrokes, every layer-check tool and a fully enumerated parameter-to-test map are implementation judgment, not separate plan findings. Retry timing is clarified under PC-001 without asserting that “up to eight” promises eight sends.

## Strengths and Residual Risk

* Independent deterministic app, real read-only Tradier prior art, model/quote provenance, explicit unavailable/history states and no order authority fit confirmed direction.
* Hermes failure reproduction supports hardening rather than silent fallback. The plan already accepts external-delivery ambiguity without claiming exactly once.
* Actual token rights, route/host configuration, optional channel choice and historical warm-up remain operator/data gates. The critique establishes no live readiness or financial performance.

## Questions or Blocking Evidence Gaps

No unanswered material planning decision. Later operator capability, audience, secrets and deployment evidence remains required by the plan.

## Limitations

* Read-only plan assessment cannot establish private entitlements, live Discord receipt, host convergence, strategy performance or application test success.
* No visual Mermaid preview is claimed.
* Lens effort is host default rather than an explicit override because the host allows overrides only with current user direction.
* This is one completed assessment of the pre-correction plan; the parent records correction dispositions without a second critique. The Evidence critic initially lacked the original pasted reference; the parent resolved those attribution candidates against the actual prompt.

## Recommended Next Action

* Highest-impact findings: PC-006 and PC-007, release health wiring and scaffold-before-pin ordering.
* Severity counts: Critical 0; High 2; Medium 7; Low 0.
* Action owner: planning parent.
* Smallest next action: record all nine findings open in the plan, apply the direct corrections, and verify final artifact consistency; do not implement.
* User response required: no.
