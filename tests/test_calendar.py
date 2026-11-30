"""Frozen clocks cover real calendar and evidence boundaries without sleeping."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest

from swings.calendar import (
    CalendarUnavailable,
    Capability,
    Earnings,
    Exchange,
    capability_valid,
    configuration_identity,
    diagnose_capability,
    quote_gate,
)
from swings.config import Config
from swings.market import Tradier, normalize_quote
from swings.state import Store


def test_holidays_dst_early_close_and_horizons() -> None:
    exchange = Exchange()
    assert exchange.session(date(2026, 11, 26)) is None
    early = exchange.session(date(2026, 11, 27))
    assert early is not None
    assert early.closes == datetime(2026, 11, 27, 18, tzinfo=UTC)
    assert early.scan_at.minute == 45 and early.scan_at.hour == 17
    before = exchange.session(date(2026, 10, 30))
    after = exchange.session(date(2026, 11, 2))
    assert before and after and before.opens.hour == 13 and after.opens.hour == 14
    now = datetime(2026, 11, 25, 18, tzinfo=UTC)
    assert exchange.projection(now).date() == date(2026, 11, 30)
    assert exchange.projection(now, trading_sessions=True).date() == date(2026, 12, 3)
    with pytest.raises(CalendarUnavailable):
        exchange.session(date(2050, 1, 1))


@pytest.mark.parametrize("symbol,regular_hour,expiry_hour", [("SPY", 21, 21), ("AAPL", 21, 21)])
def test_verified_expiry_cutoffs(symbol: str, regular_hour: int, expiry_hour: int) -> None:
    exchange = Exchange()
    regular = exchange.option_close(symbol, date(2026, 12, 18))
    expiry = exchange.option_close(symbol, date(2026, 12, 18), expiry=True)
    assert regular.hour == regular_hour and expiry.hour == expiry_hour
    assert expiry.minute == 15
    assert regular.minute == (15 if symbol == "SPY" else 0)
    assert exchange.option_close(symbol, date(2026, 11, 27), expiry=True).hour == 18
    assert exchange.option_close(symbol, date(2026, 11, 27), expiry=True).minute == 15
    assert not exchange.is_open(datetime(2026, 12, 18, 21, 5, tzinfo=UTC), "AAPL")
    assert exchange.is_open(datetime(2026, 12, 18, 21, 5, tzinfo=UTC), "SPY")
    for unsupported in ("XYZ", "SPX"):
        with pytest.raises(CalendarUnavailable):
            exchange.option_close(unsupported, date(2026, 12, 18), expiry=True)


@pytest.mark.parametrize(
    "offset,expected", [(0, None), (-60, None), (-61, "skew"), (-121, "stale"), (6, "future")]
)
async def test_freshness_capability_and_identity(
    config: Config, offset: int, expected: str | None
) -> None:
    now = datetime(2026, 11, 30, 18, tzinfo=UTC)
    base = {
        "symbol": "SPY",
        "bid": 100,
        "ask": 100.1,
        "last": 100,
        "bid_date": now.timestamp() * 1000,
        "ask_date": now.timestamp() * 1000,
        "trade_date": now.timestamp() * 1000,
    }
    underlying = normalize_quote(base, config, now)
    option = normalize_quote(
        {
            **base,
            "symbol": "SPY261218C00100000",
            "underlying": "SPY",
            "root_symbol": "SPY",
            "contract_size": 100,
            "option_type": "call",
            "strike": 100,
            "expiration_date": "2026-12-18",
            "bid_date": (now + timedelta(seconds=offset)).timestamp() * 1000,
        },
        config,
        now,
    )
    reason = quote_gate(underlying, option, now)
    assert reason is None if expected is None else expected in (reason or "")
    store = Store(config.data_dir / "capability.db")
    assert not capability_valid(store, config)
    receipt = Capability(
        verified=True,
        checked_at=now,
        environment="production",
        rights_confirmed=True,
        configuration_identity=configuration_identity(config),
        underlying_symbol="SPY",
        option_symbol=option.symbol,
        underlying_times=[],
        option_times=[],
        greek_time=None,
        reason=None,
    )
    store.put_document("capability", "current", receipt.model_dump(mode="json"))
    assert capability_valid(store, config)
    assert not capability_valid(store, replace(config, tradier_key="rotated-synthetic-key"))
    assert not capability_valid(
        store, replace(config, tradier_origin="https://sandbox.tradier.com/v1")
    )
    if offset == 0:

        def respond(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/quotes"):
                return httpx.Response(200, json={"quotes": {"quote": base}})
            if request.url.path.endswith("/expirations"):
                return httpx.Response(200, json={"expirations": {"date": "2026-12-18"}})
            return httpx.Response(200, json={"options": {"option": option.raw}})

        provider = Tradier(
            replace(config, tradier_key="synthetic-key"),
            store,
            transport=httpx.MockTransport(respond),
            clock=lambda: now,
        )
        with pytest.raises(ValueError, match="rights"):
            await diagnose_capability(provider, Exchange(), symbol="SPY", rights_confirmed=False)
        accepted = await diagnose_capability(
            provider, Exchange(), symbol="SPY", rights_confirmed=True
        )
        assert accepted.verified and capability_valid(store, provider.config)
        await provider.close()
    store.close()


@pytest.mark.parametrize(
    "state,expected",
    [("unknown", True), ("known_none", False), ("event", True), ("not_applicable", False)],
)
def test_dated_earnings_and_saved_override(state: str, expected: bool) -> None:
    now = datetime(2026, 11, 30, 18, tzinfo=UTC)
    earnings = Earnings.model_validate(
        {
            "state": state,
            "source": "synthetic dated metadata",
            "checked_at": now,
            "valid_until": now + timedelta(days=7),
            "event_at": now + timedelta(days=7),
            "known_none_until": now + timedelta(days=7),
        }
    )
    assert bool(earnings.exclusion("SPY", now)) == expected
    assert earnings.exclusion("SPY", now + timedelta(days=8))
    assert earnings.model_copy(update={"override": True}).exclusion("SPY", now) is None
    if state == "not_applicable":
        assert earnings.exclusion("AAPL", now)
