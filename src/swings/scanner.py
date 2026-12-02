"""Pure historical transformations and transparent, versioned IV context."""

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from typing import Any, Literal

import numpy as np
from dateutil.relativedelta import relativedelta

from swings.calendar import (
    NEW_YORK,
    Assumptions,
    CalendarUnavailable,
    Earnings,
    Exchange,
    quote_gate,
)
from swings.market import Quote, number
from swings.models import Strategy
from swings.pricing import greeks, implied_volatility, years_remaining
from swings.signals import (
    flush_low,
    half_life,
    iv_dislocation,
    sigma_washout_threshold,
    sma_zscore,
    technical_stop,
    volume_profile,
)
from swings.state import Store, encode

IV_METHOD = "tradier-production-bsm-atm-call-30-calendar-day-v1"


@dataclass(frozen=True)
class Bar:
    """A completed daily price bar, with adjustment provenance owned by its source."""

    day: date
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True)
class History:
    """Validated bars or explicit data-integrity reasons; never total-return claims."""

    bars: tuple[Bar, ...]
    adjustment: str
    rejection: str | None = None


def normalize_history(
    rows: list[dict[str, Any]], completed_before: date, *, inconsistent: bool = False
) -> History:
    """Validate actual bars, excluding the current incomplete session."""
    adjustment = "Tradier daily OHLCV; adjustment basis unverified; price-return research"
    if inconsistent:
        return History((), adjustment, "known corporate-action/adjustment inconsistency")
    bars = []
    seen = set()
    for row in rows:
        try:
            day = date.fromisoformat(str(row.get("date")))
        except ValueError:
            return History((), adjustment, "invalid history date")
        if day >= completed_before:
            continue
        high, low, close, volume = (
            number(row.get(name)) for name in ("high", "low", "close", "volume")
        )
        if (
            high is None
            or low is None
            or close is None
            or volume is None
            or low <= 0
            or not low <= close <= high
            or volume < 0
            or day in seen
        ):
            return History((), adjustment, "invalid/duplicate OHLCV bar")
        bars.append(Bar(day, high, low, close, volume))
        seen.add(day)
    ordered = tuple(sorted(bars, key=lambda bar: bar.day))
    if ordered:
        expected = Exchange().expected_sessions(
            ordered[0].day, completed_before - timedelta(days=1)
        )
        if [bar.day for bar in ordered] != expected:
            return History((), adjustment, "missing or non-session daily bars; history unavailable")
    return History(ordered, adjustment)


def realized_volatility(history: History, window: int) -> tuple[float | None, str | None]:
    """Annualize sample standard deviation of completed-session log returns by sqrt(252)."""
    if history.rejection:
        return None, history.rejection
    if window not in {20, 60}:
        raise ValueError("Realized-volatility window must be 20 or 60 sessions")
    if len(history.bars) < window + 1:
        return None, f"need {window + 1} completed closes"
    closes = np.array([bar.close for bar in history.bars[-window - 1 :]], dtype=float)
    returns = np.diff(np.log(closes))
    return float(np.std(returns, ddof=1) * np.sqrt(252)), None


@dataclass(frozen=True)
class Shelves:
    """Approximate daily typical-price volume peaks, not true traded volume-at-price."""

    levels: tuple[float, ...]
    reason: str | None
    method: str = "60 completed sessions; 40 equal bins; volume at (high+low+close)/3"


def volume_shelves(history: History, spot: float) -> Shelves:
    """Find deterministic local peaks 8%-15% above spot, allowing no shelf."""
    if not math.isfinite(spot) or spot <= 0:
        raise ValueError("Shelf spot must be finite and positive")
    if history.rejection or len(history.bars) < 60:
        return Shelves((), history.rejection or "need 60 completed daily sessions")
    bars = history.bars[-60:]
    typical = np.array([(bar.high + bar.low + bar.close) / 3 for bar in bars])
    if float(np.max(typical)) == float(np.min(typical)):
        return Shelves((), "constant price range; no qualifying shelf")
    weights, edges = np.histogram(typical, bins=40, weights=[bar.volume for bar in bars])
    centers = (edges[:-1] + edges[1:]) / 2
    peaks = [
        (float(weights[index]), float(level))
        for index, level in enumerate(centers)
        if spot * 1.08 <= level <= spot * 1.15
        and weights[index] > 0
        and (index == 0 or weights[index] > weights[index - 1])
        and (index == len(weights) - 1 or weights[index] >= weights[index + 1])
    ]
    ordered = tuple(level for _, level in sorted(peaks, key=lambda item: (-item[0], item[1]))[:3])
    return Shelves(ordered, None if ordered else "no qualifying shelf")


@dataclass(frozen=True)
class TenorIV:
    """An already validated local-model call IV plus faithful source constituents."""

    expiry: datetime
    strike: float
    contract: str
    iv: float
    sources: dict[str, Any]


@dataclass(frozen=True)
class DailyIV:
    """A comparable ATM constant-maturity point or a missing-tenor explanation."""

    iv: float | None
    constituents: tuple[TenorIV, ...]
    reason: str | None
    method: str = IV_METHOD


def constant_maturity(points: list[TenorIV], spot: float, now: datetime) -> DailyIV:
    """Select nearest ATM at each tenor, then interpolate total variance without extrapolation."""
    if now.tzinfo is None or not math.isfinite(spot) or spot <= 0:
        raise ValueError("Constant-maturity IV needs aware time and positive finite spot")
    by_expiry: dict[datetime, TenorIV] = {}
    for point in points:
        if point.expiry.tzinfo is None:
            raise ValueError("Tenor expiry must be timezone aware")
        if (
            not math.isfinite(point.iv)
            or point.iv <= 0
            or not math.isfinite(point.strike)
            or point.strike <= 0
            or point.expiry <= now
        ):
            continue
        old = by_expiry.get(point.expiry)
        if old is None or (abs(point.strike - spot), point.contract) < (
            abs(old.strike - spot),
            old.contract,
        ):
            by_expiry[point.expiry] = point
    target = 30 * 86400
    tenors = sorted(((point.expiry - now).total_seconds(), point) for point in by_expiry.values())
    exact = [point for seconds, point in tenors if abs(seconds - target) < 1e-6]
    if exact:
        return DailyIV(exact[0].iv, (exact[0],), None)
    lower = [(seconds, point) for seconds, point in tenors if seconds < target]
    upper = [(seconds, point) for seconds, point in tenors if seconds > target]
    if not lower or not upper:
        return DailyIV(None, (), "no valid maturities bracketing 30 calendar days")
    t1, first = lower[-1]
    t2, second = upper[0]
    weight = (target - t1) / (t2 - t1)
    variance_time = (1 - weight) * first.iv**2 * t1 + weight * second.iv**2 * t2
    return DailyIV(math.sqrt(variance_time / target), (first, second), None)


def save_daily_iv(store: Store, symbol: str, daily: DailyIV, now: datetime) -> bool:
    """Persist one point and faithful selected sources per method/session, never fake a backfill."""
    if daily.iv is None:
        return False
    sources = [
        {
            "contract": point.contract,
            "expiry": point.expiry.isoformat(),
            "strike": point.strike,
            "iv": point.iv,
            "sources": point.sources,
        }
        for point in daily.constituents
    ]
    with store.transaction() as connection:
        result = connection.execute(
            "INSERT OR IGNORE INTO iv_observations VALUES(?,?,?,?,?,?)",
            (
                symbol,
                daily.method,
                now.date().isoformat(),
                now.isoformat(),
                daily.iv,
                encode(sources).decode(),
            ),
        )
        if result.rowcount:
            connection.execute(
                "INSERT OR IGNORE INTO documents VALUES('coverage',?,?)",
                (symbol + ":" + daily.method, encode({"start": now.date().isoformat()}).decode()),
            )
        return bool(result.rowcount)


@dataclass(frozen=True)
class IVObservation:
    """A daily point is comparable only within exactly the same method/environment."""

    session: date
    iv: float
    method: str = IV_METHOD


@dataclass(frozen=True)
class IVContext:
    """Six-calendar-month custom rank/percentile plus independently visible coverage."""

    rank: float | None
    percentile: float | None
    count: int
    expected: int
    missing: int
    coverage_start: date | None
    ready_estimate: date | None
    reason: str | None


def iv_context(
    observations: list[IVObservation],
    current: float | None,
    now: datetime,
    exchange: Exchange,
    *,
    method: str = IV_METHOD,
    coverage_start: date | None = None,
) -> IVContext:
    """Require six elapsed calendar months, first-session coverage, 100 points and >=90%."""
    if current is None or not math.isfinite(current) or current <= 0:
        return IVContext(
            None, None, 0, 0, 0, coverage_start, None, "current comparable IV unavailable"
        )
    valid = {
        point.session: point.iv
        for point in observations
        if point.method == method
        and math.isfinite(point.iv)
        and point.iv > 0
        and point.session < now.date()
    }
    start = coverage_start or min(valid, default=None)
    estimate = start + relativedelta(months=6) if start else None
    window_start = now.date() - relativedelta(months=6)
    expected = exchange.expected_sessions(window_start, now.date() - timedelta(days=1))
    values = [valid[session] for session in expected if session in valid]
    missing = len(expected) - len(values)
    reason = None
    if estimate is None or now.date() < estimate:
        reason = "warming up: six calendar months have not elapsed"
    elif not expected or expected[0] not in valid:
        reason = "insufficient coverage: first eligible session missing"
    elif len(values) < 100 or len(values) / len(expected) < 0.9:
        reason = "insufficient coverage: need 100 observations and 90% of expected sessions"
    if reason:
        return IVContext(None, None, len(values), len(expected), missing, start, estimate, reason)
    low, high = min([current, *values]), max([current, *values])
    percentile = 100 * sum(value < current for value in values) / len(values)
    if low == high:
        return IVContext(
            None,
            percentile,
            len(values),
            len(expected),
            missing,
            start,
            estimate,
            "constant IV range; rank unavailable",
        )
    return IVContext(
        100 * (current - low) / (high - low),
        percentile,
        len(values),
        len(expected),
        missing,
        start,
        estimate,
        None,
    )


@dataclass(frozen=True)
class Candidate:
    """A model-qualified research candidate, never an executable order or allocation."""

    contract: str
    expiry: date
    strike: float
    bid: float
    ask: float
    entry_midpoint: float
    indicative_entry: float
    target_15: float
    target_25: float
    delta: float
    iv: float
    spread: float
    order_ready: bool
    increment_reason: str
    as_of: datetime


@dataclass(frozen=True)
class CandidateCheck:
    """Explicit contract-level exclusion rather than forced strike selection."""

    contract: str
    reason: str


def _tick(value: float, increment: float | None, *, upward: bool = False) -> float:
    if increment is None:
        return value
    if not math.isfinite(increment) or increment <= 0 or increment > 1:
        raise ValueError("Verified price increment must be finite, positive and at most one dollar")
    step = Decimal(str(increment))
    rounded = (Decimal(str(value)) / step).to_integral_value(
        rounding=ROUND_CEILING if upward else ROUND_HALF_UP
    )
    return float(rounded * step)


def candidate_calls(
    underlying: Quote,
    options: list[Quote],
    now: datetime,
    assumptions: Assumptions,
    strategy: Strategy,
    exchange: Exchange,
    *,
    price_increment: float | None = None,
) -> tuple[list[Candidate], list[CandidateCheck]]:
    """Apply exact DTE/delta/spread/identity/timestamp conditions and deterministic ranking."""
    matches, rejected = [], []
    spot = underlying.last
    for option in options:
        reason = quote_gate(underlying, option, now)
        if option.side != "call":
            reason = "only standard calls are scanner candidates"
        if spot is None or spot <= 0:
            reason = "underlying trade unavailable"
        expiry = option.expiry
        strike = option.strike
        if expiry is None or strike is None:
            reason = "contract expiry/strike metadata unavailable"
        if reason is not None:
            rejected.append(CandidateCheck(option.symbol, reason))
            continue
        assert expiry is not None and strike is not None and spot is not None
        dte = (expiry - now.astimezone(NEW_YORK).date()).days
        if not strategy.min_dte <= dte <= strategy.max_dte:
            rejected.append(CandidateCheck(option.symbol, "outside configured calendar-DTE band"))
            continue
        try:
            cutoff = exchange.option_close(underlying.symbol, expiry, expiry=True)
        except CalendarUnavailable as error:
            rejected.append(CandidateCheck(option.symbol, str(error)))
            continue
        assert option.bid is not None and option.ask is not None and option.midpoint is not None
        spread = (option.ask - option.bid) / option.midpoint
        if spread >= strategy.max_spread:
            rejected.append(
                CandidateCheck(option.symbol, "spread is not strictly below configured limit")
            )
            continue
        years = years_remaining(now, cutoff)
        iv = implied_volatility(
            "call",
            option.midpoint,
            spot,
            strike,
            years,
            assumptions.rate,
            assumptions.dividend_yield,
        )
        if iv.value is None:
            rejected.append(CandidateCheck(option.symbol, iv.reason or "IV unavailable"))
            continue
        model = greeks(
            "call", spot, strike, years, iv.value, assumptions.rate, assumptions.dividend_yield
        )
        if model is None or not strategy.min_delta <= model.delta <= strategy.max_delta:
            rejected.append(
                CandidateCheck(option.symbol, "outside configured local-model delta band")
            )
            continue
        matches.append(
            Candidate(
                option.symbol,
                expiry,
                strike,
                option.bid,
                option.ask,
                option.midpoint,
                _tick(option.midpoint, price_increment),
                _tick(option.midpoint * 1.15, price_increment, upward=True),
                _tick(option.midpoint * 1.25, price_increment, upward=True),
                model.delta,
                iv.value,
                spread,
                price_increment is not None,
                "verified increment applied; still not an order"
                if price_increment is not None
                else "price increment unknown; not order-ready",
                min(stamp for stamp in (option.bid_at, option.ask_at) if stamp is not None),
            )
        )
    matches.sort(
        key=lambda item: (abs(item.delta - strategy.preferred_delta), item.spread, item.contract)
    )
    return matches[:10], rejected


@dataclass(frozen=True)
class FilterResult:
    """Pass/fail/unavailable are distinct, including while historical coverage warms."""

    name: str
    status: Literal["pass", "fail", "unavailable"]
    reason: str


@dataclass(frozen=True)
class Signals:
    """Mean-reversion context recorded with every scan; unavailable values carry reasons."""

    zscore: float | None
    sigma_threshold: float | None
    half_life: float | None
    half_life_ok: bool | None
    poc: float | None
    hvn: float | None
    flush_low: float | None
    technical_stop: float | None
    rv20: float | None
    iv_dislocation: float | None
    reasons: dict[str, str]


def mean_reversion(
    history: History, spot: float | None, current_iv: float | None, strategy: Strategy
) -> Signals:
    """Compute the pure signal set from validated completed bars and current comparable IV."""
    bars = () if history.rejection else history.bars
    reasons: dict[str, str] = {}
    if history.rejection:
        reasons["history"] = history.rejection
    price = spot if spot is not None and spot > 0 else math.nan
    zscore = sma_zscore(bars, price)
    threshold = sigma_washout_threshold(bars, strategy.washout_sigma or 0)
    life = half_life(bars)
    profile = volume_profile(bars, price)
    low = flush_low(bars)
    rv20, rv20_reason = realized_volatility(history, 20)
    dislocation = iv_dislocation(current_iv, rv20)
    for name, reason in (
        ("zscore", zscore.reason),
        ("sigma_threshold", threshold.reason),
        ("half_life", life.reason),
        ("profile", profile.reason),
        ("flush_low", low.reason),
        ("rv20", rv20_reason),
        ("iv_dislocation", dislocation.reason),
    ):
        if reason:
            reasons[name] = reason
    if strategy.washout_sigma is None:
        reasons["sigma_threshold"] = "volatility-scaled washout disabled"
    return Signals(
        zscore.value,
        threshold.value if strategy.washout_sigma is not None else None,
        life.value,
        None if life.value is None else life.value <= strategy.max_half_life,
        profile.poc,
        profile.hvn,
        low.value,
        technical_stop(low.value),
        rv20,
        dislocation.value,
        reasons,
    )


@dataclass(frozen=True)
class Scan:
    """Explain every prerequisite even when another filter already excludes the symbol."""

    symbol: str
    at: datetime
    filters: tuple[FilterResult, ...]
    candidates: tuple[Candidate, ...]
    rejections: tuple[CandidateCheck, ...]
    eligible: bool
    drawdown: float | None
    reference_day: date | None
    signals: Signals | None = None


def _either(*statuses: str) -> Literal["pass", "fail", "unavailable"]:
    if "pass" in statuses:
        return "pass"
    return "fail" if "fail" in statuses else "unavailable"


def screen(
    underlying: Quote,
    options: list[Quote],
    history: History,
    context: IVContext,
    earnings: Earnings | None,
    now: datetime,
    assumptions: Assumptions,
    strategy: Strategy,
    exchange: Exchange,
    *,
    production_capability: bool,
    price_increment: float | None = None,
    current_iv: float | None = None,
) -> Scan:
    """Explain washout/IV/earnings/session filters before any eligible candidate claim.

    Washout passes on the fixed threshold or the volatility-scaled threshold; the IV filter
    passes on custom rank or on IV30 minus RV20 premium. Disabled alternatives never pass.
    """
    previous = exchange.expected_sessions(
        now.date() - timedelta(days=14), now.astimezone(NEW_YORK).date() - timedelta(days=1)
    )
    reference_day = previous[-2] if len(previous) >= 2 else None
    reference = next((bar.close for bar in history.bars if bar.day == reference_day), None)
    spot = underlying.last
    drawdown = spot / reference - 1 if spot is not None and spot > 0 and reference else None
    signals = mean_reversion(history, spot, current_iv, strategy)
    filters = []
    if history.rejection or drawdown is None:
        filters.append(
            FilterResult(
                "two-session washout",
                "unavailable",
                history.rejection or "two-session reference unavailable",
            )
        )
    else:
        fixed = "pass" if drawdown <= strategy.washout + 1e-12 else "fail"
        reason = f"{drawdown:.2%} versus {reference_day}; threshold {strategy.washout:.2%}"
        if signals.sigma_threshold is not None:
            scaled = "pass" if drawdown <= signals.sigma_threshold + 1e-12 else "fail"
            reason += f"; or volatility-scaled {signals.sigma_threshold:.2%}"
        else:
            scaled = "unavailable"
            reason += f"; volatility-scaled {signals.reasons['sigma_threshold']}"
        filters.append(FilterResult("two-session washout", _either(fixed, scaled), reason))
    rank_status = (
        "unavailable"
        if context.rank is None
        else ("pass" if context.rank + 1e-10 >= strategy.iv_rank else "fail")
    )
    rank_reason = context.reason or f"rank {context.rank:.2f}; threshold {strategy.iv_rank:.2f}"
    if strategy.iv_premium is None:
        premium_status, premium_reason = "unavailable", "IV premium alternative disabled"
    elif signals.iv_dislocation is None:
        premium_status = "unavailable"
        premium_reason = f"IV premium {signals.reasons['iv_dislocation']}"
    else:
        premium_status = "pass" if signals.iv_dislocation + 1e-12 >= strategy.iv_premium else "fail"
        premium_reason = (
            f"IV30 - RV20 {signals.iv_dislocation:.4f}; threshold {strategy.iv_premium:.4f}"
        )
    filters.append(
        FilterResult(
            "custom six-month IV rank",
            _either(rank_status, premium_status),
            f"{rank_reason}; or {premium_reason}",
        )
    )
    exclusion = earnings.exclusion(underlying.symbol, now) if earnings else "earnings unknown"
    filters.append(
        FilterResult(
            "earnings",
            "fail" if exclusion else "pass",
            exclusion
            or ("saved explicit override" if earnings and earnings.override else "dated knowledge"),
        )
    )
    try:
        opened = exchange.is_open(now, underlying.symbol)
        session_reason = "supported regular session" if opened else "regular session closed"
    except CalendarUnavailable as error:
        opened, session_reason = False, str(error)
    source_ok = production_capability and underlying.environment == "production" and opened
    filters.append(
        FilterResult(
            "session and production capability",
            "pass" if source_ok else "unavailable",
            session_reason if production_capability else "production-data capability unverified",
        )
    )
    candidates, rejected = candidate_calls(
        underlying, options, now, assumptions, strategy, exchange, price_increment=price_increment
    )
    return Scan(
        underlying.symbol,
        now,
        tuple(filters),
        tuple(candidates),
        tuple(rejected),
        bool(candidates) and all(item.status == "pass" for item in filters),
        drawdown,
        reference_day,
        signals,
    )
