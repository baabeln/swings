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
from swings.display import fixed, money, percent, when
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
        assert "$11.50" in page.text and "$8.00" in page.text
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
            assert "Local IV" not in page and "Observed quote" not in page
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
        assert f"<dt>Position value</dt><dd>{money(option.bid * 100 * updated.quantity)}" in page
        if "entry_cost" in changes:
            assert "$13.80" in page
        assert client.post(f"/positions/{key}/close", data={"csrf": csrf}).status_code == 200
        assert "No active positions" in client.get("/").text


def test_display_formatting() -> None:
    assert money(-0.25982437333839276) == "-$0.26"
    assert money(1955.0) == "$1,955.00"
    assert money(30.7825, exact=True) == "$30.7825"
    assert money(30.78, exact=True) == "$30.78"
    assert money(-3369.0, signed=True) == "-$3,369.00"
    assert money(12.5, signed=True) == "+$12.50"
    assert money(None) == money(float("nan")) == "—"
    assert fixed(0.49900888956080147, 3) == "0.499"
    assert percent(0.3185, fraction=True) == "31.85%"
    assert percent(-36.4847, signed=True) == "-36.48%"
    assert when("2026-12-01T18:39:05.788802+00:00") == "Dec 1, 2026 12:39 PM CST"
    assert when("2026-12-06T18:39:05+00:00", date_only=True) == "Dec 6, 2026"
    assert when("2027-01-15", date_only=True) == "Jan 15, 2027"
    assert when("2027-01-15") == "2027-01-15"


@pytest.mark.parametrize("has_data", [True, False])
def test_scanner_readable_results(config: Config, has_data: bool) -> None:
    now = datetime(2026, 12, 1, 18, 39, 11, tzinfo=UTC)
    app = create_app(config, clock=lambda: now)
    with TestClient(app, base_url="https://testserver") as client:
        _login(client)
        store = app.state.store
        store.put_document("watchlist", "current", ["NVDA"])
        store.put_document(
            "scan",
            "NVDA",
            {
                "at": now.isoformat(),
                "eligible": False,
                "filters": [{"name": "earnings", "status": "fail", "reason": "earnings unknown"}],
                "context": {
                    "coverage_start": None,
                    "count": 0,
                    "expected": 127,
                    "missing": 127,
                    "ready_estimate": None,
                    "reason": "warming up: six calendar months have not elapsed",
                },
                "shelves": {
                    "levels": [176.32210416666666, 170.85902083333332] if has_data else [],
                    "reason": None if has_data else "need 60 completed daily sessions",
                    "method": "60 completed sessions; 40 equal bins",
                },
                "candidates": [
                    {
                        "contract": "NVDA270115C00150000",
                        "expiry": "2027-01-15",
                        "strike": 150.0,
                        "bid": 15.15,
                        "ask": 15.3,
                        "entry_midpoint": 15.225000000000001,
                        "indicative_entry": 15.225000000000001,
                        "target_15": 17.50875,
                        "target_25": 19.03125,
                        "delta": 0.6390760944933992,
                        "iv": 0.5201642636130123,
                        "as_of": "2026-12-01T18:39:08+00:00",
                        "increment_reason": "price increment unknown; not order-ready",
                    }
                ]
                if has_data
                else [],
                "rejections": [
                    {"contract": f"excluded-{i}", "reason": reason}
                    for i, reason in enumerate(
                        ["stale quote/trade"] * 100
                        + ["only standard calls are scanner candidates"] * 50
                        + ["<untrusted provider text>"]
                    )
                ]
                if has_data
                else [],
            },
        )
        response = client.get("/scanner")
        assert response.status_code == 200
        page = response.text
        assert "Not eligible" in page and "Historical scan; provisional only" in page
        assert "Eligibility checks" in page and "earnings unknown" in page
        assert "Dec 1, 2026 12:39 PM CST" in page
        assert "Not started" in page and "0 of 127 captured" in page
        assert "Six months after first capture" in page and "warming up" in page
        if has_data:
            assert "NVDA Jan 15, 2027 $150.00 call" in page
            assert "$176.32 / $170.86" in page
            assert "$15.15 / $15.30" in page and "$15.23" in page
            assert "$17.51" in page and "$19.03" in page
            assert "0.639" in page and "52.02%" in page
            assert "not order-ready" in page and "not executable quotes" in page
            assert "15.225000000000001" not in page
            assert "0.6390760944933992" not in page
            assert "Excluded contracts (151)" in page
            assert '<th scope="row">stale quote/trade</th><td>100</td>' in page
            assert (
                '<th scope="row">only standard calls are scanner candidates</th><td>50</td>' in page
            )
            details = re.search(r'<details class="rejection-details">(.*?)</details>', page, re.S)
            assert details is not None
            assert "Show all 151 contract-level exclusions" in details[1]
            assert len(re.findall(r'<th scope="row">excluded-', details[1])) == 151
            assert "&lt;untrusted provider text&gt;" in page
            assert "<untrusted provider text>" not in page
        else:
            assert "No qualifying candidate. No order is suggested." in page
            assert "need 60 completed daily sessions" in page
            assert "Excluded contracts" not in page


@pytest.mark.parametrize("source", ["contract", "details", ""])
def test_single_source_position_entry_and_edit(config: Config, source: str) -> None:
    app = create_app(config)
    with TestClient(app, base_url="https://testserver") as client:
        csrf = _login(client)
        contract = {"contract": " aapl  280229p00150250 "}
        details = {
            "symbol": "aapl",
            "side": "put",
            "expiry": "2028-02-29",
            "strike": "150.25",
        }
        inputs = details if source == "details" else contract
        data = {
            "csrf": csrf,
            "identity_source": source,
            **inputs,
            "quantity": "2",
            "entry_cost": "4.25",
            "enabled": "true",
        }
        response = client.post("/positions", data=data, follow_redirects=False)
        assert response.status_code == 303, response.text
        row = app.state.store.rows("SELECT id, body FROM positions")[0]
        position = Position.model_validate_json(row["body"])
        assert position.contract == "AAPL280229P00150250"
        assert position.symbol == "AAPL" and position.side == "put"
        assert position.strike == 150.25 and position.expiry.isoformat() == "2028-02-29"
        assert position.quantity == 2 and position.entry_cost == 4.25
        edit = client.get(f"/positions/{row['id']}/edit")
        assert 'value="AAPL280229P00150250"' in edit.text
        assert 'value="put" selected' in edit.text
        # Source selection deliberately ignores stale fields from the other representation.
        edited = {**data, "position_id": row["id"], "identity_source": source or "contract"}
        if source == "details":
            edited.update({"contract": position.contract, "strike": "151.125"})
        else:
            edited.update({**details, "contract": "AAPL280229C00151125"})
        assert client.post("/positions", data=edited, follow_redirects=False).status_code == 303
        updated = Position.model_validate_json(
            app.state.store.rows("SELECT body FROM positions")[0]["body"]
        )
        assert updated.contract == f"AAPL280229{'P' if source == 'details' else 'C'}00151125"
        assert updated.strike == 151.125
        # Preview and save need no configured provider.
        assert not config.tradier_key


def test_position_identity_preview_is_private_and_validated(config: Config) -> None:
    app = create_app(config)
    with TestClient(app, base_url="https://testserver") as client:
        assert (
            client.post(
                "/positions/identity",
                data={"contract": "SPY261218C00600000"},
                follow_redirects=False,
            ).status_code
            == 303
        )
        csrf = _login(client)
        assert (
            client.post(
                "/positions/identity",
                data={"contract": "SPY261218C00600000"},
            ).status_code
            == 403
        )
        response = client.post(
            "/positions/identity",
            data={"csrf": csrf, "identity_source": "contract", "contract": "spy261218c00600000"},
        )
        assert response.status_code == 200
        assert response.json() == {
            "symbol": "SPY",
            "contract": "SPY261218C00600000",
            "side": "call",
            "strike": 600,
            "expiry": "2026-12-18",
        }
        generated = client.post(
            "/positions/identity",
            data={
                "csrf": csrf,
                "identity_source": "details",
                "symbol": "spy",
                "expiry": "2026-12-18",
                "strike": "600",
                "side": "call",
            },
        )
        assert generated.json() == response.json()
        for inputs in (
            {"contract": "SPY260229C00600000"},
            {"contract": "SPY261218C00600000", "strike": "601"},
            {"symbol": "SPY"},
            {"identity_source": "unknown"},
        ):
            invalid = client.post("/positions/identity", data={"csrf": csrf, **inputs})
            assert invalid.status_code == 400
            assert invalid.json()["error"]
        page = client.get("/positions/new")
        assert 'src="/static/position.js"' in page.text
        assert "Build from details" in page.text and "Paste OCC identity" in page.text
        assert client.get("/static/position.js").status_code == 200
        assert app.state.store.rows("SELECT * FROM positions") == []


def test_position_validation_retains_fields(config: Config) -> None:
    app = create_app(config)
    with TestClient(app, base_url="https://testserver") as client:
        csrf = _login(client)
        response = client.post(
            "/positions",
            data={
                "csrf": csrf,
                "identity_source": "contract",
                "contract": "BAD-OCC",
                "quantity": "3",
                "entry_cost": "4.25",
                "profit_first": "0.3",
                "shelf": "125",
                "projection": "trading",
            },
        )
        assert response.status_code == 400
        assert 'role="alert"' in response.text and "Position not saved." in response.text
        assert 'value="BAD-OCC"' in response.text
        assert 'value="contract" checked' in response.text
        assert 'value="4.25"' in response.text and 'value="3"' in response.text
        assert 'value="0.3"' in response.text and 'value="125"' in response.text
        assert 'value="trading" selected' in response.text
        assert 'value="true" checked' not in response.text
        assert app.state.store.rows("SELECT * FROM positions") == []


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


def test_ticket_fill_close_journal_earnings_and_structures(config: Config) -> None:
    from swings.state import insert_ticket

    now = datetime(2026, 11, 30, 18, tzinfo=UTC)
    app = create_app(config, clock=lambda: now)
    body = {
        "structure": "long",
        "symbol": "SPY",
        "at": now.isoformat(),
        "valid_until": now.isoformat(),
        "spot": 100.0,
        "drawdown": -0.08,
        "reference_day": "2026-11-25",
        "signals": {"zscore": -2.4, "half_life": 4.2},
        "current_iv": 0.42,
        "rv20": 0.28,
        "iv14": 0.45,
        "iv45": 0.40,
        "backwardation": True,
        "filters": [],
        "greeks": {"delta": 0.62, "gamma": 0.04, "theta_per_day": -0.05, "vega_per_point": 0.12},
        "shelf": 108.0,
        "poc": 106.0,
        "technical_stop": 93.5,
        "candidate": {
            "contract": "SPY261230C00098000",
            "expiry": "2026-12-30",
            "strike": 98.0,
            "bid": 4.05,
            "ask": 4.15,
            "iv": 0.42,
            "indicative_entry": 4.1,
        },
        "scenarios": [{"label": "+5% bounce", "spot": 105.0, "premium": 8.2}],
    }
    with TestClient(app, base_url="https://testserver") as client:
        store = app.state.store
        with store.transaction() as connection:
            ticket = insert_ticket(connection, "SPY", body, now, now + timedelta(hours=3))
        csrf = _login(client)
        page = client.get(f"/tickets/{ticket}")
        assert page.status_code == 200 and "Buy to Open" in page.text and "$4.10" in page.text
        fill = {"actual_entry_price": "4.37", "quantity": "2", "filled_at": now.isoformat()}
        assert client.post(f"/tickets/{ticket}/fill", data=fill).status_code == 403
        response = client.post(
            f"/tickets/{ticket}/fill", data=fill | {"csrf": csrf}, follow_redirects=False
        )
        assert response.status_code == 303
        position_path = response.headers["location"]
        detail = client.get(position_path)
        assert "$0.52" in detail.text and "$93.50" in detail.text
        repeat = client.post(f"/tickets/{ticket}/fill", data=fill | {"csrf": csrf})
        assert repeat.status_code == 400 and len(store.rows("SELECT * FROM positions")) == 1
        closed = client.post(
            f"{position_path}/close",
            data={"csrf": csrf, "exit_price": "5.46"},
            follow_redirects=False,
        )
        assert closed.headers["location"] == "/journal"
        trade = json.loads(store.trades()[0]["body"])
        assert trade["dollars"] == pytest.approx(218) and trade["return_pct"] > 0
        assert "Win rate" in client.get("/journal").text

        stamp = {"csrf": csrf, "state": "known_none", "date": "2027-01-15", "source": "IR"}
        assert client.post("/earnings/spy", data=stamp | {"csrf": "x"}).status_code == 403
        assert client.post("/earnings/spy", data=stamp, follow_redirects=False).status_code == 303
        assert "VALID" in client.get("/earnings").text

        spread = {
            "csrf": csrf,
            "structure": "vertical",
            "symbol": "SPY",
            "expiry": "2026-12-30",
            "side": "put",
            "long_strike": "90",
            "short_strike": "95",
            "quantity": "1",
            "net_premium": "6",
        }
        assert client.post("/structures", data=spread).status_code == 400
        saved = client.post(
            "/structures", data=spread | {"net_premium": "1.8"}, follow_redirects=False
        )
        assert saved.status_code == 303
        detail = client.get(saved.headers["location"]).text
        assert "Net Credit" in detail and "Buy to Close" in detail
        assert client.get("/").status_code == 200
