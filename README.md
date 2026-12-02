# Swings

Private, read-only options research and position alerts. No brokerage accounts, order
placement, portfolio synchronization, or TradingAgents runtime dependency.

Python **3.12.13**, uv **0.11.2**. Install with `uv sync --frozen`.
Create a password hash with `uv run swings password --output password.env` (hidden
input, new mode-0600 file). Supply `SWINGS_PASSWORD_HASH` and a distinct random
`SWINGS_SESSION_SECRET` of at least 32 characters through protected runtime
configuration; never put passwords in arguments or commit these files.

Run `uv run swings serve`, with `SWINGS_DATA_DIR` pointing to writable local
storage. Default port: `8080`, overridable by `PORT`. `/healthz` is non-sensitive
process liveness, not market-data readiness. All ingress must remain private.

`TRADIER_API_KEY` is injected independently; no other application's environment or
holdings are read. Without it, provider state is **not configured**. Polling and
notifications default **off**, including staging. No silent provider substitution.

Checks: `uv run ruff check src tests`, `uv run ruff format --check src tests`,
`uv run mypy src/swings`, `uv run pytest`. Default tests use synthetic inputs,
fake HTTP boundaries and temporary local SQLite, never live credentials.

## Research behavior

The authenticated UI manages these, all manual:

* standard long options, bull call debit spreads, bull put credit spreads and
  covered calls;
* rules, the watchlist and dated earnings/assumptions;
* scenario calculators and explained partial scans.

Scans add the following signals:

* a volatility-scaled washout;
* the 20-day SMA z-score;
* the Ornstein–Uhlenbeck half-life;
* a volume-profile POC and an overhead HVN target;
* a flush-low technical stop;
* IV30 − RV20 and IV term structure.

A scan that passes every filter creates a deduplicated `ENTRY_READY` ticket. The
ticket shows guided Fidelity Trader+ fields and an atomic fill logger, and its
alert links back to it. Closed trades feed a realized P/L journal.
Saved premium targets/stops use entered per-share cost; candidates use midpoint.
IV/Greeks use dividend-aware European BSM, explicitly an approximation for American
options. Theta is per calendar day; vega is per volatility point. Forward scenarios
default to five calendar days, with a separate five-trading-session alternative.
The four-point IV drop never raises the original IV through its floor.

Comparable daily 30-day ATM call IV is collected going forward. Six-month rank/
percentile stay unavailable while coverage warms. Earnings knowledge is dated;
unknown metadata, stale prices and unsupported trading rules fail closed.
Alerts use verified fresh executable quotes, not model/midpoint substitutes, and
never place orders:

* bids for long options;
* bid − ask across the legs for debit spreads;
* the ask-side debit to close for credit spreads and covered calls.

## Delivery and operations

Immutable events survive restart. Only matching durable Hermes delivered receipts
clear them; pending/failed/expired/dead-letter/uncertain states remain visible.
Crash after external acceptance can duplicate on retry; this is not exactly-once.
Automatic sending additionally requires a deliberate synthetic receipt and a separate
operator confirmation of its visible message, private audience and applicable rights.

See [Operations](docs/OPERATIONS.md) for private deployment gates, protected secrets,
receiver patch/rollback, model limits, diagnostics and consistent backup/restore.
See [Mathematics](docs/MATH.md) for derivations of the pricing model, Greeks,
implied volatility, scanner filters and alert hysteresis.
[`compose.yaml`](compose.yaml) runs a single hardened container on `platform-net`
with `/srv/swings/data` as `/data`; `deploy/` holds the env template, daily
backup systemd units and a Caddy + Authentik example.
The application is implemented locally; repository/registry bootstrap and actual
homelab activation remain operator-controlled.
