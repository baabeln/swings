"""Synthetic sender contracts, recovery timing and privacy; no sibling package required."""

import asyncio
import hashlib
import hmac
import json
import uuid
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from email.utils import format_datetime
from unittest.mock import MagicMock

import httpx
import pytest

from swings.calendar import Exchange
from swings.config import Config
from swings.models import Position
from swings.monitor import evaluate_position, sanitize_text
from swings.notifications import Sender, acceptance_valid, configuration_identity
from swings.runtime import Runtime
from swings.state import Store, encode

NOW = datetime(2026, 11, 30, 18, tzinfo=UTC)


def _event(store: Store, now: datetime) -> str:
    event_id = f"production:{uuid.uuid4()}"
    expires = now + timedelta(minutes=30)
    body = encode(
        {
            "schema_version": 1,
            "event_id": event_id,
            "occurred_at": now.isoformat(),
            "expires_at": expires.isoformat(),
            "environment": "production",
            "text": "Synthetic integration check; no position data.",
        }
    )
    with store.transaction() as connection:
        connection.execute(
            "INSERT INTO outbox(event_id,body,created_at,expires_at,next_attempt) "
            "VALUES(?,?,?,?,?)",
            (event_id, body, now.isoformat(), expires.isoformat(), now.isoformat()),
        )
    return event_id


def _configured(config: Config, *, enabled: bool = True) -> Config:
    return replace(
        config,
        environment="production",
        notifications_enabled=enabled,
        hermes_url="https://receiver.invalid/webhooks/swings-alerts",
        hermes_secret="synthetic-receiver-secret-not-a-credential",
    )


def _accept(store: Store, config: Config) -> None:
    store.put_document(
        "notifications",
        "acceptance",
        {
            "schema_version": 1,
            "identity": configuration_identity(config),
            "confirmed_visible": True,
            "confirmed_rights": True,
            "confirmed_private_audience": True,
        },
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("code", "kind", "expected"),
    [
        (200, "delivered", "delivered"),
        (200, "duplicate", "delivered"),
        (200, "legacy", "suspended"),
        (200, "mismatch", "suspended"),
        (200, "version", "suspended"),
        (200, "empty", "suspended"),
        (200, "missing-duplicate", "suspended"),
        (202, "pending", "pending"),
        (202, "uncertain", "uncertain"),
        (202, "legacy", "suspended"),
        (502, "retryable_failure", "retryable"),
        (503, "html", "uncertain"),
        (401, "html", "suspended"),
        (404, "html", "suspended"),
        (409, "conflict", "terminal"),
        (413, "limit", "terminal"),
        (410, "expired", "expired"),
        (429, "rate", "retryable"),
    ],
)
async def test_exact_bytes_signature_and_acknowledgment(
    config: Config, caplog: pytest.LogCaptureFixture, code: int, kind: str, expected: str
) -> None:
    config = _configured(config)
    store = Store(config.data_dir / "swings.db")
    event_id = _event(store, NOW)
    original = bytes(store.rows("SELECT body FROM outbox")[0]["body"])
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        assert request.content == original
        assert request.headers["X-Request-ID"] == event_id
        assert hmac.compare_digest(
            request.headers["X-Webhook-Signature"],
            hmac.new(config.hermes_secret.encode(), original, hashlib.sha256).hexdigest(),
        )
        payload: dict[str, object] = {
            "schema_version": 1,
            "event_id": event_id,
            "status": "delivered" if kind == "duplicate" else kind,
            "duplicate": kind == "duplicate",
        }
        if kind == "legacy":
            payload = {"status": "duplicate"}
        elif kind == "mismatch":
            payload["event_id"] = f"production:{uuid.uuid4()}"
        elif kind == "version":
            payload["schema_version"] = True
        elif kind == "empty":
            payload = {}
        elif kind == "missing-duplicate":
            payload["status"] = "delivered"
            payload.pop("duplicate")
        elif kind == "uncertain":
            payload.update(status="pending", uncertain=True)
        if kind == "html":
            return httpx.Response(code, text="synthetic proxy failure")
        return httpx.Response(code, json=payload)

    sender = Sender(
        config,
        store,
        Exchange(),
        clock=lambda: NOW,
        jitter=lambda: 0,
        transport=httpx.MockTransport(respond),
    )
    _accept(store, config)
    try:
        await sender.dispatch()
        event = store.rows("SELECT * FROM outbox")[0]
        assert event["status"] == expected and event["attempts"] == 1
        assert bytes(event["body"]) == original
        await sender.dispatch()
        assert len(calls) == 1
        assert config.hermes_secret not in caplog.text
        assert json.loads(original)["text"] not in caplog.text
    finally:
        await sender.close()
        store.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    [
        "timing",
        "http-date",
        "limit",
        "expiry-guidance",
        "restart",
        "closed",
        "version",
        "contract-expired",
    ],
)
async def test_due_retries_expiry_limit_restart_and_send_time_relevance(
    config: Config, case: str
) -> None:
    config = _configured(config)
    clock = [datetime(2026, 12, 31, 18, tzinfo=UTC) if case == "contract-expired" else NOW]
    store = Store(config.data_dir / "swings.db")
    event_id = _event(store, clock[0])
    calls: list[bytes] = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request.content)
        guidance = {}
        if case == "http-date":
            guidance["Retry-After"] = format_datetime(clock[0] + timedelta(seconds=60), usegmt=True)
        elif case == "expiry-guidance":
            guidance["Retry-After"] = "3600"
        return httpx.Response(
            502,
            headers=guidance,
            json={
                "schema_version": 1,
                "event_id": event_id,
                "status": "retryable_failure",
            },
        )

    sender = Sender(
        config,
        store,
        Exchange(),
        clock=lambda: clock[0],
        jitter=lambda: 0,
        transport=httpx.MockTransport(respond),
    )
    _accept(store, config)
    try:
        if case in {"closed", "version", "contract-expired"}:
            position = Position(
                symbol="SPY",
                contract="SPY261230C00098000",
                side="call",
                strike=98,
                expiry=date(2026, 12, 30),
                quantity=1,
                entry_cost=10,
            )
            key = store.save_position(position, clock[0])
            with store.transaction() as connection:
                connection.execute(
                    "UPDATE outbox SET position_id=?,version=?,rule='premium_loss'",
                    (key, 2 if case == "version" else 1),
                )
                if case == "closed":
                    connection.execute("UPDATE positions SET closed=1")
        elif case == "restart":
            with store.transaction() as connection:
                connection.execute("UPDATE outbox SET status='sending',attempts=1")
            await sender.close()
            sender = Sender(
                config,
                store,
                Exchange(),
                clock=lambda: clock[0],
                jitter=lambda: 0,
                transport=httpx.MockTransport(respond),
            )
            assert store.rows("SELECT status FROM outbox")[0][0] == "uncertain"
        await sender.dispatch()
        event = store.rows("SELECT * FROM outbox")[0]
        if case in {"closed", "version", "contract-expired"}:
            assert not calls and event["status"] in {"cancelled", "expired"}
        elif case == "expiry-guidance":
            assert len(calls) == 1 and event["status"] == "expired"
        elif case == "limit":
            for _ in range(7):
                clock[0] = datetime.fromisoformat(event["next_attempt"])
                await sender.dispatch()
                event = store.rows("SELECT * FROM outbox")[0]
            assert event["status"] == "dead_letter" and event["attempts"] == 8
            await sender.dispatch()
            assert len(calls) == 8 and len(set(calls)) == 1
        else:
            expected_delay = 60 if case == "http-date" else (4 if case == "restart" else 2)
            assert datetime.fromisoformat(event["next_attempt"]) == (
                clock[0] + timedelta(seconds=expected_delay)
            )
            clock[0] += timedelta(seconds=expected_delay - 1)
            await sender.dispatch()
            assert len(calls) == 1
            clock[0] += timedelta(seconds=1)
            await sender.dispatch()
            assert len(calls) == 2 and calls[0] == calls[1]
    finally:
        await sender.close()
        store.close()


@pytest.mark.asyncio
async def test_disabled_gate_explicit_acceptance_rotation_and_independent_runtime(
    config: Config,
) -> None:
    config = _configured(config, enabled=False)
    store = Store(config.data_dir / "swings.db")
    _event(store, NOW)
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(
            200,
            json={
                "schema_version": 1,
                "event_id": request.headers["X-Request-ID"],
                "status": "delivered",
                "duplicate": False,
            },
        )

    sender = Sender(
        config, store, Exchange(), clock=lambda: NOW, transport=httpx.MockTransport(respond)
    )
    runtime = None
    try:
        await sender.dispatch()
        assert not calls
        probe_id, status = await sender.probe()
        assert status == "delivered" and len(calls) == 1
        with pytest.raises(ValueError, match="confirmations"):
            sender.accept(
                probe_id, confirm_visible=False, confirm_rights=True, confirm_private_audience=True
            )
        sender.accept(
            probe_id, confirm_visible=True, confirm_rights=True, confirm_private_audience=True
        )
        assert acceptance_valid(store, config)
        await sender.dispatch()
        assert len(calls) == 1
        await sender.close()
        enabled = replace(config, notifications_enabled=True)
        sender = Sender(
            enabled, store, Exchange(), clock=lambda: NOW, transport=httpx.MockTransport(respond)
        )
        monotonic = [0.0]
        work = MagicMock()
        runtime = Runtime(
            enabled,
            store,
            work,
            Exchange(),
            clock=lambda: NOW,
            monotonic=lambda: monotonic[0],
            dispatch=sender.dispatch,
        )
        await runtime.step(NOW)
        assert runtime._send_task is not None
        await runtime._send_task
        assert len(calls) == 2
        _event(store, NOW)
        monotonic[0] = 4
        await runtime.step(NOW)
        await asyncio.sleep(0)
        assert len(calls) == 2
        monotonic[0] = 5
        await runtime.step(NOW)
        assert runtime._send_task is not None
        await runtime._send_task
        assert len(calls) == 3
        work.poll_positions.assert_not_called()
        rotated = replace(enabled, hermes_secret="rotated-synthetic-secret-not-a-credential")
        assert not acceptance_valid(store, rotated)
        await sender.close()
        sender = Sender(
            rotated, store, Exchange(), clock=lambda: NOW, transport=httpx.MockTransport(respond)
        )
        with pytest.raises(ValueError, match="changed receiver"):
            await sender.probe(probe_id)
        await sender.dispatch()
        assert len(calls) == 3
        assert json.loads(store.document("runtime", "sender") or "{}")["status"] == "gated"
    finally:
        if runtime is not None:
            await runtime.close()
        await sender.close()
        store.close()


@pytest.mark.parametrize(
    "user_text",
    [
        "@everyone @here",
        "<@123456> <@!123456> <@&123456>",
        "https://evil.test/private www.evil.test discord.gg/not-an-invite",
        "[click](https://evil.test) ftp://evil.test",
        "\x00\x1b@everyone",
        "\U0001f600" * 1000,
    ],
)
def test_sanitized_allowlist_and_minimal_event_body(config: Config, user_text: str) -> None:
    app_link = "https://swings.abelnhome.com"
    safe = sanitize_text(user_text + " " + app_link, app_link=app_link)
    assert len(safe.encode("utf-16-le")) <= 3600
    assert all(marker not in safe for marker in ("@everyone", "@here", "<@123", "<@!", "<@&"))
    assert "evil.test" not in safe and "discord.gg/" not in safe
    assert sanitize_text(safe, app_link=app_link) == safe
    store = Store(config.data_dir / "swings.db")
    try:
        position = Position(
            symbol="SPY",
            contract="SPY261210C00098000",
            side="call",
            strike=98,
            expiry=date(2026, 12, 10),
            quantity=991,
            entry_cost=101.234567,
        )
        key = store.save_position(position, NOW)
        evaluate_position(
            store,
            key,
            None,
            None,
            NOW,
            _configured(config),
            Exchange(),
            verified=False,
            reminders_only=True,
        )
        body = bytes(store.rows("SELECT body FROM outbox")[0][0])
        assert set(json.loads(body)) == {
            "schema_version",
            "event_id",
            "environment",
            "occurred_at",
            "expires_at",
            "text",
        }
        assert b"991" not in body and b"101.234567" not in body
        assert b"entry_cost" not in body and b"quantity" not in body and b"notes" not in body
    finally:
        store.close()
