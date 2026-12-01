<!-- markdownlint-disable-file -->
# RPI Changes: Swings options analysis and alerts

## Metadata

* Task ID: `swings`
* Related plan: [.copilot-tracking/plans/2026-11-30/swings-plan.md](../../plans/2026-11-30/swings-plan.md)
* Implementation date: `2026-11-30`
* Scope: Full plan; subsequent standalone implementation includes applicable `RV-001` through `RV-004` as ordinary repairs of existing requirements.

## Execution Status

* 2026-12-01 recheck: `P03-T03` and `P04-T01` were reopened and restored after preserving scanner failure explanations and passing the full checks.
* Status: Eligible local implementation complete and verified; full-plan publication/activation remains Blocked on operator gates.
* Completed scope markers: `P01`, `P01-T01`, `P01-T02`, `P02`, `P02-T01`, `P02-T02`, `P03`, `P03-T01`, `P03-T02`, `P03-T03`, `P04`, `P04-T01`, `P04-T02`, `P05`, `P05-T01`, `P05-T02`, `P06-T01`.
* All remaining active-plan markers: `P06`, `P06-T02`, `P06-T03`.
* Current local evidence: Ruff, formatting, mypy, 105 pytest cases and `git diff --check` passed on 2026-12-01. A scanner-error regression failed before its fix and passed afterward.
* Candidate identity: Application commit `923f5ce46b9f46dd11f9bc409560f558ca1e40d3` was pushed to `fix/swings-review-findings`. Its pre-commit `git diff --binary -- src tests` SHA-256 was `dd238b1044e26851dc9562f5589b8c35048bdac0ccd526a8a938409626bf8538`. The earlier local image `swings:rv-fixes-20261130`, `sha256:ef0f83477506a1860a8b7681e50d83262fb4a0aaafc606bc53680da39eb3d6b3`, predates the final scanner-error clarification and was not rebuilt in this invocation.
* Venue update: The earlier shared-root capacity incident was no longer present on 2026-12-01; `df -h .` reported 498 GiB available.

## Execution Summary

The original full-plan implementation completed twelve of fourteen tasks and all eligible local packaging. The subsequent explicit Review found four lifecycle defects. The new standalone `/rpi-implement` reopened `P01-T02`, `P03-T03`, `P04-T01`, `P04-T02` before source changes, repaired them in dependency order, reproduced each defect before its fix and restored their checked markers after focused evidence. No second Review is required or invoked.

Full-plan completion and deployment acceptance are not claimed. Scaffold merge, actual source-main CI publication/staging pin, private rights/capability/visible delivery, gateway installation, paired host recovery and observed activation remain operator-owned. No live Tradier call, message, holdings/credential inspection, protected-host SSH, image publication or protected service change occurred.

## Completed Work

### Position analysis stays bound to its captured inputs

* Related task: `P01-T02`; `RV-001` across `P03-T01`/`P04-T01`.
* Files: [src/swings/models.py](../../../src/swings/models.py), [src/swings/state.py](../../../src/swings/state.py), [src/swings/work.py](../../../src/swings/work.py), [src/swings/web.py](../../../src/swings/web.py), [tests/test_web.py](../../../tests/test_web.py).
* Behavior: Analytical position edits invalidate derived analysis atomically with the save. Captures bind all non-rule position inputs; dashboard reads reject mismatched/unbound legacy data, including an old in-flight refresh finishing after an edit. Rule-only/no-op edits preserve compatible analytics. Existing cost/rule/identity event-version semantics remain unchanged.
* Validation: Seven rows in the existing lifecycle definition cover cost, quantity, contract side/identity, shelf, projection, rule-only and no-op. Cost case failed against unchanged source at retained-cache assertion. After repair, state/web passed 15 cases; mypy passed 15 source files and affected formatting passed. Real analysis, SQLite and authenticated HTML, no live data.

### Retained scanner matches cannot outlive their current gates

* Related task: `P03-T03`; `RV-002` at the `P04-T01` presentation boundary.
* Files: [src/swings/work.py](../../../src/swings/work.py), [src/swings/web.py](../../../src/swings/web.py), [tests/test_web.py](../../../tests/test_web.py), [tests/test_monitor.py](../../../tests/test_monitor.py).
* Behavior: Capture binds actual saved strategy/assumptions/earnings/history-review and private provider identity before async source work. Validity ends at the oldest participating quote/trade deadline, not merely capture time. Read pages recheck time, current capability, input binding, earnings horizon and supported session without provider access/storage mutation. Invalidated results preserve original dated evidence and failure explanations but become historical/provisional, never eligible.
* Validation: Existing authenticated rendering case failed on unchanged source for future-dated eligibility. Coverage includes expiry/clock rollback, revoked capability, excluding earnings POST, approaching earnings horizon, setting changes and token rotation even after renewed capability. A 2026-12-01 regression reproduced a hidden provider-failure reason before the fix; the full 105-case suite and static checks passed afterward.

### Readiness reflects current expected work, not historical failures

* Related task: `P04-T01`; `RV-003`.
* Files: [src/swings/runtime.py](../../../src/swings/runtime.py), [src/swings/web.py](../../../src/swings/web.py), [tests/test_web.py](../../../tests/test_web.py), [tests/test_monitor.py](../../../tests/test_monitor.py).
* Behavior: Scheduling/readiness share current symbol/session/tick identities. Removed-symbol, old-session, off-window, closed and paused jobs cannot independently poison readiness. Failed currently expected poll/scans and a dead loop still produce non-sensitive `503`; historical diagnostics remain. Intentionally empty configurations no longer create unnecessary no-op polling jobs.
* Validation: Existing web case failed on unchanged source for empty work plus a removed failed scan. After repair, web/monitor passed 14 cases covering current failures/recovery, daily-window applicability, closed/empty/paused readiness, retained rows and loop failure. Ruff/format/mypy passed after correcting a long SQL string and annotating the job map.
* Dependent pointer: `P04-T02` Guidance now names `Runtime.expected_jobs(now)` as the shared dispatch/readiness boundary. Current-tick test uses a nonempty watchlist for actual expected work.

### Active ETF positions retain their supported regular session

* Related task: `P04-T02`; `RV-004`.
* Files: [src/swings/runtime.py](../../../src/swings/runtime.py), [tests/test_monitor.py](../../../tests/test_monitor.py).
* Behavior: Polling close derives from both active-position and watchlist symbols, independently of scanner membership. Ordinary equities retain their regular close; late-close ETFs get due current-tick polling until their actual cutoff, including supported early closes.
* Validation: Existing current-tick/restart definition parameterized over ETF/stock, empty/equity-only watchlist and normal/early-close dates. First ETF row failed before the repair. Web/monitor then passed 18 cases including real fake-HTTP quote-to-position analysis during the extension, exact-close suppression and unchanged stock closure. Ruff/format/mypy passed.

### Reproducible, fail-closed private runtime

* Related task: `P01-T01`.
* Files: [pyproject.toml](../../../pyproject.toml), [uv.lock](../../../uv.lock), [.python-version](../../../.python-version), [src/swings/config.py](../../../src/swings/config.py), [src/swings/cli.py](../../../src/swings/cli.py), [src/swings/web.py](../../../src/swings/web.py), [tests/test_state.py](../../../tests/test_state.py), [README.md](../../../README.md), [.gitignore](../../../.gitignore).
* Behavior: Local unpublished repository, Python `3.12.13`/uv `0.11.2`; validated secrets, documented Tradier origins, tier-specific HTTPS webhook configuration and off-by-default work. Protected hidden-input password bootstrap and one server process; non-sensitive liveness.
* Historical validation: Ruff/mypy/format and initial state case passed. Explicit dev `httpx2` supports current Starlette TestClient; asyncio fixture scope resolved toolchain warnings without suppression.

### Transactional, restart-safe local state

* Related task: `P01-T02`.
* Files: [src/swings/state.py](../../../src/swings/state.py), [src/swings/models.py](../../../src/swings/models.py), [src/swings/web.py](../../../src/swings/web.py), [tests/test_state.py](../../../tests/test_state.py).
* Behavior: SQLite/WAL migrations, bounded busy waits, unique daily/job/episode identities and exclusive instance guard; positive manual standard positions, rule versioning and unsent-event invalidation. Seven-day faithful batches and separate seven-month daily source constituents. SQLite-supported snapshot/restore.
* Historical validation: Five real state tests plus Ruff/format/mypy passed: rollback, restart/guard, edit/closure, WAL restore and retention. Current analytical cache repair supplements this earlier implementation.

### Read-only, provenance-preserving market adapter

* Related task: `P02-T01`.
* Files: [src/swings/market.py](../../../src/swings/market.py), [tests/test_market_data.py](../../../tests/test_market_data.py).
* Behavior: Four explicit market GET interfaces, header-only token, no redirect/proxy/fallback; bounded payload/concurrency/budget and quota-aware suspension. Singleton/list/null normalization preserves quote/trade/Greek/size/deliverable/environment evidence and explicit rejections; auth invalidates capability.
* Historical validation: Ruff/mypy and 15 provider cases across five definitions passed, including fake-token/body redaction. No live calls. Official current quote/chain pages checked; superseded URLs return 404.

### Calendar-aware, freshness-gated capability and metadata

* Related task: `P02-T02`.
* Files: [src/swings/calendar.py](../../../src/swings/calendar.py), [src/swings/cli.py](../../../src/swings/cli.py), [tests/test_calendar.py](../../../tests/test_calendar.py).
* Behavior: Real XNYS holiday/DST/early-close sessions, close-minus-15-minute scanner and verified bounded option cutoff rules. Independent quote/trade/future/skew/identity gates; dated seven-day earnings/override and assumptions. Explicit market-only `swings capability --confirm-rights` saves sanitized configuration-bound acceptance; ambiguity fails closed.
* Historical validation: Ruff/format/mypy and 12 calendar cases across four definitions passed, including real diagnostic through fake HTTP and credential/origin invalidation. No live diagnostic.

### Explicit European-model prices, Greeks and dated scenarios

* Related task: `P03-T01`.
* Files: [src/swings/pricing.py](../../../src/swings/pricing.py), [tests/test_pricing.py](../../../tests/test_pricing.py).
* Behavior: Dividend-aware discounted-bound BSM/Brent IV; theta/day, vega/point, terminal payoff, unavailable expired IV/Greeks and dated calendar/session scenarios without fabricated life or raised IV floor. Positive entered per-share cost defines saved returns/targets, unlike candidate midpoint.
* Historical validation: 12 independent numerical cases across five definitions, including parity, IV round-trip, finite differences with zero/nonzero yield, discounted-put, expired/invalid and horizon/cost/floor boundaries; Ruff/format/mypy passed.

### Comparable historical context without invented backfill

* Related task: `P03-T02`.
* Files: [src/swings/scanner.py](../../../src/swings/scanner.py), [tests/test_scanner.py](../../../tests/test_scanner.py).
* Behavior: Completed-session 20/60 log-return RV, deterministic 60-session/40-bin approximate shelves, ATM total-variance-time interpolation without extrapolation, retained faithful selected constituents and six-month elapsed/first-session/100-point/90-percent coverage. No fabricated/mixed-method backfill.
* Historical validation: Three real transformation/state cases exercise history inconsistency, interpolation, daily idempotency, rank/percentile and sparse/constant/warming boundaries; Ruff/format/mypy passed.

### Explained washout and bounded candidate screening

* Related task: `P03-T03`.
* Files: [src/swings/scanner.py](../../../src/swings/scanner.py), [src/swings/models.py](../../../src/swings/models.py), [tests/test_scanner.py](../../../tests/test_scanner.py).
* Behavior: Explicit partial pass/fail/unavailable scanner filters, actual two-prior-session washout, inclusive rank/delta/DTE bounds and exclusive spread ceiling, dated earnings/override, deterministic preferred-delta ranking and explicitly not-order-ready unknown increments.
* Historical validation: Ten scanner cases within five total definitions plus Ruff/format/mypy. Entered cost versus candidate midpoint, two-session reference, earnings/override, capability and spread/identity/time exclusions covered. Not profitability evidence.

### Authenticated, persistent private workflows

* Related task: `P04-T01`.
* Files: [src/swings/auth.py](../../../src/swings/auth.py), [src/swings/web.py](../../../src/swings/web.py), [src/swings/templates/](../../../src/swings/templates/), [src/swings/static/style.css](../../../src/swings/static/style.css), [tests/test_web.py](../../../tests/test_web.py).
* Behavior: Revocable expiring Secure/HttpOnly/SameSite sessions, Argon2/throttle/CSRF, private CRUD/settings/diagnostics and explicit provider/disabled/unavailable status. Read pages never fetch market data; refresh is an explicit debounced request. Liveness is separate from monitor readiness.
* Historical validation: Four definitions covered auth/forms/lifecycle/offline rendering; joint web/scanner/calendar selection passed 26 cases. Browser/staging acceptance remains operator-gated.

### Unattended session jobs and atomic alert episodes

* Related task: `P04-T02`.
* Files: [src/swings/monitor.py](../../../src/swings/monitor.py), [src/swings/runtime.py](../../../src/swings/runtime.py), [src/swings/work.py](../../../src/swings/work.py), [src/swings/web.py](../../../src/swings/web.py), [tests/test_monitor.py](../../../tests/test_monitor.py).
* Behavior: One lifespan-owned loop, current-session/tick identities and no missed-tick replay; independent bounded market/send tasks. Bid-side cost-based price rules, loss/underlying/DTE meanings, two-point hysteresis and version/closure/expiry invalidation commit episodes with immutable minimal outbox events atomically. Daily source archive follows capability/window gates.
* Historical validation: Aggregate 62 cases across seven modules then passed. Four monitor definitions covered restart, concurrency, bid-vs-midpoint/staleness, re-arm/stops, pause, rollback, DTE/version and fake-HTTP composition. Dead runtime gave readiness 503 while liveness stayed 200. Current repairs extend these same definitions.

### Durable opt-in literal Discord receipts

* Related task: `P05-T01`.
* Files: [.dependencies/hermes-agent/gateway/platforms/webhook.py](../../../.dependencies/hermes-agent/gateway/platforms/webhook.py), [.dependencies/hermes-agent/gateway/platforms/webhook_receipts.py](../../../.dependencies/hermes-agent/gateway/platforms/webhook_receipts.py), [.dependencies/hermes-agent/tests/gateway/test_webhook_deliver_only.py](../../../.dependencies/hermes-agent/tests/gateway/test_webhook_deliver_only.py).
* Behavior: Explicit static tier-matched HMAC deliver-only route; private durable digests/leases, commit-before-delivered acknowledgment, seven-day receipts, restart duplicate/conflict/known-failure/pending/uncertain states. Strict identity/schema/body/text/expiry, fixed destination and no skills/agent; generic route body unchanged. Uncertain external acceptance may duplicate, never exactly-once.
* Historical validation: Isolated Python `3.12.13`, Hermes base `d8cad49f1c84c67bb0b153db101e33b79a6bab62`; 83-case baseline and 112 final regressions via canonical hermetic four-module wrapper, plus helper Ruff. Eight added definitions within budget. Actual runtime installation is not inferred.

### Immutable signed sending with explicit receiver acceptance

* Related task: `P05-T02`.
* Files: [src/swings/notifications.py](../../../src/swings/notifications.py), [src/swings/monitor.py](../../../src/swings/monitor.py), [src/swings/runtime.py](../../../src/swings/runtime.py), [src/swings/web.py](../../../src/swings/web.py), [src/swings/cli.py](../../../src/swings/cli.py), [tests/test_notifications.py](../../../tests/test_notifications.py), canonical receiver module above.
* Behavior: Exact immutable bytes/IDs signed by HMAC-SHA256 through verified TLS; matching delivered receipts only. Pending/retryable/uncertain/terminal/expired/suspended/dead-letter states, independent five-second dispatch, bounded jitter/retry/expiry and relevance. Structured mention/link suppression excludes quantity/cost/notes.
* Behavior: Default off; deliberate synthetic test and separate visible/private-audience/data-rights acceptance. Receiver/secret/session/CA changes invalidate acceptance. No alternate channel.
* Historical validation: All 95 application cases/static checks passed before Review; receiver 112 regressions with optional integration intentionally skipped by default. In disposable Hermes environment, installed only editable Swings after initial import failure, verified all 99 packages compatible, then explicitly ran `uv run --no-sync bash scripts/run_tests.sh -j 2 tests/gateway/test_webhook_deliver_only.py -- -k real_swings_sender_contract -q -rs`: one passed. Real sender/isolated receiver/fake Discord proved known-failure retry, identical body and durable duplicate across receiver restart.
* Revisions: Initial Swings source `660412ca6910ccf4308559000a493d6036203647`; isolated Hermes `b485d08151086f97c48e3a7f398fdc7b1152099f`, both local. Running gateway with unrelated edits was untouched.

### Disabled private tier scaffolding and recovery gates

* Related task: `P06-T01`.
* Files: [.dependencies/homelab/hosts/nas/swings/](../../../.dependencies/homelab/hosts/nas/swings/), [.dependencies/homelab/hosts/nas/swings-staging/](../../../.dependencies/homelab/hosts/nas/swings-staging/), their private Traefik routes/generated inventory, [docs/OPERATIONS.md](../../../docs/OPERATIONS.md), [integrations/hermes/swings-receipts.patch](../../../integrations/hermes/swings-receipts.patch), [README.md](../../../README.md), state/CLI/restore case.
* Behavior: Isolated homelab base `94328e0ca7eed68988eaa728e69448a4206e1bbf`, branch `feat/swings-private-stacks`, scoped local commit `6a1da65752bd70f52e3fd422045f6d8d9caf2672`; exact generator dry-run/generation. Ports 8185/8186, separate uid-1000 mode-0700 data, protected env, read-only roots/tmpfs, private-only routes and both disabled markers; staging forced automatic pause. Monitoring exemptions preserved.
* Behavior: Corrected generated service documentation without altering generator/promotion semantics. Ordered source-main/merge, SOPS/bootstrap, rights/capability, gateway installation/rollback, synthetic acceptance and paired snapshot/recovery runbook. Explicit SQLite read-only online backup/new-path restore and protected quoted Argon2 output.
* Historical validation: Manifest generation and strict repo drill passed 15 checks, zero warnings/failures/skips; both placeholder Compose renders preserve literal hash. Five state tests/static checks and canonical receiver patch reverse check passed.
* Handoff: Branch `feat/swings-private-stacks` was pushed to the homelab origin on 2026-12-01; no PR, protected host change, scheduled backup enrollment or actual restore is claimed. Operator review and merge must precede actual source-main publication.

### Gated image packaging and historical offline evidence

* Related task: `P06-T02`, local/check-only portion.
* Files: [Dockerfile](../../../Dockerfile), [.dockerignore](../../../.dockerignore), [.forgejo/workflows/build-deploy.yml](../../../.forgejo/workflows/build-deploy.yml), [scripts/container-smoke.py](../../../scripts/container-smoke.py).
* Behavior: Pinned Python/uv multistage image, uid 1000, one server, actual `$PORT` health, no runtime uv/provider/sender. Frozen checks gate offline smoke before immutable push and exact-one staging pin; no production promotion.
* Historical image: Source `03bfc170a343a9151ff2ad41c8c84eadcd5c31dd`, image `swings:03bfc170`, ID `sha256:1f8a8d498b4b4499777f98fd7a5874ec9bc20aebac29d325b7971f601dc777e1`, 112,858,568 bytes, amd64. Prior packaging commit `ab389baae487a4e4fbfd3b52d6ed048746e2c921`; no image push.
* Historical validation: Actual offline HTTP/auth/CSRF/CRUD, not-configured, uid/read-only/no-network/port/process checks, restart and snapshot/restore passed. Portable `/proc` inspection replaced unsupported daemon process-table flags; Docker stderr retained.
* Historical context/layers: Initial actual scratch export caught unwanted inherited `__pycache__`; corrected directory child exclusions. Final 29 allowed files/277,318 bytes; all seven layers/12,785 entries inspected, app present and forbidden project artifacts/runtime uv/configured credentials absent.
* Historical CI-local checks: Parsed workflow/gates and ran actual pin subset on disposable copies; one pin succeeds, zero/two/missing fail, empty secrets fail preflight; smoke precedes push. Actual Forgejo publication remains Pending CI.
* Sizing: Real fake-HTTP integration emitted six captures/5,790 bytes (largest 4,441), two-tenor retained constituent record 1,848 bytes, SQLite 86,016 bytes. Six symbols/150 sessions project 1,663,200 selected-constituent bytes before overhead, explicitly not live full-chain capacity.

### Refreshed candidate validation and shared-filesystem incident

* Related scope: Current repairs and local/check-only `P06-T02`.
* Static checks: `uv run ruff check src tests scripts`, `uv run ruff format --check src tests scripts`, `uv run mypy src/swings` passed: 25 formatted files, 15 typed modules. `git diff --check` passed.
* Aggregate: Initial run reached 105 cases but exited nonzero when pytest cache write hit `ENOSPC`. `PYTHONDONTWRITEBYTECODE=1 uv run pytest -p no:cacheprovider` then passed **105 cases in 20.08 seconds**. Eight modules/36 definitions unchanged.
* Image: `docker build --quiet -t swings:rv-fixes-20261130 .` passed; identity/size are above. Default smoke stopped on startup while shared root had zero user-available blocks.
* Alternate smoke: Loaded unchanged `scripts/container-smoke.py` with `PYTHONDONTWRITEBYTECODE=1 uv run python`; adapted only Docker `volume create` to `--opt type=none --opt device=/tmp/<private temporary backing> --opt o=bind`. Every original assertion passed: uid1000/read-only/no-token/no-network, private real HTTP login/CSRF/CRUD, alternate port, one server, restart and SQLite snapshot/restore. This proves image behavior with temporary local storage, not NAS durability or a successful default-volume venue.
* Safety/cleanup: Removed only this project's disposable 43 MiB mypy cache; no global prune or unrelated cleanup. Both default/adapted smoke containers, labeled volumes and private backing were removed; label-filtered absence verified.
* Record recovery: `ENOSPC` also truncated this changes record during a status update. Recovered its condensed prior implementation/evidence from the captured session and reconciled current facts; plan was separately backed up intact. Recovery uses only these two exact task-owned tracking files, preserving uid/gid/mode. Application sources and the original Review are unchanged by recovery.
* Operational state limitation: A final session-SQL description update also failed with database/disk-full; task statuses were already twelve done/two blocked before it. This recovered canonical record is the current validation/continuation authority, not the older blocked-task description that still says validation was in progress.

## Implementation-Time Plan Updates

* **Initial standalone implementation:** User directly selected full-plan local execution, not deployment; no acknowledgment prompt needed.
* **Isolated Hermes runner:** `P05-T01` uses required hermetic wrapper with two bounded workers, same four modules. Initial missing pytest resolved only in isolated `.dependencies/hermes-agent/.venv` using frozen dev/messaging sync; baseline 83 passed. Preserved unrelated running-checkout changes in gateway configuration/Discord/MCP and backup.
* **Exact watchlist/cutoffs:** Restored requested `NVDA AMD CRWV SPY AAPL MSFT`; verified Cboe `C2026100602`/current FAQ regular-vs-expiry/early-close distinctions and bounded review window. No expanded trading session or guessed cutoff.
* **Concrete dependent pointers:** `Store.transaction`/capture/jobs/rule/outbox for `P02-T01`/`P04-T02`; independent dispatch and immutable event helpers for `P05-T02`; CLI acceptance and isolated receiver revision/patch for `P06`.
* **Original operator-bound closeout:** Recorded measured image/context/layers/retention and exact disabled stacks/ports; publication/activation never checked by inference.
* **Current Review finding resumption:** New standalone `/rpi-implement` after [.copilot-tracking/reviews/logs/2026-11-30/swings-review.md](../../reviews/logs/2026-11-30/swings-review.md) selects applicable findings against unchanged existing requirements. Earlier user-unavailable route deferral is historical, not a requirement for another approval prompt. Reopened/restored four tasks and affected phases in dependency order.
* **Shared expected-work pointer:** Added `Runtime.expected_jobs(now)` to `P04-T02` Guidance because readiness repair created the boundary needed by late-close repair.
* **Validation-venue clarification:** Shared-root `ENOSPC` required disabled pytest cache and temporary local bind backing for unchanged image assertions. Normal volume/workspace capacity recovery is operator work outside the app; added a follow-up, not a new phase/task or permission for unrelated deletion.
* **Reconciliation:** Same fourteen task IDs, dependencies, phase-map parts, requirements, architecture and safety gates. Original critique remains Complete/original Revise with nine resolved corrections; no second critique or Review.

## Business Alignment

* None required: no cited business-source requirement changed and no completed behavior diverges. Accepted ADR `0001`, decider `homelab operator`, C1-C5 remains respected locally: private routes plus login, protected secret references, outbound Hermes/Discord, no public ingress or metrics-scale stack. Actual `P06-T03` host evidence is unavailable, not inferred. No BRD/PRD cited; no `pending-decision` alignment.

## Validation Record

| Check | Scope | Status | Evidence or reason |
|---|---|---|---|
| Current Ruff/format/mypy and `git diff --check` | Repaired candidate | Passed | 25 formatting targets, 15 source modules |
| Current focused pre-fix regressions | Four RV findings | Failed as expected, then fixed | Populated edit, future scanner, removed scan readiness, late-close ETF each reproduced before its repair |
| Earlier aggregate `uv run pytest` | Earlier candidate | Unavailable | Cache write `ENOSPC` made exit nonzero, not counted as passed |
| `PYTHONDONTWRITEBYTECODE=1 uv run pytest -p no:cacheprovider` | Repaired candidate | Passed | 105 cases, eight modules/36 definitions |
| 2026-12-01 `uv run --no-sync pytest` | Final source/test candidate | Passed | 105 cases; Ruff, formatting, mypy and `git diff --check` also passed |
| Earlier `docker build` | Earlier repaired image | Passed | `ef0f8347...`, 112,859,320 bytes, amd64; before final scanner-error clarification |
| Default current image smoke | Ordinary local Docker volume | Unavailable/failed venue | Container stopped while shared filesystem had zero user-available blocks |
| Unchanged smoke assertions with private `/tmp` local bind backing | Local repaired image | Passed | Full HTTP/containment/process/restart/snapshot/restore assertions, no external calls |
| Prior app aggregate/static checks | Historical `03bfc170` | Passed | 95 cases before current parameter rows |
| Canonical Hermes four-module wrapper | Unchanged `P05` candidate | Passed previously; not rerun | 83-case baseline, 112 final regressions |
| Explicit `real_swings_sender_contract` via canonical wrapper | Unchanged sender/receiver contract | Passed previously; not rerun | One real sender/isolated receiver/fake Discord case; 99 compatible packages |
| Optional receiver integration in default selection | `P05` | Skipped by design | Separately selected case passed; no implicit sibling import |
| Homelab manifest/strict drill | Unchanged disabled definitions | Passed previously; not rerun | 15 checks, zero warnings/failures/skips |
| Two placeholder Compose renders / patch reverse check | Unchanged scaffold/receiver patch | Passed previously; not rerun | Literal hash and tested patch compatibility |
| Historical context/all image layers and workflow pin subset | Unchanged packaging policy | Passed previously; not rerun | 29 permitted files, seven layers; one staging pin required; smoke before push |
| Actual Forgejo check/build/push/pin | `P06-T02` | Unavailable | Scaffold merge and private source/registry/secrets bootstrap required |
| Live capability/visible Discord/private browser/keyboard/mobile | `P06-T03` | Unavailable | Operator rights/audience, provisioning and actual enablement |
| Receiver installation/host revisions/paired backup restore | `P06-T03` | Unavailable | Protected operator evidence required |
| Exact disposable-resource cleanup | Current smoke | Passed | No `swings.smoke` containers/volumes remain; temporary backing removed |

## Pre-Review Reconciliation

* Plan markers/task context: Twelve tasks and five phases checked again; only `P06`/`P06-T02`/`P06-T03` unchecked.
* Completed entries/validation: Four applicable findings repaired with pre-fix reproduction and 105 aggregate cases. The earlier image evidence predates the final scanner-error clarification.
* Blockers/remaining/follow-ups: Original publication/activation ownership is unchanged; the former workstation capacity incident is no longer observed.
* Business-source comparison: No changed cited requirement or divergent completed behavior; no pending alignment decision.
* Review readiness: Full-plan handoff still not ready without actual CI/operator acceptance. Existing Review remains a historical assessment; no mandatory repeat or automatically invoked Review.

## Blockers

* `P06-T02`, **homelab/source operator**: review the published `feat/swings-private-stacks` at `6a1da65752bd70f52e3fd422045f6d8d9caf2672`, open/merge the scoped PR, verify merge against fetched `origin/main`, bootstrap private source/registry and `REGISTRY_TOKEN`/`HOMELAB_TOKEN`, then record actual passing check/build/offline-smoke/immutable publication/exact-one staging pin. No PR exists.
* `P06-T03`, **homelab/gateway/data-use operator**, after publication: separate state/secrets/private routes, tested receiver installation, rights/audience, open-session capability, one visible synthetic acceptance, paired backup enrollment/restore, canonical staged/production enablement and private browser/actual host revisions. Exact sequence: [docs/OPERATIONS.md](../../../docs/OPERATIONS.md).

## Remaining Work

* `P06-T02`: Review/merge the published source and scaffold branches in the documented order, then obtain actual source CI publication/staging-pin evidence. Final source checks are complete; the image CI run remains pending.
* `P06-T03`: Operator capability/receiver/delivery/backup/staging/browser/promotion/host acceptance after publication.
* `P06`: Remains unchecked until both tasks meet requirements. A later invocation resumes gated remaining tasks rather than restarting completed work.

## Follow-Up Items

* Canonical list: [.copilot-tracking/plans/2026-11-30/swings-plan.md](../../plans/2026-11-30/swings-plan.md), `## Follow-Up Items`.
* Optional SMS/email, immediate compatible IV backfill, American-model engines, backtesting, broker/order sync, multi-user and scale remain separate requests.
* The earlier shared-workstation capacity incident was no longer observed on 2026-12-01.

## Return-to-Caller State

* Implementation execution: Eligible local repairs complete; full plan remains blocked on unchanged `P06` publication/activation gates.
* Completed: `RV-001`/`P01-T02`, `RV-002`/`P03-T03`, `RV-003`/`P04-T01`, `RV-004`/`P04-T02`; twelve total tasks checked. Application and scaffold work were pushed to feature branches rather than deploying from main.
* Validation: 105 app cases and Ruff/format/mypy passed on the final source/test candidate. Earlier image smoke used temporary local bind storage and predates the final scanner-error clarification. Unchanged Hermes/homelab checks retain their earlier passing evidence.
* Plan updates: Applicable tasks/phases reopened/restored; concrete shared-boundary guidance and storage follow-up; no requirement/dependency/map/architecture change.
* Business alignment: None required; no pending decision.
* Planning/critique: Ready; original nine corrections resolved; existing Review not rewritten/rerun.
* Review readiness: No full-plan handoff until actual CI and operator acceptance evidence exists.
* Continuation: Release operator clears the exact `P06-T02` prerequisites, then follows the `P06-T03` runbook.
