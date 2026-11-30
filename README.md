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
