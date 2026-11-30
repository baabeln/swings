"""Private access, persistent manual workflows and explicit offline states."""

import re
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from swings.auth import COOKIE
from swings.config import Config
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


def test_persisted_position_lifecycle_and_validation(config: Config) -> None:
    with TestClient(create_app(config), base_url="https://testserver") as client:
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
    with TestClient(create_app(config), base_url="https://testserver") as client:
        csrf = _login(client)
        assert "SPY261230C00098000" in client.get("/").text
        assert (
            client.post(
                "/positions", data={**data, "csrf": csrf, "position_id": key, "entry_cost": "12"}
            ).status_code
            == 200
        )
        assert "$13.8000" in client.get("/").text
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
