"""Configuration and real SQLite persistence boundaries."""

import sqlite3
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from swings.config import Config
from swings.models import Position
from swings.state import Store
from swings.web import create_app


def test_safe_configuration_and_liveness(config: Config) -> None:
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


def test_migration_restart_and_guard(tmp_path: Path) -> None:
    path = tmp_path / "state.db"
    store = Store(path)
    store.put_document("watchlist", "current", ["XYZ"])
    with pytest.raises(RuntimeError, match="active instance"):
        Store(path)
    store.close()
    restarted = Store(path)
    assert restarted.document("watchlist", "current") == '["XYZ"]'
    assert restarted.rows("PRAGMA user_version")[0][0] == 1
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


def test_consistent_snapshot_restore(tmp_path: Path) -> None:
    store = Store(tmp_path / "state.db")
    store.put_document("settings", "dated", {"rate": 0.042})
    snapshot = tmp_path / "backup.db"
    store.backup(snapshot)
    restored_path = tmp_path / "restored.db"
    Store.restore(snapshot, restored_path)
    restored = Store(restored_path)
    assert restored.document("settings", "dated") == '{"rate":0.042}'
    assert restored.rows("PRAGMA integrity_check")[0][0] == "ok"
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
