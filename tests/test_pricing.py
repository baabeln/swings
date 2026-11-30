"""Independent numerical checks; tolerances target smooth non-expiry analytical cases."""

import math
from datetime import UTC, datetime, timedelta

import pytest

from swings.pricing import greeks, implied_volatility, position_levels, price, scenarios


@pytest.mark.parametrize("dividend", [0.0, 0.03])
def test_reference_parity_and_round_trip(dividend: float) -> None:
    spot, strike, years, rate, volatility = 100, 100, 1, 0.05, 0.2
    call = price("call", spot, strike, years, volatility, rate, dividend)
    put = price("put", spot, strike, years, volatility, rate, dividend)
    # 1e-9 absolute is appropriate for these well-conditioned one-year examples.
    assert call - put == pytest.approx(
        spot * math.exp(-dividend) - strike * math.exp(-rate), abs=1e-9
    )
    if dividend == 0:
        assert call == pytest.approx(10.450583572185565, abs=1e-9)
    for side, premium in (("call", call), ("put", put)):
        result = implied_volatility(side, premium, spot, strike, years, rate, dividend)
        assert result.value == pytest.approx(volatility, abs=1e-10)


@pytest.mark.parametrize("side", ["call", "put"])
@pytest.mark.parametrize("dividend", [0, 0.025])
def test_greeks_against_independent_finite_differences(side: str, dividend: float) -> None:
    spot, strike, years, volatility, rate = 105, 100, 0.4, 0.3, 0.042
    result = greeks(side, spot, strike, years, volatility, rate, dividend)
    assert result

    def value(s=spot, t=years, vol=volatility):
        return price(side, s, strike, t, vol, rate, dividend)

    h, ht, hv = 0.01, 1e-5, 1e-5
    assert result.delta == pytest.approx(
        (value(s=spot + h) - value(s=spot - h)) / (2 * h), abs=1e-7
    )
    assert result.gamma == pytest.approx(
        (value(s=spot + h) - 2 * value() + value(s=spot - h)) / h**2, abs=1e-7
    )
    assert result.theta_per_day == pytest.approx(
        (value(t=years - ht) - value(t=years + ht)) / (2 * ht * 365), abs=1e-8
    )
    assert result.vega_per_point == pytest.approx(
        (value(vol=volatility + hv) - value(vol=volatility - hv)) / (2 * hv * 100), abs=1e-7
    )


def test_discounted_put_bounds_and_unavailable_iv() -> None:
    premium = price("put", 50, 100, 1, 0.3, 0.1)
    assert premium < 50
    assert implied_volatility("put", premium, 50, 100, 1, 0.1).value == pytest.approx(0.3)
    for value in (-1, float("nan"), 100, 0):
        assert implied_volatility("call", value, 100, 100, 1).value is None
    assert price("call", 105, 100, 0, 0.3) == 5
    assert greeks("call", 100, 100, 0, 0.3) is None
    assert implied_volatility("call", 5, 105, 100, 0).reason == "expired: IV unavailable"
    for invalid in (-1, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            price("call", invalid, 100, 1, 0.3)


@pytest.mark.parametrize("iv", [0.3, 0.08, 0.02, 0.0000001])
def test_dated_scenarios_never_raise_iv_or_fabricate_life(iv: float) -> None:
    now = datetime(2026, 11, 30, 18, tzinfo=UTC)
    expiry = now + timedelta(days=2)
    result = scenarios("call", 100, 100, iv, now, expiry)
    assert len(result) == 2
    assert all(item.projected_iv <= iv for item in result)
    assert result[0].at == now + timedelta(days=5)
    assert result[0].premium == 0 and result[1].premium == pytest.approx(5)
    assert result[0].floor_binding == (iv < 0.04)
    assert scenarios("call", 100, 100, iv, now, expiry, shelf=110)[-1].premium == 10


def test_saved_cost_basis_is_distinct_from_current_midpoint() -> None:
    targets = position_levels(10)
    assert targets == pytest.approx((11.5, 12.5, 8))
    bid, ask = 11, 13
    midpoint = (bid + ask) / 2
    assert bid < targets[0] < midpoint
    assert position_levels(midpoint)[0] != targets[0]
