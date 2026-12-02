"""Configuration and real SQLite persistence boundaries."""

import sqlite3
import subprocess
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient

from swings.cli import main
from swings.config import Config
from swings.models import ContractIdentity, Position
from swings.state import Store
from swings.web import create_app


def test_safe_configuration_and_liveness(config: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    assert not config.polling_enabled and not config.notifications_enabled
    assert not config.tradier_key
    assert config.session_secret not in repr(config)
    with pytest.raises(ValueError, match="Argon2"):
        Config.from_env({})
    for changes in (
        {"tradier_origin": "https://untrusted.invalid/v1"},
        {"session_secret": "short"},
        {"requests_per_minute": 21},
        {"notifications_enabled": True},
        {"environment": "unrecognized"},
        {"hermes_url": "https://private.invalid/webhooks/swings-alerts"},
    ):
        with pytest.raises(ValueError):
            replace(config, **changes)
    with TestClient(create_app(config)) as client:
        response = client.get("/healthz")
        assert response.status_code == 200 and response.json() == {"status": "ok"}
    password_file = config.data_dir / "password.env"
    monkeypatch.setattr("sys.argv", ["swings", "password", "--output", str(password_file)])
    monkeypatch.setattr("getpass.getpass", lambda _: "synthetic-test-password")
    main()
    result = subprocess.run(
        ["sh", "-c", '. "$1"; printf "%s" "$SWINGS_PASSWORD_HASH"', "test", str(password_file)],
        check=True,
        capture_output=True,
        text=True,
    )
    assert PasswordHasher().verify(result.stdout, "synthetic-test-password")
    assert password_file.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        main()


def test_migration_restart_and_guard(tmp_path: Path) -> None:
    path = tmp_path / "state.db"
    store = Store(path)
    store.put_document("watchlist", "current", ["XYZ"])
    with pytest.raises(RuntimeError, match="active instance"):
        Store(path)
    store.close()
    restarted = Store(path)
    assert restarted.document("watchlist", "current") == '["XYZ"]'
    assert restarted.rows("PRAGMA user_version")[0][0] == 2
    restarted.close()


def test_position_edits_and_outbox_are_atomic(tmp_path: Path) -> None:
    store = Store(tmp_path / "state.db")
    now = datetime(2026, 11, 30, 18, tzinfo=UTC)
    position = Position(
        symbol="XYZ",
        contract="XYZ261218C00100000",
        side="call",
        strike=100,
        expiry=date(2026, 12, 18),
        quantity=1,
        entry_cost=10,
    )
    key = store.save_position(position, now)
    with pytest.raises(sqlite3.IntegrityError), store.transaction() as connection:
        connection.execute("UPDATE positions SET version=9 WHERE id=?", (key,))
        connection.execute("INSERT INTO positions(id) VALUES(?)", (key,))
    assert store.rows("SELECT version FROM positions")[0][0] == 1
    store.save_position(position.model_copy(update={"quantity": 2}), now, position_id=key)
    assert store.rows("SELECT version FROM positions")[0][0] == 1
    store.save_position(position.model_copy(update={"entry_cost": 12}), now, position_id=key)
    assert store.rows("SELECT version FROM positions")[0][0] == 2
    store.close_position(key, now)
    with pytest.raises(ValueError, match="closed"):
        store.save_position(position, now, position_id=key)
    store.close()


@pytest.mark.parametrize(
    ("contract", "symbol", "expiry", "side", "strike"),
    [
        (" spy   261218c00600000 ", "SPY", "2026-12-18", "call", 600),
        ("AAPL280229P00150250", "AAPL", "2028-02-29", "put", 150.25),
        ("ABCDEF690101C00000001", "ABCDEF", "2069-01-01", "call", 0.001),
        ("X991231P99999999", "X", "2099-12-31", "put", 99999.999),
    ],
)
def test_contract_identity_round_trip(contract, symbol, expiry, side, strike) -> None:
    decoded = ContractIdentity.model_validate({"contract": contract})
    encoded = ContractIdentity.model_validate(
        {"symbol": symbol.lower(), "expiry": expiry, "side": side, "strike": strike}
    )
    assert decoded == encoded
    position = Position.model_validate({"contract": contract, "quantity": 2, "entry_cost": 4.25})
    assert position.symbol == symbol and position.expiry.isoformat() == expiry
    assert position.side == side and position.strike == strike
    assert position.contract == encoded.contract
    assert Position.model_validate_json(position.model_dump_json()) == position


@pytest.mark.parametrize(
    "values",
    [
        {"contract": "SPY261332C00600000"},
        {"contract": "SPY260229C00600000"},
        {"contract": "SPY1261218C00600000"},
        {"contract": "SPY261218X00600000"},
        {"contract": "SPY261218C00000000"},
        {"contract": "SPY261218C0060000"},
        {"contract": "SPY261218C00600000", "symbol": "AMD"},
        {"contract": "SPY261218C00600000", "side": "put"},
        {"contract": "SPY261218C00600000", "expiry": "2026-12-19"},
        {"contract": "SPY261218C99999999", "strike": 99999.998},
        {"symbol": "SPY", "expiry": "1999-12-31", "side": "call", "strike": 600},
        {"symbol": "SPY", "expiry": "2100-01-01", "side": "put", "strike": 600},
        {"symbol": "SPY", "expiry": "2026-12-18", "side": "call", "strike": 600.0001},
        {"symbol": "SPY", "expiry": "2026-12-18", "side": "call", "strike": 100000},
        {"symbol": "SPY", "expiry": "2026-12-18", "side": "call", "strike": float("nan")},
        {"symbol": "SPY", "expiry": "2026-12-18", "side": "call"},
        {},
    ],
)
def test_contract_identity_rejects_invalid_input(values) -> None:
    with pytest.raises(ValueError):
        ContractIdentity.model_validate(values)


def test_consistent_snapshot_restore(tmp_path: Path) -> None:
    store = Store(tmp_path / "state.db")
    store.put_document("settings", "dated", {"rate": 0.042})
    store.put_document("notifications", "acceptance", {"confirmed_visible": True})
    with store.transaction() as connection:
        connection.execute(
            "INSERT INTO outbox(event_id,body,created_at,expires_at,next_attempt,status,attempts) "
            "VALUES('synthetic',?,'2026-11-30','2026-12-01','2026-11-30','uncertain',2)",
            (b'{"text":"synthetic immutable snapshot event"}',),
        )
    snapshot = tmp_path / "backup.db"
    store.backup(snapshot)
    live_snapshot = tmp_path / "live-backup.db"
    Store.snapshot(store.path, live_snapshot)
    restored_path = tmp_path / "restored.db"
    Store.restore(snapshot, restored_path)
    restored = Store(restored_path)
    assert restored.document("settings", "dated") == '{"rate":0.042}'
    assert restored.rows("PRAGMA integrity_check")[0][0] == "ok"
    assert restored.document("notifications", "acceptance") == '{"confirmed_visible":true}'
    event = restored.rows("SELECT * FROM outbox")[0]
    assert event["status"] == "uncertain" and event["attempts"] == 2
    assert bytes(event["body"]) == b'{"text":"synthetic immutable snapshot event"}'
    assert snapshot.read_bytes() == live_snapshot.read_bytes()
    with pytest.raises(FileExistsError):
        Store.restore(snapshot, restored_path)
    restored.close()
    store.close()


def test_retention_and_source_boundaries(tmp_path: Path) -> None:
    store = Store(tmp_path / "state.db")
    now = datetime(2026, 11, 30, tzinfo=UTC)
    store.capture("quotes", b'{"quotes":null}', now - timedelta(days=8), "missing data")
    store.capture("quotes", b'{"quotes":[]}', now, None)
    with pytest.raises(ValueError, match="2 MiB"):
        store.capture("quotes", b"x" * (2 * 1024 * 1024 + 1), now, None)
    with store.transaction() as connection:
        for day in ("2026-04-29", "2026-04-30", "2026-11-30"):
            connection.execute(
                "INSERT INTO iv_observations VALUES(?,?,?,?,?,?)",
                ("XYZ", "atm-v1", day, now.isoformat(), 0.3, '{"faithful_source":true}'),
            )
    store.retain(now)
    assert len(store.rows("SELECT * FROM captures")) == 1
    assert len(store.rows("SELECT * FROM iv_observations")) == 2
    store.close()


def test_v1_database_migrates_with_preupgrade_snapshot(tmp_path: Path) -> None:
    from swings.state import SCHEMA

    path = tmp_path / "state.db"
    position = Position(
        symbol="SPY",
        contract="SPY261230C00098000",
        side="call",
        strike=98,
        expiry=date(2026, 12, 30),
        quantity=1,
        entry_cost=10,
    )
    with sqlite3.connect(path) as connection:
        for statement in SCHEMA:
            connection.execute(statement)
        connection.execute(
            "INSERT INTO positions(id,body,version,updated_at) VALUES('p1',?,1,'2026-11-30')",
            (position.model_dump_json(),),
        )
        connection.execute("PRAGMA user_version=1")
    connection.close()
    store = Store(path)
    assert store.rows("PRAGMA user_version")[0][0] == 2
    assert store.rows("SELECT ticket_id FROM outbox") == [] and store.tickets() == []
    assert Position.model_validate_json(store.rows("SELECT body FROM positions")[0][0]) == position
    store.close()
    (snapshot,) = tmp_path.glob("state.v1-*.db")
    with sqlite3.connect(snapshot) as old:
        assert old.execute("PRAGMA user_version").fetchone()[0] == 1
        assert not old.execute("SELECT 1 FROM sqlite_master WHERE name='tickets'").fetchall()
    old.close()
