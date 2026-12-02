"""Short transactional local SQLite operations and a single-instance file lease."""

import fcntl
import json
import os
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import IO

from dateutil.relativedelta import relativedelta

from swings.models import AnyPosition, parse_position

SCHEMA = (
    """CREATE TABLE positions (
        id TEXT PRIMARY KEY, body TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
        closed INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL)""",
    """CREATE TABLE documents (
        kind TEXT NOT NULL, key TEXT NOT NULL, body TEXT NOT NULL,
        PRIMARY KEY(kind,key))""",
    """CREATE TABLE captures (
        id INTEGER PRIMARY KEY, received_at TEXT NOT NULL, endpoint TEXT NOT NULL,
        body BLOB NOT NULL, rejection TEXT)""",
    """CREATE TABLE iv_observations (
        symbol TEXT NOT NULL, method TEXT NOT NULL, session TEXT NOT NULL,
        observed_at TEXT NOT NULL, iv REAL NOT NULL CHECK(iv>0),
        constituents TEXT NOT NULL, PRIMARY KEY(symbol,method,session))""",
    """CREATE TABLE jobs (
        job TEXT NOT NULL, session TEXT NOT NULL, status TEXT NOT NULL,
        updated_at TEXT NOT NULL, reason TEXT, PRIMARY KEY(job,session))""",
    """CREATE TABLE rule_state (
        position_id TEXT NOT NULL REFERENCES positions(id), version INTEGER NOT NULL,
        rule TEXT NOT NULL, episode INTEGER NOT NULL, armed INTEGER NOT NULL,
        last_observed TEXT NOT NULL, PRIMARY KEY(position_id,version,rule))""",
    """CREATE TABLE outbox (
        event_id TEXT PRIMARY KEY, position_id TEXT REFERENCES positions(id),
        version INTEGER, rule TEXT, episode INTEGER, body BLOB NOT NULL,
        created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0,
        next_attempt TEXT NOT NULL, reason TEXT,
        UNIQUE(position_id,version,rule,episode))""",
    """CREATE TABLE sessions (
        id TEXT PRIMARY KEY, csrf TEXT NOT NULL, expires_at TEXT NOT NULL)""",
    """CREATE TABLE login_attempts (
        client TEXT PRIMARY KEY, failures INTEGER NOT NULL, retry_at TEXT NOT NULL)""",
    "CREATE INDEX outbox_due ON outbox(status,next_attempt)",
)
MIGRATION_2 = (
    """CREATE TABLE tickets (
        id TEXT PRIMARY KEY, symbol TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('ENTRY_READY','FILLED','EXPIRED','DISMISSED')),
        body TEXT NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
        updated_at TEXT NOT NULL, position_id TEXT REFERENCES positions(id))""",
    "CREATE INDEX tickets_open ON tickets(symbol,status,expires_at)",
    """CREATE TABLE trades (
        position_id TEXT PRIMARY KEY REFERENCES positions(id), body TEXT NOT NULL,
        closed_at TEXT NOT NULL)""",
    "ALTER TABLE outbox ADD COLUMN ticket_id TEXT REFERENCES tickets(id)",
    "CREATE UNIQUE INDEX outbox_ticket ON outbox(ticket_id) WHERE ticket_id IS NOT NULL",
)
SCHEMA_VERSION = 2
TICKET_STATUSES = ("ENTRY_READY", "FILLED", "EXPIRED", "DISMISSED")


def encode(value: object) -> bytes:
    """Serialize immutable wire/storage JSON deterministically, rejecting NaN."""
    return json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False).encode()


def write_position(
    connection: sqlite3.Connection,
    position: AnyPosition,
    now: datetime,
    *,
    position_id: str | None = None,
) -> str:
    """Insert or edit a position inside the caller's transaction."""
    key = position_id or str(uuid.uuid4())
    old = connection.execute("SELECT * FROM positions WHERE id=?", (key,)).fetchone()
    if position_id and (old is None or old["closed"]):
        raise ValueError("Position is missing or closed; refresh the page")
    version = 1
    if old:
        prior = parse_position(old["body"])
        if prior.structure != position.structure:
            raise ValueError("A position's structure cannot change; close it and add another")
        if prior.analysis_identity != position.analysis_identity:
            connection.execute("DELETE FROM documents WHERE kind='analysis' AND key=?", (key,))
        changed = (
            prior.basis != position.basis
            or prior.rules != position.rules
            or prior.legs != position.legs
        )
        version = old["version"] + int(changed)
        if changed:
            connection.execute(
                "UPDATE outbox SET status='cancelled',reason='position edited' "
                "WHERE position_id=? AND status NOT IN ('delivered','expired','cancelled')",
                (key,),
            )
    connection.execute(
        "INSERT INTO positions(id,body,version,updated_at) VALUES(?,?,?,?) "
        "ON CONFLICT(id) DO UPDATE SET body=excluded.body,version=excluded.version,"
        "updated_at=excluded.updated_at",
        (key, position.model_dump_json(), version, now.isoformat()),
    )
    return key


def insert_ticket(
    connection: sqlite3.Connection,
    symbol: str,
    body: dict[str, object],
    now: datetime,
    expires_at: datetime,
) -> str | None:
    """Create one ENTRY_READY ticket unless the symbol is held or already has one open."""
    held = connection.execute(
        "SELECT 1 FROM positions WHERE closed=0 AND json_extract(body,'$.symbol')=?", (symbol,)
    ).fetchone()
    pending = connection.execute(
        "SELECT 1 FROM tickets WHERE symbol=? AND status='ENTRY_READY' AND expires_at>?",
        (symbol, now.isoformat()),
    ).fetchone()
    if held or pending or expires_at <= now:
        return None
    key = str(uuid.uuid4())
    connection.execute(
        "INSERT INTO tickets(id,symbol,status,body,created_at,expires_at,updated_at) "
        "VALUES(?,?,'ENTRY_READY',?,?,?,?)",
        (
            key,
            symbol,
            encode(body).decode(),
            now.isoformat(),
            expires_at.isoformat(),
            now.isoformat(),
        ),
    )
    return key


class Store:
    """Own a NAS-local database; callers must close to release the instance guard."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = path
        self._guard: IO[str] | None = None
        descriptor = os.open(path.with_suffix(".lock"), os.O_RDWR | os.O_CREAT, 0o600)
        guard = os.fdopen(descriptor, "w")
        try:
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            guard.close()
            raise RuntimeError("Swings already has an active instance for this database") from None
        self._guard = guard
        try:
            with self.connection() as connection:
                connection.execute("PRAGMA journal_mode=WAL")
                version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version > SCHEMA_VERSION:
                raise RuntimeError("Database schema is newer; restore a compatible backup")
            if 0 < version < SCHEMA_VERSION:
                stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
                self.snapshot(path, path.with_name(f"{path.stem}.v{version}-{stamp}.db"))
            with self.transaction() as connection:
                version = connection.execute("PRAGMA user_version").fetchone()[0]
                if version == 0:
                    for statement in SCHEMA:
                        connection.execute(statement)
                    version = 1
                if version == 1:
                    for statement in MIGRATION_2:
                        connection.execute(statement)
                connection.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            path.chmod(0o600)
        except BaseException:
            self.close()
            raise

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        """Open a bounded local connection with explicit lifetime."""
        connection = sqlite3.connect(self.path, timeout=3, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        try:
            yield connection
        finally:
            connection.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Commit a complete logical transition or roll it back."""
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                yield connection
                connection.commit()
            except BaseException:
                connection.rollback()
                raise

    def close(self) -> None:
        """Release this process's guard without deleting persistent state."""
        if self._guard is not None:
            self._guard.close()
            self._guard = None

    def rows(self, query: str, parameters: tuple[object, ...] = ()) -> list[sqlite3.Row]:
        """Read a small bounded app-owned query."""
        with self.connection() as connection:
            return list(connection.execute(query, parameters).fetchall())

    def save_position(
        self, position: AnyPosition, now: datetime, *, position_id: str | None = None
    ) -> str:
        """Persist a manual edit; intentional cost/rule/identity edits version the rules."""
        with self.transaction() as connection:
            return write_position(connection, position, now, position_id=position_id)

    def close_position(
        self, position_id: str, now: datetime, *, trade: dict[str, object] | None = None
    ) -> None:
        """Close a position, journal an optional realized exit, and invalidate unsent events."""
        with self.transaction() as connection:
            result = connection.execute(
                "UPDATE positions SET closed=1,updated_at=? WHERE id=? AND closed=0",
                (now.isoformat(), position_id),
            )
            if result.rowcount != 1:
                raise ValueError("Position is missing or already closed")
            connection.execute(
                "UPDATE outbox SET status='cancelled',reason='position closed' "
                "WHERE position_id=? AND status!='delivered'",
                (position_id,),
            )
            if trade is not None:
                connection.execute(
                    "INSERT INTO trades VALUES(?,?,?)",
                    (position_id, encode(trade).decode(), now.isoformat()),
                )

    def ticket(self, ticket_id: str) -> sqlite3.Row | None:
        """Return one stored ticket row."""
        rows = self.rows("SELECT * FROM tickets WHERE id=?", (ticket_id,))
        return rows[0] if rows else None

    def tickets(self, limit: int = 100) -> list[sqlite3.Row]:
        """Newest tickets first, bounded."""
        return self.rows("SELECT * FROM tickets ORDER BY created_at DESC LIMIT ?", (limit,))

    def fill_ticket(
        self,
        ticket_id: str,
        position: AnyPosition,
        now: datetime,
        *,
        filled_at: datetime | None = None,
    ) -> str:
        """Atomically mark an actionable ticket FILLED and create its monitored position."""
        with self.transaction() as connection:
            row = connection.execute(
                "SELECT symbol FROM tickets WHERE id=? AND status='ENTRY_READY' AND expires_at>?",
                (ticket_id, now.isoformat()),
            ).fetchone()
            if row is None:
                raise ValueError("Ticket is not actionable: already filled, dismissed or expired")
            if row["symbol"] != position.symbol:
                raise ValueError("Filled position symbol must match the ticket")
            key = write_position(connection, position, now)
            connection.execute(
                "UPDATE tickets SET status='FILLED',position_id=?,updated_at=?,"
                "body=json_set(body,'$.filled_at',?) WHERE id=? AND status='ENTRY_READY'",
                (key, now.isoformat(), (filled_at or now).isoformat(), ticket_id),
            )
            return key

    def dismiss_ticket(self, ticket_id: str, now: datetime) -> None:
        """Retire an actionable ticket without a position."""
        with self.transaction() as connection:
            result = connection.execute(
                "UPDATE tickets SET status='DISMISSED',updated_at=? "
                "WHERE id=? AND status='ENTRY_READY'",
                (now.isoformat(), ticket_id),
            )
            if result.rowcount != 1:
                raise ValueError("Ticket is not actionable")

    def expire_tickets(self, now: datetime) -> int:
        """Retire entry tickets whose quote-session window has passed."""
        with self.transaction() as connection:
            return connection.execute(
                "UPDATE tickets SET status='EXPIRED',updated_at=? "
                "WHERE status='ENTRY_READY' AND expires_at<=?",
                (now.isoformat(), now.isoformat()),
            ).rowcount

    def trades(self) -> list[sqlite3.Row]:
        """Realized-exit journal, oldest first."""
        return self.rows("SELECT * FROM trades ORDER BY closed_at")

    def put_document(self, kind: str, key: str, value: object) -> None:
        """Persist small validated settings, metadata or sanitized diagnostic records."""
        with self.transaction() as connection:
            connection.execute(
                "INSERT INTO documents VALUES(?,?,?) ON CONFLICT(kind,key) "
                "DO UPDATE SET body=excluded.body",
                (kind, key, encode(value).decode()),
            )

    def document(self, kind: str, key: str) -> str | None:
        """Return serialized metadata for validation by its owning boundary."""
        result = self.rows("SELECT body FROM documents WHERE kind=? AND key=?", (kind, key))
        return str(result[0]["body"]) if result else None

    def capture(self, endpoint: str, body: bytes, now: datetime, rejection: str | None) -> None:
        """Keep bounded faithful responses separate from validated analytic records."""
        if len(body) > 2 * 1024 * 1024:
            raise ValueError("Source response exceeds the 2 MiB archive limit")
        with self.transaction() as connection:
            connection.execute(
                "INSERT INTO captures(received_at,endpoint,body,rejection) VALUES(?,?,?,?)",
                (now.isoformat(), endpoint, body, rejection),
            )

    def retain(self, now: datetime) -> None:
        """Expire full batches at seven days, daily constituents at seven calendar months."""
        with self.transaction() as connection:
            connection.execute(
                "DELETE FROM captures WHERE received_at<?", ((now - timedelta(days=7)).isoformat(),)
            )
            connection.execute(
                "DELETE FROM iv_observations WHERE session<?",
                ((now - relativedelta(months=7)).date().isoformat(),),
            )
            connection.execute("DELETE FROM sessions WHERE expires_at<=?", (now.isoformat(),))

    def backup(self, destination: Path) -> None:
        """Create a consistent SQLite snapshot, including committed WAL data."""
        self.snapshot(self.path, destination)

    @staticmethod
    def snapshot(source: Path, destination: Path) -> None:
        """Snapshot an existing live SQLite file read-only without owning its writer lease."""
        if not source.is_file():
            raise ValueError("Source database does not exist")
        descriptor = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(descriptor)
        with (
            closing(sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)) as reader,
            closing(sqlite3.connect(destination)) as target,
        ):
            reader.backup(target)
            if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Snapshot integrity check failed")

    @staticmethod
    def restore(snapshot: Path, destination: Path) -> None:
        """Restore into a new offline path; never overwrite a running database."""
        if not snapshot.is_file():
            raise ValueError("Snapshot does not exist")
        descriptor = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(descriptor)
        with (
            closing(sqlite3.connect(f"{snapshot.resolve().as_uri()}?mode=ro", uri=True)) as source,
            closing(sqlite3.connect(destination)) as target,
        ):
            if source.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Snapshot integrity check failed")
            source.backup(target)
