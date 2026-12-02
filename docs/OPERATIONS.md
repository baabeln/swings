# Swings operations

This guide is for the private homelab operator. Local source, disabled stacks and
passing checks are not proof of installation, data rights, delivery or deployment.
No brokerage account, order, TradingAgents holdings or Discord bot credential is
needed by Swings. Do not copy production data into staging.

## Status and boundaries

The local application and isolated Hermes patch are implemented. The homelab
scaffold allocates production `8185:8080` and staging `8186:8080`; both are disabled
and both attach `private-only`, with application login retained.
The initial image pins are generator placeholders, not published images.

The operator owns Forgejo repository/registry bootstrap and PR merges, NAS
directories/secrets, gateway installation, private HTTPS, data-use/audience
confirmation, visible synthetic delivery and enabled-host acceptance.
An agent must not SSH to `.50`/`.69`, decrypt secrets, restart protected services,
open/merge Forgejo PRs, or infer permission to send a real message.

## Runtime configuration

Use Python `3.12.13` and uv `0.11.2`; restore with `uv sync --frozen`.
The container uses one uid-1000 process, read-only root and only `/data` and `/tmp`
as writable locations. `PORT` defaults to `8080`. State schema is currently `1`.

| Variable | Contract |
|---|---|
| `SWINGS_ENV` | `production`, `staging`, or local `development` |
| `SWINGS_PASSWORD_HASH` | Argon2; hidden-input helper below |
| `SWINGS_SESSION_SECRET` | Independent random value, at least 32 characters per tier |
| `SWINGS_DATA_DIR` | Writable local SQLite directory; `/data` in the container |
| `SWINGS_POLLING_ENABLED` | `false` initially; staging Compose forces `false` |
| `SWINGS_NOTIFICATIONS_ENABLED` | `false` until acceptance; staging forces `false` |
| `SWINGS_POLLING_MINUTES` | `10` default, allowed `5`–`15` |
| `SWINGS_REQUESTS_PER_MINUTE` | Conservative shared-token budget, `20` maximum |
| `TRADIER_API_KEY` | Independently injected reuse of the approved market-data token |
| `TRADIER_API_BASE_URL` | `https://api.tradier.com/v1` or `https://sandbox.tradier.com/v1` |
| `SWINGS_HERMES_URL` | Private HTTPS, exact tier route below; no query/userinfo/redirects |
| `SWINGS_HERMES_HMAC_SECRET` | Independent random HMAC, at least 32 characters per tier |
| `SWINGS_HERMES_CA_FILE` | Optional operator-managed PEM CA file; verification is never disabled |

No token means **provider not configured**, not a substitute feed. Staging uses
synthetic state, no automatic market polling and only deliberate isolated message
tests. Production token/origin changes invalidate the capability receipt.
Receiver URL/HMAC, session-secret or CA-content changes invalidate notification
acceptance. Restart after configuration/CA changes.

### Protected bootstrap and rotation

On a trusted workstation with `umask 077`, create separate protected working
material for each tier. Never put passwords/tokens in command arguments or CI
dispatch inputs. Generate a password file using:

```sh
uv run swings password --output /protected/swings-password.env
```

The helper prompts invisibly twice and refuses to overwrite a file. Its hash is
single-quoted so `$argon2id$...` remains literal in shell/Docker Compose dotenv.
Preserve those single quotes when inserting it into a SOPS dotenv document.
Generate session/HMAC values directly into protected files using a local secret
manager or `secrets.token_urlsafe(48)`; do not print them into session output.
Only the operator reads the approved Tradier token and injects it independently.

In the reviewed homelab branch, edit `secrets/nas/swings.env.sops` and
`secrets/nas/swings-staging.env.sops` with SOPS at a workstation holding the age key.
Start both booleans `false`; use distinct password/session/HMAC values.
The deployment script writes root-only mode-0600 `.env` files. CI holds no age key.
Never mount another application's env, Hermes home or Discord bot credentials.

Rotate passwords by generating a new protected hash and replacing the tier's
encrypted value; password/session-secret changes revoke existing signed sessions.
Rotate a HMAC on both matching tier endpoints with sending paused, then repeat
the explicit synthetic/visible acceptance. A session-secret change also requires
new capability/notification acceptance. Preserve prior configuration through the
protected recovery process, not a plaintext Git backup.

## Monitoring, models and diagnostics

`/healthz` is non-sensitive process liveness and the Docker/promotion/Gatus contract.
`/readyz` separately reports the owned loop/database and expected-job state.
Closed markets, deliberate pause, empty positions and unavailable provider data
are not reasons to fail liveness. Private diagnostics show last usable observations,
job state, sender suspension, event attempts/expiry and backlog age, not event bodies.

Market refresh is explicit and debounced. Monitoring evaluates only current ticks,
skips missed ticks, uses verified fresh bid-side executable evidence and never
substitutes midpoint/model values for a price crossing.
BSM is a dividend-aware European approximation for American options, not an
exercise/assignment model. IV inversion can be unavailable. Theta is per calendar
day; vega is per volatility point. Defaults are five calendar days and four
volatility points down, with a displayed positive floor that never raises IV.
Saved targets/stops use entered per-share cost; candidates use proposed midpoint.
Provider Greeks remain an independent comparison.

Scanner history is comparable 30-calendar-day ATM call IV, not a full Tradier
historical-IV backfill. Six-month coverage/rank can remain warming after activation.
Manual earnings knowledge expires within seven days; unknown earnings/history,
unsupported sessions/expiries and unverified increments fail closed.
Trading hours include dated reviewed symbol-specific rules; expired review windows
or exchange-calendar horizons require an explicit source-backed refresh.

### Scans, entry tickets and structures

When polling is enabled and the exchange session is supported, the runtime runs:

* **Open scan** (09:45 ET, after the open plus 15 minutes): one `open-scan:SYMBOL`
  job per watchlist symbol until the pre-close scan. Open scans run only while
  production-data capability is verified, so an unverified deployment makes no
  extra provider calls.
* **Pre-close scan** (15:45 ET, `Session.scan_at`): one `scan:SYMBOL` job per
  watchlist or held symbol, as before.
* **Position poll**: one batched quote request per `SWINGS_POLLING_MINUTES` tick for
  every held underlying and option leg, including both spread legs and covered
  calls.

Jobs run one at a time inside the single process, and the Tradier client's
per-minute budget throttles them. A failed scan marks its symbol and job failed;
it does not invent a result.

A scan that passes every filter with a candidate writes one `ENTRY_READY` ticket
and one outbox alert, in a single transaction. The alert links only to
`<application origin>/tickets/<uuid>`; sanitization removes every other link.

* A symbol that is held, or already has an open ticket, gets no new ticket.
* Tickets expire at that day's option close.
* An expired, dismissed or filled ticket's unsent alert is cancelled before
  delivery.
* Swings never places an order. `/tickets/<id>` shows Fidelity Trader+ fields to
  enter manually.

Logging the actual fill creates the monitored position atomically. A repeated or
late fill is rejected.

* **Structures:** `/structures/new` records bull call debit spreads, bull put
  credit spreads and covered calls.
* **Exits:** `/positions/<id>` shows the exit plan and records the actual exit
  into `/journal`.
* **Earnings:** `/earnings` shows `VALID`, `EXPIRING SOON` (under 48 hours) or
  `STALE` for each watchlist and held symbol. Its one-step form stamps dated
  knowledge, valid for seven days, with a source. The dashboard banners
  non-valid symbols. Earnings are never fetched automatically.

`swings scan [--symbol SPY ...]` runs one explicit operator scan using the same
filters, tickets and outbox. Because the database lease allows one active
instance, run it only while the server is stopped, for example on a restored copy
or during staging acceptance.

### Retention and capacity

Raw response captures are retained for seven days; selected daily IV constituents
are retained for at least seven calendar months. This is not a full-chain archive.
The synthetic market-to-archive integration fixture measured six responses totaling
5,790 bytes (largest 4,441), with a 1,848-byte two-tenor daily constituent record.
At that fixture size, six symbols over 150 sessions require 1,663,200 bytes
(1.59 MiB) for constituent JSON alone. The fixture database was 86,016 bytes.

These are reproducible fixture measurements, not live-chain capacity forecasts.
Actual full-chain responses can be up to 2 MiB each. Budget raw captures, SQLite
indexes/metadata and protected snapshots separately, and measure actual usage
before enabling sustained collection. SQLite reuses freed pages; retention cleanup
does not necessarily shrink the database file. Monitor both free space and backup
growth rather than treating seven-day deletion as a disk quota.

### Bounded capability acceptance

Only after operator data-rights confirmation, during a supported open session,
run the bounded, market-only diagnostic with the web process stopped:

```sh
uv run swings capability --confirm-rights --symbol SPY
```

Use the same protected environment/database as that tier. This reads only a bounded
quote/expiration/chain sample, never account/profile/order endpoints. It saves a
sanitized configuration-bound capability receipt, not a credential. Do not claim
fresh production access based only on after-hours results or old observations.

## Hermes receiver install and rollback

The distributable patch is `integrations/hermes/swings-receipts.patch`, produced
from canonical Hermes source, not a copied Swings handler. Tested base:
`d8cad49f1c84c67bb0b153db101e33b79a6bab62`; patched source:
`b485d08151086f97c48e3a7f398fdc7b1152099f`.
The running checkout had unrelated edits; do not overwrite or reset it.

The operator first records the running revision/configuration, resolves any
overlapping changes, makes a private receipt/configuration snapshot and tests an
isolated worktree/environment. Apply only after `git apply --check` passes against
the reviewed base; otherwise reconcile, do not force:

```sh
git apply --check /path/to/swings/integrations/hermes/swings-receipts.patch
git apply /path/to/swings/integrations/hermes/swings-receipts.patch
uv sync --frozen --extra dev --extra messaging
uv run --no-sync bash scripts/run_tests.sh -j 2 \
  tests/gateway/test_webhook_deliver_only.py \
  tests/gateway/test_webhook_signature_rate_limit.py \
  tests/gateway/test_webhook_adapter.py tests/gateway/test_webhook_dynamic_routes.py
```

Install the reviewed source through the existing gateway operator procedure,
recording previous/new revisions and the actual service interpreter. A patch file
or test result is not proof the running process imported it.

Add static route entries under the existing webhook platform routes, using protected
configuration for the real HMAC and numeric channel/thread IDs. The production
shape below is illustrative; do not copy placeholder values into a running route:

```yaml
swings-alerts:
  durable_receipts: true
  environment: production
  secret: <independent-protected-HMAC-at-least-32-characters>
  deliver_only: true
  deliver: discord
  deliver_extra:
    chat_id: "<operator-confirmed-private-channel-ID>"
  prompt: "{text}"
```

Staging uses `swings-alerts-staging`, `environment: staging`, a distinct secret and
isolated fixed target. Both require genuine hex HMAC-SHA256 in
`X-Webhook-Signature`, stable `X-Request-ID` and exact immutable JSON. Never use
`INSECURE_NO_AUTH`, skills, payload templates in destinations, an agent route or
the separate deployment-event hook. Configure private verified HTTPS to the gateway.
No new public listener or monitoring stack is introduced by this work.

After operator restart, verify gateway `/health`, the running revision, receipt
write permissions and generic-route unauthenticated rejection without invoking
an agent or sending messages. Receipts reside at profile-aware
`HERMES_HOME/webhook_receipts.db`, mode `0600`, and are retained at least seven days.

Only a matching version-one `200 status=delivered` persisted receipt counts as
delivery; a durable duplicate also says `delivered` with `duplicate=true`.
`202 pending` is not delivery. A known target failure is `502 retryable_failure`;
same-ID/different-body is `409`. Timeout/crash after Discord acceptance is
**uncertain** and can cause a duplicate on retry. This is not exactly-once delivery.

Rollback first pauses Swings sending. The operator restores the previous gateway
revision/configuration with the incompatible Swings route disabled, preserving
receipt/outbox state for reconciliation. Verify gateway health and existing generic
route auth rejection. Do not re-enable sending until the durable contract passes again.

## One deliberate synthetic acceptance

Before any real send, confirm the applicable Tradier personal-display/derived-
notification rights and the exact private destination audience. A working API key
or channel permission does not establish redistribution rights.

The web process must be stopped while CLI administration owns its database.
After the immutable tier image is pinned and appdata/secrets are provisioned,
the operator can use its Compose service environment even before enabling the
web stack. A one-off `compose run` does not publish the service's ports:

```sh
sudo sh -c 'cd /volume1/homelab/hosts/nas/swings && docker compose stop swings'
sudo sh -c 'cd /volume1/homelab/hosts/nas/swings && docker compose run --rm --no-deps swings notification-test --confirm-rights --confirm-private-audience'
```

Keep notifications off. This sends only synthetic text and reports an event ID and
status. Confirm that one message is visible in the intended private Discord audience,
then substitute that non-secret event ID in:

```sh
sudo sh -c 'cd /volume1/homelab/hosts/nas/swings && docker compose run --rm --no-deps swings notification-accept --event-id production:EVENT-UUID --confirm-visible --confirm-rights --confirm-private-audience'
```

For staging substitute directory/service `swings-staging` and its `staging:` ID.
If a probe fails, investigate first; an intentional retry must use
`notification-test --event-id SAME-ID` with both confirmation flags. It retains
the original bytes and honors retry time/expiry. Do not create repeated real
messages to prove failures/replay; those cases belong to isolated fake-target tests.

Only after all acceptance gates may the operator set production's protected
`SWINGS_NOTIFICATIONS_ENABLED=true` and converge/restart that tier. Automatic
sending otherwise remains gated even if this variable was set prematurely.
Polling is a separate explicit opt-in. Staging Compose never enables automatic work.

Retries run independently of market polling, idle at most five seconds, with
two-second exponential backoff/jitter capped at five minutes, at most eight
attempts, and longer server guidance respected even if it expires the event.
Authentication/configuration/contract failures suspend visibly; fixing them
requires current synthetic acceptance. Expired, cancelled and terminal events
cannot be silently revived by a UI action or another transport.
An in-flight external send cannot be recalled by closing a position.

## Consistent backup, restore and upgrade

The operator must record the **actual scheduled job, protected destination, last
successful snapshot and restore evidence** before production enable. A volume
label is not backup proof. Current homelab NAS database inventory does not include
Swings. Enroll the job/destination explicitly; if a snapshotted producer changes,
run its `stage6-nas`/`stage6-openclaw` installer and positively compare installed
source, as homelab instructions require. Do not infer this from repository CI.

`swings backup` uses SQLite's read-only backup API while the web writer runs,
including committed WAL data, and verifies integrity. It refuses overwrites.
Pre-create a mode-0700 snapshot directory writable by uid `1000`.

```sh
docker exec swings swings backup --database /data/swings.db \
  --output /data/snapshots/UNIQUE-UTC-swings.db
```

Also snapshot `HERMES_HOME/webhook_receipts.db` consistently on the gateway host;
the same trusted helper can snapshot any existing SQLite file, or use Python
`sqlite3.Connection.backup` in that host's isolated tool environment. Protect route
configuration and secrets through the existing recovery process, never plaintext Git.
Do not copy a live SQLite directory as the database-consistency mechanism.

For restore, stop the tier, retain the original appdata, and restore into a **new**
isolated path; neither the helper nor the operator should overwrite a running DB:

```sh
uv run swings restore --snapshot /protected/snapshots/UTC-swings.db \
  --output /new-isolated-data/swings.db
```

Verify integrity, positions/rule versions, immutable bodies/attempts, dated evidence
and compatible schema while sending/polling remain off. Rotate the session secret
before recovery enable, then repeat capability/notification acceptance. Reconcile
Swings outbox and Hermes receipts as a pair; never turn an unknown send into a
delivered assertion. Old events expire rather than replaying market history.
Test a new app image against a copy first. A schema newer than the running code
fails closed; downgrade requires the compatible pre-upgrade snapshot and image.
Opening a schema-1 database with this release writes an automatic pre-upgrade
snapshot next to it (`swings.v1-<UTC>.db`). Then it adds the `tickets` and
`trades` tables and links outbox entries to tickets. To roll back, stop the tier
and restore that snapshot with `swings restore` into a new path. Then run the
previous image against the restored path.

### Single-host Compose (`compose.yaml`)

For a host that builds from this checkout, `compose.yaml` runs one read-only,
capability-free container as uid 1000. It mounts `/srv/swings/data` (NVMe) as
`/data`, where the SQLite database runs in WAL mode. It joins the external
`platform-net` network and only exposes 8080 there, never on the host. The
CI-pinned NAS deployment in the homelab repository stays authoritative for
production tiers; this file does not replace its promotion flow.

```sh
sudo install -d -o 1000 -g 1000 -m 0700 /srv/swings/data /srv/swings/data/snapshots
sudo install -m 0600 deploy/swings.env.example /srv/swings/swings.env  # then edit
docker network create platform-net   # once, if the proxy has not created it
docker compose up -d --build
```

`SWINGS_DATA_PATH` and `SWINGS_ENV_FILE` override the host paths. The
container keeps one uvicorn worker, so the monitor and scanner loops share the
single SQLite writer.

`deploy/systemd/swings-backup.{service,timer}` take a daily consistent snapshot
at 06:30 UTC into `/srv/swings/data/snapshots/swings-YYYY-MM-DD.db` and copy it to
`/srv/backups`:

```sh
sudo cp deploy/systemd/swings-backup.* /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now swings-backup.timer
```

The helper refuses overwrites, so each dated output must be new, and a second
same-day run fails visibly. Still prove a restore from `/srv/backups` before
production enable.

`deploy/Caddyfile.example` routes `swings.abelnhome.com` to `swings:8080` on
`platform-net` behind Authentik forward auth. Private HTTPS and SSO stay in front
of the application login as defense in depth. They do not replace it, and
`/healthz` bypasses SSO so the health checker can reach it.

## Ordered rollout and host proof

1. Operator reviews/merges the disabled homelab scaffold. On the workstation,
   `git fetch origin main` and
   `git merge-base --is-ancestor SCAFFOLD-COMMIT origin/main` prove it landed.
   Review changed paths for unrelated changes before each merge.
2. Bootstrap the private source repository/registry, protected CI secrets and
   runner; only then push source `main` for its check/build/pin pipeline.
   Confirm the immutable tag exists and exactly one existing staging pin changed.
3. Operator creates independent appdata on NAS:

   ```sh
   sudo install -d -o 1000 -g 1000 -m 0700 /volume1/docker/appdata/swings
   sudo install -d -o 1000 -g 1000 -m 0700 /volume1/docker/appdata/swings-staging
   ```

4. Create encrypted tier secrets and prove backup/restore ownership. In the
   homelab checkout, operator runs
   `sh scripts/enable-stack.sh swings --tier staging --dry-run`, then canonical
   `enable-stack.yml` with `app=swings,tier=staging` (or the same script with
   `--push` under the established operator process). Never bypass gates.
5. After actual private HTTPS responds, verify anonymous data protection, login/
   logout, keyboard/narrow viewport, CRUD, model units/times, fresh/stale/closed/
   unknown states, restart/restore and backlog. Use synthetic positions only.
6. Install/verify the private durable receiver and confirm rights/audience. Staging
   acceptance does not attest production credentials or its destination.
7. Operator runs `sh scripts/promote-app.sh swings --dry-run`, then deliberately
   promotes the accepted image while production stays disabled. With that immutable
   production pin, run its one-off capability diagnostic during an open session and
   its separate visible synthetic acceptance. Record versions/times/results, not
   holdings/messages. Then use canonical production enable, without `--skip-health`
   or `--skip-registry`. The enable commit replaces the pending Gatus exemption with
   the real `/healthz` probe. Do not manually delete markers.
8. Confirm both hosts' actual revisions and private liveness before scheduled work.
   NAS and platform changes are path-filtered; source/docs-only changes do not
   prove either host converged. These are operator-only commands:

   ```sh
   # Platform .50:
   cd /opt/homelab && sudo git pull --ff-only && sudo git --no-pager log --oneline -1
   # NAS .69 (the operator cannot traverse the clone without sudo):
   sudo sh -c 'cd /volume1/homelab && git pull --ff-only && git --no-pager log --oneline -1'
   ```

Record private `/healthz` responses, running immutable image, expected hostname/
route, appdata ownership, installed gateway revision and positive backup proof.
Revert an enable commit to restore monitoring/exemption consistency; revert the
promotion commit for the previous immutable image. Do not declare deployment
complete while any of these operator checks is missing.
