"""Real deterministic transformations, history coverage and scanner rule semantics."""

import math
from datetime import UTC, date, datetime, timedelta

import pytest

from swings.calendar import Assumptions, Earnings, Exchange
from swings.config import Config
from swings.models import Strategy
from swings.scanner import (
    IVContext,
    IVObservation,
    TenorIV,
    candidate_calls,
    constant_maturity,
    iv_context,
    normalize_history,
    realized_volatility,
    save_daily_iv,
    screen,
    volume_shelves,
)
from swings.state import Store


def test_completed_history_rv_and_approximate_shelves() -> None:
    sessions = Exchange().expected_sessions(date(2026, 7, 1), date(2026, 11, 30))[-65:]
    rows = [
        {
            "date": sessions[index].isoformat(),
            "high": 110 + index / 100,
            "low": 108 + index / 100,
            "close": 109 + index / 100,
            "volume": 100 if index < 30 else 1000,
        }
        for index in range(65)
    ]
    history = normalize_history(rows, sessions[-1])
    assert len(history.bars) == 64 and "unverified" in history.adjustment
    value, reason = realized_volatility(history, 60)
    closes = [bar.close for bar in history.bars[-61:]]
    returns = [math.log(b / a) for a, b in zip(closes, closes[1:], strict=False)]
    mean = sum(returns) / len(returns)
    expected = math.sqrt(sum((value - mean) ** 2 for value in returns) / 59) * math.sqrt(252)
    assert reason is None and value == pytest.approx(expected, abs=1e-12)
    assert volume_shelves(history, 100).levels
    assert not volume_shelves(history, 200).levels
    rejected = normalize_history(rows, sessions[-1], inconsistent=True)
    assert realized_volatility(rejected, 20)[0] is None
    assert not volume_shelves(rejected, 100).levels


def test_atm_variance_time_interpolation_and_no_extrapolation(config: Config) -> None:
    now = datetime(2026, 11, 30, 20, 45, tzinfo=UTC)
    first = TenorIV(now + timedelta(days=20), 100, "near", 0.2, {})
    second = TenorIV(now + timedelta(days=40), 100, "far", 0.4, {})
    wrong_atm = TenorIV(first.expiry, 150, "not-atm", 0.9, {})
    result = constant_maturity([wrong_atm, second, first], 101, now)
    assert result.iv == pytest.approx(math.sqrt((0.5 * 0.2**2 * 20 + 0.5 * 0.4**2 * 40) / 30))
    assert result.constituents == (first, second)
    store = Store(config.data_dir / "history.db")
    assert save_daily_iv(store, "SPY", result, now)
    assert not save_daily_iv(store, "SPY", result, now)
    assert len(store.rows("SELECT * FROM iv_observations")) == 1
    store.close()
    assert constant_maturity([second], 101, now).iv is None
    exact = TenorIV(now + timedelta(days=30), 100, "exact", 0.3, {})
    assert constant_maturity([first, exact, second], 100, now).iv == 0.3


def test_six_month_rank_percentile_and_coverage_boundaries() -> None:
    exchange = Exchange()
    now = datetime(2026, 11, 30, 20, 45, tzinfo=UTC)
    sessions = exchange.expected_sessions(date(2026, 5, 29), date(2026, 11, 27))
    observations = [
        IVObservation(day, 0.2 if index < 5 else 0.4) for index, day in enumerate(sessions)
    ]
    ready = iv_context(observations, 0.36, now, exchange)
    assert ready.reason is None and ready.rank == pytest.approx(80)
    assert ready.percentile != pytest.approx(80)
    assert ready.missing == 0
    for altered in (
        observations[1:],
        observations[::2],
        [IVObservation(point.session, point.iv, "different-method") for point in observations],
    ):
        assert iv_context(altered, 0.36, now, exchange).rank is None
    constant = [IVObservation(day, 0.3) for day in sessions]
    assert iv_context(constant, 0.3, now, exchange).reason == "constant IV range; rank unavailable"
    assert "warming" in (iv_context(observations[-10:], 0.3, now, exchange).reason or "")


@pytest.mark.parametrize(
    "drawdown,rank,passes", [(-0.07, 80, True), (-0.069, 80, False), (-0.07, 79.9, False)]
)
def test_scanner_two_session_reference_earnings_and_partial_results(
    quote_pair, drawdown: float, rank: float, passes: bool
) -> None:
    now = datetime(2026, 11, 30, 18, tzinfo=UTC)
    underlying, option = quote_pair()
    reference = 100 / (1 + drawdown)
    rows = [
        {"date": day, "high": close + 1, "low": close - 1, "close": close, "volume": 100}
        for day, close in (("2026-11-24", 100), ("2026-11-25", reference), ("2026-11-27", 110))
    ]
    history = normalize_history(rows, now.date())
    context = IVContext(rank, 50, 125, 125, 0, date(2026, 5, 1), date(2026, 11, 1), None)
    earnings = Earnings(
        state="known_none",
        source="synthetic",
        checked_at=now,
        valid_until=now + timedelta(days=7),
        known_none_until=now + timedelta(days=7),
    )
    args = (
        underlying,
        [option],
        history,
        context,
        earnings,
        now,
        Assumptions(checked_at=now),
        Strategy(),
        Exchange(),
    )
    result = screen(*args, production_capability=True)
    assert result.reference_day == date(2026, 11, 25)
    assert result.eligible is passes and result.drawdown == pytest.approx(drawdown)
    unknown_args = (*args[:4], None, *args[5:])
    assert not screen(*unknown_args, production_capability=True).eligible
    override = earnings.model_copy(update={"state": "unknown", "override": True})
    overridden_args = (*args[:4], override, *args[5:])
    assert screen(*overridden_args, production_capability=True).eligible is passes
    assert not screen(*args, production_capability=False).eligible


@pytest.mark.parametrize(
    "changes,reason",
    [
        ({"bid": 9.75, "ask": 10.25}, "spread"),
        ({"contract_size": 10}, "identity"),
        ({"bid": 0}, "zero"),
        ({"trade_date": 0}, "timestamp"),
    ],
)
def test_candidate_ranking_boundaries_and_no_forced_match(quote_pair, changes, reason) -> None:
    now = datetime(2026, 11, 30, 18, tzinfo=UTC)
    underlying, option = quote_pair()
    matches, rejected = candidate_calls(
        underlying,
        [option],
        now,
        Assumptions(checked_at=now),
        Strategy(),
        Exchange(),
    )
    assert len(matches) == 1 and not rejected
    assert not matches[0].order_ready and "not order-ready" in matches[0].increment_reason
    assert matches[0].target_15 == pytest.approx(option.midpoint * 1.15)
    assert 0.58 <= matches[0].delta <= 0.68
    _, invalid = quote_pair(**changes)
    no_matches, rejected = candidate_calls(
        underlying, [invalid], now, Assumptions(checked_at=now), Strategy(), Exchange()
    )
    assert not no_matches and reason in rejected[0].reason
    ticked, _ = candidate_calls(
        underlying,
        [option],
        now,
        Assumptions(checked_at=now),
        Strategy(),
        Exchange(),
        price_increment=0.05,
    )
    assert ticked[0].order_ready
    assert ticked[0].target_15 >= matches[0].target_15
