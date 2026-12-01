"""Private access, persistent manual workflows and explicit offline states."""

import json
import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from swings.auth import COOKIE
from swings.calendar import Capability, Earnings, configuration_identity
from swings.config import Config
from swings.models import Position
from swings.web import create_app


def _csrf(client: TestClient, path: str = "/") -> str:
    response = client.get(path)
    match = re.search(r'name="csrf" value="([^"]+)"', response.text)
    assert match, response.text
    return match.group(1)


def _login(client: TestClient) -> str:
    token = _csrf(client, "/login")
    response = client.post(
        "/login",
        data={"csrf": token, "password": "synthetic-test-password"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    cookie = response.headers["set-cookie"]
    assert "Secure" in cookie and "HttpOnly" in cookie and "SameSite=strict" in cookie
    return _csrf(client)


def test_anonymous_csrf_expiry_and_logout_revocation(config: Config) -> None:
    now = [datetime(2026, 11, 30, 18, tzinfo=UTC)]
    with TestClient(
        create_app(config, clock=lambda: now[0]), base_url="https://testserver"
    ) as client:
        for path in ("/", "/scanner", "/settings", "/diagnostics", "/positions/new"):
            response = client.get(path, follow_redirects=False)
            assert response.status_code == 303 and response.headers["location"] == "/login"
            assert "contract" not in response.text
        assert client.get("/healthz").json() == {"status": "ok"}
        assert client.get("/readyz").status_code == 200
        assert client.post("/login", data={"password": "x"}).status_code == 403
        csrf = _login(client)
        assert client.post("/settings/watchlist", data={"symbols": "SPY"}).status_code == 403
        assert client.post("/logout", data={"csrf": "wrong"}).status_code == 403
        copied = client.cookies.get(COOKIE)
        assert (
            client.post("/logout", data={"csrf": csrf}, follow_redirects=False).status_code == 303
        )
        client.cookies.set(COOKIE, copied)
        assert client.get("/", follow_redirects=False).status_code == 303
        client.cookies.clear()
        _login(client)
        now[0] += timedelta(hours=9)
        assert client.get("/", follow_redirects=False).status_code == 303

    now[0] = datetime(2026, 11, 30, 18, tzinfo=UTC)
    app = create_app(replace(config, polling_enabled=True), clock=lambda: now[0])
    with TestClient(app, base_url="https://testserver") as client:
        store = app.state.store
        store.put_document("watchlist", "current", [])
        with store.transaction() as connection:
            connection.execute(
                "INSERT INTO jobs VALUES('scan:AMD','2026-11-27','failed',?,'synthetic failure')",
                (now[0].isoformat(),),
            )
        assert client.get("/readyz").status_code == 200
        store.put_document("watchlist", "current", ["SPY"])
        with store.transaction() as connection:
            connection.execute(
                "INSERT INTO jobs VALUES('poll','2026-11-30:21','failed',?,'synthetic failure') "
                "ON CONFLICT(job,session) DO UPDATE SET status='failed',"
                "updated_at=excluded.updated_at",
                (now[0].isoformat(),),
            )
        response = client.get("/readyz")
        assert response.status_code == 503 and response.text == "not ready"
        assert client.get("/healthz").status_code == 200
        with store.transaction() as connection:
            connection.execute("UPDATE jobs SET status='complete' WHERE job='poll'")
            connection.execute(
                "INSERT INTO jobs VALUES('scan:SPY','2026-11-30','failed',?,'synthetic failure')",
                (now[0].isoformat(),),
            )
        assert client.get("/readyz").status_code == 200
        now[0] = now[0].replace(hour=22)
        assert client.get("/readyz").status_code == 200
        now[0] = now[0].replace(hour=20, minute=50)
        assert client.get("/readyz").status_code == 503
        store.put_document("watchlist", "current", [])
        assert client.get("/readyz").status_code == 200
        assert len(store.rows("SELECT * FROM jobs WHERE status='failed'")) >= 2
        client.portal.call(app.state.runtime.close)
        assert client.get("/readyz").status_code == 503
    with TestClient(
        create_app(config, clock=lambda: now[0]), base_url="https://testserver"
    ) as client:
        assert client.get("/readyz").status_code == 200


@pytest.mark.parametrize(
    "changes",
    [
        {"entry_cost": "12"},
        {"quantity": "2"},
        {"contract": "SPY261230P00098000", "side": "put"},
        {"shelf": "110"},
        {"projection": "trading"},
        {"profit_first": "0.20"},
        {},
    ],
)
def test_persisted_position_lifecycle_and_validation(config: Config, quote_pair, changes) -> None:
    now = datetime(2026, 11, 30, 18, tzinfo=UTC)
    app = create_app(config, clock=lambda: now)
    with TestClient(app, base_url="https://testserver") as client:
        csrf = _login(client)
        data = {
            "csrf": csrf,
            "symbol": "SPY",
            "contract": "SPY261230C00098000",
            "side": "call",
            "strike": "98",
            "expiry": "2026-12-30",
            "quantity": "1",
            "entry_cost": "10",
            "enabled": "true",
        }
        for changed in (
            {"quantity": "-1"},
            {"entry_cost": "nan"},
            {"contract": "SPY1261230C00098000"},
        ):
            assert client.post("/positions", data={**data, **changed}).status_code == 400
        assert client.post("/positions", data=data, follow_redirects=False).status_code == 303
        page = client.get("/")
        assert "SPY261230C00098000" in page.text and "no captured observation" in page.text
        assert "$11.5000" in page.text and "$8.0000" in page.text
        key = re.search(r"/positions/([^/]+)/edit", page.text).group(1)
        assert client.get(f"/positions/{key}/edit").status_code == 200
        position = Position.model_validate_json(
            app.state.store.rows("SELECT body FROM positions WHERE id=?", (key,))[0]["body"]
        )
        underlying, option = quote_pair(now=now)
        analysis = app.state.runtime.work.analyze(position, underlying, option, now)
        app.state.store.put_document("analysis", key, analysis)
        assert "Local IV" in client.get("/").text
    app = create_app(config, clock=lambda: now)
    with TestClient(app, base_url="https://testserver") as client:
        csrf = _login(client)
        assert "Local IV" in client.get("/").text
        assert (
            client.post(
                "/positions", data={**data, "csrf": csrf, "position_id": key, **changes}
            ).status_code
            == 200
        )
        analytical_edit = bool(changes) and "profit_first" not in changes
        if analytical_edit:
            assert app.state.store.document("analysis", key) is None
            assert "Local IV" not in client.get("/").text
            # A request already awaiting quotes may finish after the edit.
            app.state.store.put_document("analysis", key, analysis)
            page = client.get("/").text
            assert "Local IV" not in page and "Observed bid" not in page
            assert "refresh required" in page
        else:
            assert "Local IV" in client.get("/").text
        updated = Position.model_validate_json(
            app.state.store.rows("SELECT body FROM positions WHERE id=?", (key,))[0]["body"]
        )
        underlying, option = quote_pair(now=now, symbol=updated.contract, option_type=updated.side)
        app.state.store.put_document(
            "analysis", key, app.state.runtime.work.analyze(updated, underlying, option, now)
        )
        page = client.get("/").text
        assert "Local IV" in page
        assert f"position value ${round(option.bid * 100 * updated.quantity, 4)}" in page
        if "entry_cost" in changes:
            assert "$13.8000" in page
        assert client.post(f"/positions/{key}/close", data={"csrf": csrf}).status_code == 200
        assert "No active positions" in client.get("/").text


def test_watchlist_settings_and_visible_not_configured_state(config: Config) -> None:
    app = create_app(config)
    with TestClient(app, base_url="https://testserver") as client:
        csrf = _login(client)
        assert "not configured" in client.get("/").text
        assert "warming up" in client.get("/scanner").text
        assert client.get("/settings").status_code == 200
        assert client.get("/diagnostics").status_code == 200
        assert client.post("/refresh", data={"csrf": csrf}).status_code == 400
        assert (
            client.post(
                "/settings/watchlist", data={"csrf": csrf, "symbols": "SPY, AMD, SPY"}
            ).status_code
            == 200
        )
        page = client.get("/settings")
        assert 'value="SPY, AMD"' in page.text
        assert (
            client.post(
                "/settings/watchlist", data={"csrf": csrf, "symbols": "SPY<script>"}
            ).status_code
            == 400
        )
        assert (
            client.post("/diagnostics/capability", data={"csrf": csrf, "symbol": "SPY"}).status_code
            == 400
        )
        assert client.get("/positions/missing/edit").status_code == 404
        client.portal.call(app.state.runtime.close)
        assert client.get("/readyz").status_code == 503
        assert client.get("/healthz").status_code == 200

    now = [datetime(2026, 11, 30, 18, tzinfo=UTC)]
    captured_at = now[0]
    configured = replace(config, tradier_key="synthetic-token")
    app = create_app(configured, clock=lambda: now[0])
    receipt = Capability(
        verified=True,
        checked_at=captured_at,
        environment="production",
        rights_confirmed=True,
        configuration_identity=configuration_identity(configured),
        underlying_symbol="AMD",
        option_symbol="AMD261230C00098000",
        underlying_times=[],
        option_times=[],
        greek_time=None,
        reason=None,
    )
    with TestClient(app, base_url="https://testserver") as client:
        csrf = _login(client)
        store = app.state.store
        store.put_document("watchlist", "current", ["AMD"])
        store.put_document("capability", "current", receipt.model_dump(mode="json"))
        store.put_document(
            "scan",
            "AMD",
            {
                "at": captured_at.isoformat(),
                "eligible": False,
                "reason": "upstream_unavailable",
                "filters": [],
                "candidates": [],
            },
        )
        failed_page = client.get("/scanner").text
        assert "upstream_unavailable" in failed_page
        assert "Eligible research matches" not in failed_page
        earnings = Earnings(
            state="known_none",
            source="synthetic dated knowledge",
            checked_at=captured_at,
            valid_until=captured_at + timedelta(days=7),
            known_none_until=captured_at + timedelta(days=8),
        )
        store.put_document("earnings", "AMD", earnings.model_dump(mode="json"))
        scan = {
            "at": captured_at.isoformat(),
            "valid_until": (captured_at + timedelta(seconds=120)).isoformat(),
            "inputs": {
                "configuration": configuration_identity(configured),
                "strategy": None,
                "assumptions": None,
                "earnings": store.document("earnings", "AMD"),
                "history": None,
            },
            "eligible": True,
            "filters": [],
            "candidates": [
                {
                    "contract": receipt.option_symbol,
                    "bid": 4.68,
                    "ask": 4.72,
                    "entry_midpoint": 4.7,
                    "indicative_entry": 4.7,
                    "target_15": 5.405,
                    "target_25": 5.875,
                    "delta": 0.62,
                    "iv": 0.3,
                    "as_of": captured_at.isoformat(),
                    "increment_reason": "not order-ready",
                }
            ],
        }
        store.put_document("scan", "AMD", scan)
        original = store.document("scan", "AMD")
        assert "Eligible research matches" in client.get("/scanner").text
        for offset in (-6, 121):
            now[0] = captured_at + timedelta(seconds=offset)
            page = client.get("/scanner").text
            assert "Eligible research matches" not in page
            assert "Historical scan" in page and "provisional only" in page
        now[0] = captured_at
        store.put_document("capability", "current", {"verified": False})
        assert "Eligible research matches" not in client.get("/scanner").text
        store.put_document("capability", "current", receipt.model_dump(mode="json"))
        assert (
            client.post(
                "/settings/earnings",
                data={
                    "csrf": csrf,
                    "symbol": "AMD",
                    **earnings.model_copy(
                        update={
                            "state": "event",
                            "event_at": captured_at + timedelta(days=1),
                        }
                    ).model_dump(mode="json"),
                },
            ).status_code
            == 200
        )
        assert "Eligible research matches" not in client.get("/scanner").text
        store.put_document("earnings", "AMD", earnings.model_dump(mode="json"))
        for key in ("strategy", "assumptions"):
            store.put_document("settings", key, {"changed": True})
            assert "Eligible research matches" not in client.get("/scanner").text
            with store.transaction() as connection:
                connection.execute("DELETE FROM documents WHERE kind='settings' AND key=?", (key,))
        approaching = earnings.model_copy(
            update={
                "state": "event",
                "event_at": captured_at + timedelta(days=7, seconds=60),
            }
        )
        store.put_document("earnings", "AMD", approaching.model_dump(mode="json"))
        scan["inputs"]["earnings"] = store.document("earnings", "AMD")
        store.put_document("scan", "AMD", scan)
        assert "Eligible research matches" in client.get("/scanner").text
        now[0] += timedelta(seconds=61)
        assert "Eligible research matches" not in client.get("/scanner").text
        now[0] = captured_at
        scan["inputs"]["earnings"] = json.loads(original)["inputs"]["earnings"]
        store.put_document("earnings", "AMD", earnings.model_dump(mode="json"))
        store.put_document("scan", "AMD", scan)
        assert store.document("scan", "AMD") == original
        assert "Eligible research matches" in client.get("/scanner").text
        assert not store.rows("SELECT * FROM captures")
    rotated = replace(configured, tradier_key="rotated-synthetic-token")
    app = create_app(rotated, clock=lambda: now[0])
    with TestClient(app, base_url="https://testserver") as client:
        _login(client)
        app.state.store.put_document(
            "capability",
            "current",
            receipt.model_copy(
                update={
                    "configuration_identity": configuration_identity(rotated),
                }
            ).model_dump(mode="json"),
        )
        page = client.get("/scanner").text
        assert "Eligible research matches" not in page and "Historical scan" in page
        assert app.state.store.document("scan", "AMD") == original


def test_persistent_login_throttling(config: Config) -> None:
    with TestClient(create_app(config), base_url="https://testserver") as client:
        token = _csrf(client, "/login")
        for _ in range(5):
            assert (
                client.post("/login", data={"csrf": token, "password": "incorrect"}).status_code
                == 401
            )
        response = client.post(
            "/login", data={"csrf": token, "password": "synthetic-test-password"}
        )
        assert response.status_code == 429 and "retry-after" in response.headers
