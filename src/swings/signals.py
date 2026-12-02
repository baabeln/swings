"""Pure mean-reversion signals over validated completed daily bars; no I/O."""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

import numpy as np

PROFILE_METHOD = "60 completed sessions; 35 equal bins; volume at (high+low+close)/3"


class BarLike(Protocol):
    """The completed-bar fields the signal math reads."""

    @property
    def high(self) -> float: ...

    @property
    def low(self) -> float: ...

    @property
    def close(self) -> float: ...

    @property
    def volume(self) -> float: ...


@dataclass(frozen=True)
class Measure:
    """A computed value or the explicit reason it is unavailable."""

    value: float | None
    reason: str | None = None


def _closes(bars: Sequence[BarLike]) -> np.ndarray:
    return np.array([bar.close for bar in bars], dtype=float)


def daily_volatility(bars: Sequence[BarLike], window: int = 20) -> Measure:
    """Sample standard deviation of the last `window` completed-session log returns."""
    if len(bars) < window + 1:
        return Measure(None, f"need {window + 1} completed closes")
    returns = np.diff(np.log(_closes(bars[-window - 1 :])))
    return Measure(float(np.std(returns, ddof=1)))


def sma_zscore(bars: Sequence[BarLike], spot: float, window: int = 20) -> Measure:
    """(spot - SMA_window) / (sigma_daily * spot), a dimensionless stretch in daily sigmas."""
    if not math.isfinite(spot) or spot <= 0:
        return Measure(None, "positive spot unavailable")
    sigma = daily_volatility(bars, window)
    if sigma.value is None:
        return sigma
    if sigma.value == 0:
        return Measure(None, "zero realized volatility")
    sma = float(np.mean(_closes(bars[-window:])))
    return Measure((spot - sma) / (sigma.value * spot))


def sigma_washout_threshold(bars: Sequence[BarLike], multiple: float) -> Measure:
    """Two-session return threshold -multiple * sqrt(2) * sigma_daily(20)."""
    sigma = daily_volatility(bars, 20)
    if sigma.value is None:
        return sigma
    return Measure(-multiple * math.sqrt(2) * sigma.value)


def half_life(bars: Sequence[BarLike], window: int = 20, lookback: int = 60) -> Measure:
    """Ornstein-Uhlenbeck half-life ln(2)/kappa of the close-minus-SMA deviation, in sessions.

    Fits delta(x_t) = -kappa * x_(t-1) by least squares through the origin, where
    x_t = close_t - SMA_window(t), over the most recent `lookback` deviations.
    """
    closes = _closes(bars)
    if len(closes) < window + 2:
        return Measure(None, f"need {window + 2} completed closes")
    sma = np.convolve(closes, np.ones(window) / window, mode="valid")
    deviation = (closes[window - 1 :] - sma)[-lookback - 1 :]
    previous, change = deviation[:-1], np.diff(deviation)
    denominator = float(np.dot(previous, previous))
    if denominator == 0:
        return Measure(None, "no deviation from the moving average")
    kappa = -float(np.dot(previous, change)) / denominator
    if not math.isfinite(kappa) or kappa <= 0:
        return Measure(None, "no mean reversion estimated (kappa <= 0)")
    return Measure(math.log(2) / kappa)


@dataclass(frozen=True)
class Profile:
    """Approximate daily typical-price volume profile, not true traded volume-at-price."""

    poc: float | None
    hvn: float | None
    reason: str | None
    method: str = PROFILE_METHOD


def volume_profile(
    bars: Sequence[BarLike], spot: float, *, sessions: int = 60, bins: int = 35
) -> Profile:
    """Point of control and the nearest overhead high-volume node at least 5% above spot."""
    if not math.isfinite(spot) or spot <= 0:
        return Profile(None, None, "positive spot unavailable")
    if len(bars) < sessions:
        return Profile(None, None, f"need {sessions} completed daily sessions")
    window = bars[-sessions:]
    typical = np.array([(bar.high + bar.low + bar.close) / 3 for bar in window])
    if float(np.max(typical)) == float(np.min(typical)):
        return Profile(None, None, "constant price range; no profile")
    weights, edges = np.histogram(typical, bins=bins, weights=[bar.volume for bar in window])
    if float(np.sum(weights)) <= 0:
        return Profile(None, None, "no volume in profile window")
    centers = (edges[:-1] + edges[1:]) / 2
    poc = float(centers[int(np.argmax(weights))])
    mean = float(np.mean(weights))
    nodes = [
        float(level)
        for index, level in enumerate(centers)
        if level >= spot * 1.05
        and weights[index] >= mean
        and (index == 0 or weights[index] >= weights[index - 1])
        and (index == len(weights) - 1 or weights[index] >= weights[index + 1])
    ]
    hvn = min(nodes) if nodes else None
    return Profile(poc, hvn, None if hvn is not None else "no high-volume node >= 5% above spot")


def flush_low(bars: Sequence[BarLike], sessions: int = 3) -> Measure:
    """Lowest completed-session low over the recent flush window."""
    if len(bars) < sessions:
        return Measure(None, f"need {sessions} completed daily sessions")
    return Measure(min(bar.low for bar in bars[-sessions:]))


def technical_stop(low: float | None) -> float | None:
    """Underlying invalidation one percent beneath the flush low, rounded to cents."""
    return None if low is None else round(low * 0.99, 2)


def iv_dislocation(current_iv: float | None, rv20: float | None) -> Measure:
    """Annualized implied minus 20-session realized volatility."""
    if current_iv is None or not math.isfinite(current_iv) or current_iv <= 0:
        return Measure(None, "current comparable IV unavailable")
    if rv20 is None or not math.isfinite(rv20) or rv20 < 0:
        return Measure(None, "20-session realized volatility unavailable")
    return Measure(current_iv - rv20)


@dataclass(frozen=True)
class TermPoint:
    """One validated ATM implied volatility at a calendar-day tenor."""

    days: float
    strike: float
    iv: float


def tenor_iv(points: Sequence[TermPoint], spot: float, target: float) -> Measure:
    """ATM IV of the listed tenor nearest `target` calendar days, within +/-50% of target."""
    by_tenor: dict[float, TermPoint] = {}
    for point in points:
        if not (math.isfinite(point.iv) and point.iv > 0 and point.days > 0):
            continue
        old = by_tenor.get(point.days)
        if old is None or abs(point.strike - spot) < abs(old.strike - spot):
            by_tenor[point.days] = point
    near = [
        point for point in by_tenor.values() if abs(point.days - target) <= max(target * 0.5, 1)
    ]
    if not near:
        return Measure(None, f"no listed tenor near {target:g} calendar days")
    return Measure(min(near, key=lambda point: (abs(point.days - target), point.days)).iv)


def backwardation(front: Measure, back: Measure) -> bool | None:
    """True when front-tenor IV exceeds back-tenor IV; None when either is unavailable."""
    if front.value is None or back.value is None:
        return None
    return front.value > back.value
