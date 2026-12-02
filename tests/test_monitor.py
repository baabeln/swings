"""Frozen clocks and real SQLite prove job identity, transactional episodes and composition."""

import asyncio
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest

from swings.calendar import Capability, Exchange, configuration_identity
from swings.config import Config
from swings.market import MarketError, Tradier
from swings.models import Position, Rules
from swings.monitor import evaluate_position, expire_events
from swings.pricing import price, years_remaining
from swings.runtime import Runtime
from swings.state import Store
from swings.work import MarketWork


@pytest.mark.parametrize(
    "symbol,watchlist,day",
    [
        ("SPY", [], date(2026, 11, 30)),
        ("SPY", ["AMD"], date(2026, 11, 30)),
        ("AMD", [], date(2026, 11, 30)),
        ("SPY", [], date(2026, 11, 27)),
        ("AMD", [], date(2026, 11, 27)),
    ],
)
async def test_current_tick_identity_restart_missed_ticks_and_closed_sessions(
    config: Config, quote_pair, symbol, watchlist, day
) -> None:
    enabled = replace(config, polling_enabled=True, tradier_key="synthetic-token")
    path = config.data_dir / "monitor.db"
    initial = datetime(2026, 11, 30, 18, tzinfo=UTC)
    for now in (initial, initial, initial + timedelta(minutes=40)):
        store = Store(path)
        store.put_document("watchlist", "current", ["SPY"])
        provider = Tradier(enabled, store, clock=lambda value=now: value)
        exchange = Exchange()
        runtime = Runtime(
            enabled,
            store,
            MarketWork(enabled, store, provider, exchange),
            exchange,
            clock=lambda value=now: value,
        )
        await runtime.step(now)
        await runtime.wait_market()
        await runtime.close()
        await provider.close()
        store.close()
    store = Store(path)
    jobs = store.rows("SELECT * FROM jobs")
    assert len(jobs) == 2 and all(row["status"] == "complete" for row in jobs)
    observed = [initial]

    def respond(request: httpx.Request) -> httpx.Response:
        underlying, option = quote_pair(now=observed[0])
        return httpx.Response(200, json={"quotes": {"quote": [underlying.raw, option.raw]}})

    provider = Tradier(
        enabled, store, transport=httpx.MockTransport(respond), clock=lambda: observed[0]
    )
    runtime = Runtime(
        enabled,
        store,
        MarketWork(enabled, store, provider, Exchange()),
        Exchange(),
        clock=lambda: observed[0],
    )
    await runtime.step(datetime(2026, 11, 29, 18, tzinfo=UTC))
    assert len(store.rows("SELECT * FROM jobs")) == 2
    store.put_document("watchlist", "current", watchlist)
    key = store.save_position(
        Position(
            symbol=symbol,
            contract=f"{symbol}261230C00098000",
            side="call",
            strike=98,
            expiry=date(2026, 12, 30),
            quantity=1,
            entry_cost=10,
        ),
        initial,
    )
    session = Exchange().session(day)
    observed[0] = session.closes + timedelta(minutes=5)
    await runtime.step(observed[0])
    await runtime.wait_market()
    expected_count = 3 if symbol == "SPY" else 2
    jobs = store.rows("SELECT * FROM jobs")
    assert len(jobs) == expected_count and all(row["status"] == "complete" for row in jobs)
    if symbol == "SPY":
        assert json.loads(store.document("analysis", key))["bid"] > 0
    observed[0] = Exchange().option_close(symbol, day)
    await runtime.step(observed[0])
    await runtime.wait_market()
    assert len(store.rows("SELECT * FROM jobs")) == expected_count
    await runtime.close()
    await provider.close()
    store.close()


def test_bid_cost_basis_concurrent_episode_rearm_and_stale_suppression(
    config: Config, quote_pair
) -> None:
    now = datetime(2026, 11, 30, 18, tzinfo=UTC)
    store = Store(config.data_dir / "monitor.db")
    position = Position(
        symbol="SPY",
        contract="SPY261230C00098000",
        side="call",
        strike=98,
        expiry=date(2026, 12, 30),
        quantity=1,
        entry_cost=10,
        rules=Rules(profit_second=0.9),
    )
    key = store.save_position(position, now)
    underlying, midpoint_only = quote_pair(bid=11, ask=13)
    assert (
        evaluate_position(
            store, key, underlying, midpoint_only, now, config, Exchange(), verified=True
        ).events
        == 0
    )
    _, crossed = quote_pair(bid=11.5, ask=11.6)

    def evaluate():
        return evaluate_position(
            store, key, underlying, crossed, now, config, Exchange(), verified=True
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: evaluate(), range(2)))
    assert sum(result.events for result in results) == 1
    assert len(store.rows("SELECT * FROM outbox")) == 1
    _, near = quote_pair(bid=11.4, ask=11.5)
    evaluate_position(store, key, underlying, near, now, config, Exchange(), verified=True)
    assert evaluate().events == 0
    _, recovered = quote_pair(bid=11.3, ask=11.4)
    evaluate_position(store, key, underlying, recovered, now, config, Exchange(), verified=True)
    assert evaluate().events == 1
    stale = evaluate_position(
        store,
        key,
        underlying,
        crossed,
        now + timedelta(minutes=3),
        config,
        Exchange(),
        verified=True,
    )
    assert stale.price_reason == "stale quote/trade" and stale.events == 0
    assert json.loads(store.document("monitor", key))["last_usable"] == now.isoformat()
    expire_events(store, now + timedelta(minutes=31))
    assert all(row["status"] == "expired" for row in store.rows("SELECT * FROM outbox"))
    changed = position.model_copy(update={"rules": Rules(technical_stop=101)})
    store.save_position(changed, now, position_id=key)
    _, losing = quote_pair(bid=7.9, ask=8.0)
    assert (
        evaluate_position(
            store, key, underlying, losing, now, config, Exchange(), verified=True
        ).events
        == 2
    )
    assert {row["rule"] for row in store.rows("SELECT rule FROM outbox WHERE version=2")} == {
        "premium_loss",
        "underlying_stop",
    }
    store.close()


async def test_dte_version_invalidation_and_outbox_transition_rollback(config: Config) -> None:
    now = datetime(2026, 11, 30, 18, tzinfo=UTC)
    store = Store(config.data_dir / "monitor.db")
    position = Position(
        symbol="SPY",
        contract="SPY261210C00100000",
        side="call",
        strike=100,
        expiry=date(2026, 12, 10),
        quantity=1,
        entry_cost=10,
    )
    key = store.save_position(position, now)
    provider = Tradier(config, store, clock=lambda: now)
    paused = Runtime(
        config,
        store,
        MarketWork(config, store, provider, Exchange()),
        Exchange(),
        clock=lambda: now,
    )
    await paused.step(now)
    assert not store.rows("SELECT * FROM rule_state")
    await paused.close()
    await provider.close()
    with store.transaction() as connection:
        connection.execute(
            "CREATE TRIGGER reject_event BEFORE INSERT ON outbox "
            "BEGIN SELECT RAISE(ABORT,'synthetic insertion failure'); END"
        )
    with pytest.raises(sqlite3.IntegrityError, match="synthetic"):
        evaluate_position(store, key, None, None, now, config, Exchange(), verified=False)
    assert not store.rows("SELECT * FROM rule_state") and not store.rows("SELECT * FROM outbox")
    with store.transaction() as connection:
        connection.execute("DROP TRIGGER reject_event")
    assert (
        evaluate_position(store, key, None, None, now, config, Exchange(), verified=False).events
        == 1
    )
    body = json.loads(store.rows("SELECT body FROM outbox")[0][0])
    assert "current condition" in body["text"] and "quantity" not in body["text"]
    assert (
        evaluate_position(store, key, None, None, now, config, Exchange(), verified=False).events
        == 0
    )
    store.save_position(position.model_copy(update={"entry_cost": 12}), now, position_id=key)
    assert store.rows("SELECT status FROM outbox")[0][0] == "cancelled"
    assert (
        evaluate_position(store, key, None, None, now, config, Exchange(), verified=False).events
        == 1
    )
    store.close_position(key, now)
    assert all(row["status"] == "cancelled" for row in store.rows("SELECT status FROM outbox"))
    store.close()


async def test_real_market_to_analysis_daily_archive_and_partial_scan(
    config: Config, quote_pair
) -> None:
    now = datetime(2026, 11, 30, 20, 45, tzinfo=UTC)
    configured = replace(config, tradier_key="synthetic-token")
    store = Store(config.data_dir / "monitor.db")
    store.put_document("watchlist", "current", ["SPY"])
    underlying, option = quote_pair(now=now)
    position = Position(
        symbol="SPY",
        contract=option.symbol,
        side="call",
        strike=98,
        expiry=date(2026, 12, 30),
        quantity=1,
        entry_cost=10,
    )
    key = store.save_position(position, now)
    store.put_document(
        "capability",
        "current",
        Capability(
            verified=True,
            checked_at=now,
            environment="production",
            rights_confirmed=True,
            configuration_identity=configuration_identity(configured),
            underlying_symbol="SPY",
            option_symbol=option.symbol,
            underlying_times=[],
            option_times=[],
            greek_time=None,
            reason=None,
        ).model_dump(mode="json"),
    )
    sessions = Exchange().expected_sessions(date(2026, 7, 1), date(2026, 11, 27))[-65:]

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/quotes"):
            symbols = request.url.params["symbols"].split(",")
            return httpx.Response(
                200,
                json={
                    "quotes": {
                        "quote": [
                            underlying.raw if symbol == "SPY" else option.raw for symbol in symbols
                        ]
                    }
                },
            )
        if request.url.path.endswith("/history"):
            return httpx.Response(
                200,
                json={
                    "history": {
                        "day": [
                            {
                                "date": day.isoformat(),
                                "high": 111,
                                "low": 108,
                                "close": 109,
                                "volume": 100,
                            }
                            for day in sessions
                        ]
                    }
                },
            )
        if request.url.path.endswith("/expirations"):
            return httpx.Response(200, json={"expirations": {"date": ["2026-12-18", "2026-12-30"]}})
        expiry = date.fromisoformat(request.url.params["expiration"])
        cutoff = Exchange().option_close("SPY", expiry, expiry=True)
        premium = price("call", 100, 98, years_remaining(now, cutoff), 0.3)
        raw = {
            **option.raw,
            "symbol": f"SPY{expiry:%y%m%d}C00098000",
            "expiration_date": expiry.isoformat(),
            "bid": premium - 0.02,
            "ask": premium + 0.02,
        }
        return httpx.Response(200, json={"options": {"option": raw}})

    provider = Tradier(configured, store, transport=httpx.MockTransport(respond), clock=lambda: now)
    work = MarketWork(configured, store, provider, Exchange())
    await work.poll_positions(now)
    analysis = json.loads(store.document("analysis", key))
    assert analysis["iv"] == pytest.approx(0.3) and len(analysis["scenarios"]) == 2
    await work.scan_symbol("SPY", now, daily=True)
    scan = json.loads(store.document("scan", "SPY"))
    assert not scan["eligible"] and "warming" in scan["context"]["reason"]
    assert datetime.fromisoformat(scan["valid_until"]) == now + timedelta(seconds=120)
    assert scan["inputs"] == work.scan_inputs("SPY")
    archive = store.rows("SELECT * FROM iv_observations")
    assert len(archive) == 1 and len(json.loads(archive[0]["constituents"])) == 2
    assert (
        "underlying" in archive[0]["constituents"] and "assumptions" in archive[0]["constituents"]
    )
    await provider.close()
    store.close()


class _StubWork:
    """Scan stub: one symbol fails upstream, another hangs past the job deadline."""

    def __init__(self, store: Store, fail: str, hang: str | None = None) -> None:
        self.store, self.fail, self.hang, self.scanned = store, fail, hang, []

    def watchlist(self) -> list[str]:
        return ["NVDA", "AMD", "CRWV", "SPY"]

    async def poll_positions(self, now: datetime) -> None:
        return None

    async def scan_symbol(self, symbol: str, now: datetime, *, daily: bool) -> None:
        if symbol == self.fail:
            raise MarketError("upstream_unavailable")
        if symbol == self.hang:
            await asyncio.sleep(3600)
        self.scanned.append(symbol)
        self.store.put_document("scan", symbol, {"at": now.isoformat(), "eligible": False})


async def test_manual_refresh_isolates_symbol_failures_and_explains_unreached(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime(2026, 12, 1, 18, tzinfo=UTC)
    store = Store(config.data_dir / "manual.db")
    work = _StubWork(store, fail="AMD")
    runtime = Runtime(config, store, work, Exchange(), clock=lambda: now)  # type: ignore[arg-type]
    store.put_document("requests", "refresh", {"at": now.isoformat(), "status": "pending"})
    await runtime.step(now)
    await runtime.wait_market()
    assert work.scanned == ["NVDA", "CRWV", "SPY"]
    assert json.loads(store.document("scan", "AMD"))["reason"] == "upstream_unavailable"
    job = store.rows("SELECT status, reason FROM jobs WHERE job='manual'")[0]
    assert (job["status"], job["reason"]) == ("failed", "upstream_unavailable")
    assert json.loads(store.document("requests", "refresh"))["status"] == "failed"

    store.put_document("scan", "SPY", {"at": "older", "eligible": False})
    with store.transaction() as connection:
        connection.execute("DELETE FROM documents WHERE kind='scan' AND key='CRWV'")
    work = _StubWork(store, fail="", hang="AMD")
    runtime = Runtime(config, store, work, Exchange(), clock=lambda: now)  # type: ignore[arg-type]
    real_timeout = asyncio.timeout
    monkeypatch.setattr(asyncio, "timeout", lambda _: real_timeout(0.05))
    later = (now + timedelta(minutes=1)).isoformat()
    store.put_document("requests", "refresh", {"at": later, "status": "pending"})
    await runtime.step(now)
    await runtime.wait_market()
    crwv = json.loads(store.document("scan", "CRWV"))["reason"]
    assert crwv == "not scanned: refresh deadline exceeded before this symbol"
    assert json.loads(store.document("scan", "SPY"))["at"] == "older"
    await runtime.close()
    store.close()


async def test_open_scan_jobs_need_capability_and_create_one_ticket_with_alert(
    config: Config, quote_pair
) -> None:
    from fastapi.encoders import jsonable_encoder

    from swings.calendar import Assumptions
    from swings.models import Strategy
    from swings.scanner import candidate_calls

    now = datetime(2026, 11, 30, 15, tzinfo=UTC)
    enabled = replace(config, polling_enabled=True, tradier_key="synthetic-token")
    store = Store(config.data_dir / "monitor.db")
    store.put_document("watchlist", "current", ["SPY"])
    stub = _StubWork(store, fail="AMD")
    stub.watchlist = lambda: ["SPY", "AMD"]  # type: ignore[method-assign]
    runtime = Runtime(enabled, store, stub, Exchange(), clock=lambda: now)  # type: ignore[arg-type]
    assert not any(job.startswith("open-scan:") for job in runtime.expected_jobs(now))
    underlying, option = quote_pair(now=now)
    store.put_document(
        "capability",
        "current",
        Capability(
            verified=True,
            checked_at=now,
            environment="production",
            rights_confirmed=True,
            configuration_identity=configuration_identity(enabled),
            underlying_symbol="SPY",
            option_symbol=option.symbol,
            underlying_times=[],
            option_times=[],
            greek_time=None,
            reason=None,
        ).model_dump(mode="json"),
    )
    jobs = runtime.expected_jobs(now)
    assert {"open-scan:SPY", "open-scan:AMD"} <= set(jobs)
    assert not any(job.startswith("scan:") for job in jobs)
    assert not any(
        job.startswith("open-scan:")
        for job in runtime.expected_jobs(datetime(2026, 11, 30, 14, 35, tzinfo=UTC))
    )
    for _ in range(4):
        await runtime.step(now)
        await runtime.wait_market()
    assert "SPY" in stub.scanned
    statuses = {row["job"]: row["status"] for row in store.rows("SELECT job,status FROM jobs")}
    assert statuses["open-scan:SPY"] == "complete" and statuses["open-scan:AMD"] == "failed"
    await runtime.close()

    provider = Tradier(enabled, store, clock=lambda: now)
    work = MarketWork(enabled, store, provider, Exchange())
    candidates, rejected = candidate_calls(
        underlying, [option], now, Assumptions(checked_at=now), Strategy(), Exchange()
    )
    assert candidates, rejected
    scan = jsonable_encoder(
        {
            "spot": 100.0,
            "drawdown": -0.08,
            "signals": {"hvn": 108.0, "poc": 106.0, "technical_stop": 93.5},
            "candidates": [candidates[0]],
        }
    )
    ticket = work.create_ticket("SPY", scan, now)
    assert ticket is not None and work.create_ticket("SPY", scan, now) is None
    body = json.loads(store.ticket(ticket)["body"])
    assert body["shelf"] == 108.0 and body["greeks"]["delta"] > 0 and len(body["scenarios"]) == 3
    events = store.rows("SELECT * FROM outbox WHERE ticket_id=?", (ticket,))
    assert len(events) == 1 and events[0]["rule"] == "entry_ready"
    assert events[0]["expires_at"] == store.ticket(ticket)["expires_at"]
    await provider.close()
    store.close()
