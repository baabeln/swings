"""Pure signal math on synthetic bars: no provider, clock or storage."""

import math
from datetime import date, timedelta

import numpy as np
import pytest

from swings.scanner import Bar
from swings.signals import (
    TermPoint,
    backwardation,
    daily_volatility,
    flush_low,
    half_life,
    iv_dislocation,
    sigma_washout_threshold,
    sma_zscore,
    technical_stop,
    tenor_iv,
    volume_profile,
)


def _bars(closes: list[float], volumes: list[float] | None = None) -> list[Bar]:
    start = date(2026, 1, 1)
    return [
        Bar(
            start + timedelta(days=index),
            close * 1.01,
            close * 0.99,
            close,
            (volumes or [])[index] if volumes else 1000.0,
        )
        for index, close in enumerate(closes)
    ]


def test_zscore_sign_and_sigma_threshold_scale() -> None:
    rng = np.random.default_rng(7)
    closes = list(100 * np.exp(np.cumsum(rng.normal(0, 0.01, 40))))
    bars = _bars(closes)
    sigma = daily_volatility(bars).value
    assert sigma is not None and 0.005 < sigma < 0.02
    assert sma_zscore(bars, closes[-1] * 0.9).value < 0 < sma_zscore(bars, closes[-1] * 1.1).value
    threshold = sigma_washout_threshold(bars, 1.5).value
    assert threshold == pytest.approx(-1.5 * math.sqrt(2) * sigma)
    assert daily_volatility(bars[:10]).reason == "need 21 completed closes"
    assert sma_zscore(_bars([100.0] * 30), 100).reason == "zero realized volatility"


def test_half_life_recovers_synthetic_ornstein_uhlenbeck_speed() -> None:
    rng = np.random.default_rng(11)
    kappa, deviation, closes = 0.25, 0.0, []
    for _ in range(400):
        deviation += -kappa * deviation + rng.normal(0, 1)
        closes.append(100 + deviation)
    estimate = half_life(_bars(closes), lookback=360).value
    assert estimate is not None and 1.5 < estimate < 6
    trending = half_life(_bars([100 * 1.01**index for index in range(80)]))
    assert trending.value is None and "kappa" in (trending.reason or "")


def test_volume_profile_poc_overhead_hvn_and_flush_stop() -> None:
    closes = [110.0] * 30 + [100.0] * 25 + [95.0] * 5
    volumes = [5000.0] * 30 + [1000.0] * 25 + [800.0] * 5
    bars = _bars(closes, volumes)
    profile = volume_profile(bars, 95.0)
    assert profile.poc == pytest.approx(110, abs=1) and profile.hvn == pytest.approx(100, abs=1)
    assert volume_profile(bars, 108.0).hvn is None
    assert volume_profile(bars[:10], 95.0).reason == "need 60 completed daily sessions"
    low = flush_low(bars).value
    assert low == pytest.approx(95 * 0.99) and technical_stop(low) == round(95 * 0.99 * 0.99, 2)
    assert technical_stop(None) is None


def test_iv_dislocation_and_term_structure() -> None:
    assert iv_dislocation(0.45, 0.30).value == pytest.approx(0.15)
    assert iv_dislocation(None, 0.3).value is None and iv_dislocation(0.3, None).value is None
    points = [
        TermPoint(13, 100, 0.50),
        TermPoint(13, 110, 0.40),
        TermPoint(44, 100, 0.35),
        TermPoint(120, 100, 0.30),
    ]
    front, back = tenor_iv(points, 101, 14), tenor_iv(points, 101, 45)
    assert front.value == 0.50 and back.value == 0.35 and backwardation(front, back) is True
    missing = tenor_iv(points, 100, 300)
    assert missing.value is None and backwardation(front, missing) is None
