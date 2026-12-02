"""Pure dividend-aware European approximations, never executable market prices."""

import math
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from scipy.optimize import brentq
from scipy.special import ndtr

from swings.calendar import Exchange, require_aware

Side = Literal["call", "put"]
YEAR_SECONDS = 365 * 24 * 60 * 60
MODEL = "European BSM approximation for American equity/ETF options; ACT/365"


def _validate(spot: float, strike: float, years: float, rate: float, dividend: float) -> None:
    if not all(math.isfinite(value) for value in (spot, strike, years, rate, dividend)):
        raise ValueError("Pricing inputs must be finite")
    if spot <= 0 or strike <= 0 or years < 0:
        raise ValueError("Spot/strike must be positive and model time nonnegative")
    if abs(rate * years) > 500 or abs(dividend * years) > 500:
        raise ValueError("Discount inputs exceed the stable model domain")


def _discounted(
    spot: float, strike: float, years: float, rate: float, dividend: float
) -> tuple[float, float]:
    _validate(spot, strike, years, rate, dividend)
    stock, exercise = spot * math.exp(-dividend * years), strike * math.exp(-rate * years)
    if not math.isfinite(stock + exercise):
        raise ValueError("Discounted values exceed the finite model domain")
    return stock, exercise


def price(
    side: Side,
    spot: float,
    strike: float,
    years: float,
    volatility: float,
    rate: float = 0.042,
    dividend: float = 0,
) -> float:
    """Price a European option per share; zero remaining life is terminal payoff."""
    if side not in {"call", "put"}:
        raise ValueError("Option side must be call or put")
    stock, exercise = _discounted(spot, strike, years, rate, dividend)
    if not math.isfinite(volatility) or volatility < 0:
        raise ValueError("Volatility must be finite and nonnegative")
    sign = 1 if side == "call" else -1
    if years == 0 or volatility == 0:
        return max(0, sign * (stock - exercise))
    width = volatility * math.sqrt(years)
    d1 = (math.log(spot) - math.log(strike) + (rate - dividend) * years) / width + width / 2
    d2 = d1 - width
    return max(0.0, float(sign * (stock * ndtr(sign * d1) - exercise * ndtr(sign * d2))))


@dataclass(frozen=True)
class IVResult:
    """An inversion result or explicit failure, never an invented fallback IV."""

    value: float | None
    reason: str | None


def implied_volatility(
    side: Side,
    premium: float,
    spot: float,
    strike: float,
    years: float,
    rate: float = 0.042,
    dividend: float = 0,
) -> IVResult:
    """Invert with Brent within discounted model bounds and a documented finite bracket."""
    if side not in {"call", "put"}:
        raise ValueError("Option side must be call or put")
    stock, exercise = _discounted(spot, strike, years, rate, dividend)
    if not math.isfinite(premium) or premium < 0:
        return IVResult(None, "premium must be finite and nonnegative")
    if years == 0:
        return IVResult(None, "expired: IV unavailable")
    lower = max(0, stock - exercise) if side == "call" else max(0, exercise - stock)
    upper = stock if side == "call" else exercise
    if premium <= lower or premium >= upper:
        return IVResult(None, "premium outside strictly positive finite-IV discounted bounds")
    low, high = 1e-8, 10.0
    if price(side, spot, strike, years, low, rate, dividend) > premium or (
        price(side, spot, strike, years, high, rate, dividend) < premium
    ):
        return IVResult(None, "IV not bracketed within supported 0-1000% solver range")
    result = brentq(
        lambda value: price(side, spot, strike, years, value, rate, dividend) - premium,
        low,
        high,
        xtol=1e-12,
    )
    return IVResult(float(result), None)


@dataclass(frozen=True)
class Greeks:
    """Delta, gamma, theta/calendar-day and vega/one-volatility-point."""

    delta: float
    gamma: float
    theta_per_day: float
    vega_per_point: float


def greeks(
    side: Side,
    spot: float,
    strike: float,
    years: float,
    volatility: float,
    rate: float = 0.042,
    dividend: float = 0,
) -> Greeks | None:
    """Calculate local Greeks; expired/zero-volatility Greeks are explicitly unavailable."""
    stock, exercise = _discounted(spot, strike, years, rate, dividend)
    if side not in {"call", "put"}:
        raise ValueError("Option side must be call or put")
    if not math.isfinite(volatility) or volatility < 0:
        raise ValueError("Volatility must be finite and nonnegative")
    if years == 0 or volatility == 0:
        return None
    width = volatility * math.sqrt(years)
    d1 = (math.log(spot) - math.log(strike) + (rate - dividend) * years) / width + width / 2
    d2 = d1 - width
    density = math.exp(-d1 * d1 / 2) / math.sqrt(2 * math.pi)
    discount = math.exp(-dividend * years)
    sign = 1 if side == "call" else -1
    theta = (
        -stock * density * volatility / (2 * math.sqrt(years))
        - sign * rate * exercise * float(ndtr(sign * d2))
        + sign * dividend * stock * float(ndtr(sign * d1))
    )
    return Greeks(
        delta=sign * discount * float(ndtr(sign * d1)),
        gamma=discount * density / (spot * width),
        theta_per_day=theta / 365,
        vega_per_point=stock * density * math.sqrt(years) / 100,
    )


def years_remaining(now: datetime, expiry: datetime) -> float:
    """Use actual calendar seconds to a verified timezone-aware expiry cutoff."""
    require_aware(now)
    require_aware(expiry)
    return max(0, (expiry - now).total_seconds() / YEAR_SECONDS)


@dataclass(frozen=True)
class Scenario:
    """A dated per-share model scenario with visible volatility-floor semantics."""

    label: str
    at: datetime
    horizon: str
    spot: float
    current_iv: float
    projected_iv: float
    floor: float
    floor_binding: bool
    premium: float


def scenarios(
    side: Side,
    spot: float,
    strike: float,
    volatility: float,
    now: datetime,
    expiry: datetime,
    *,
    rate: float = 0.042,
    dividend: float = 0,
    trading_sessions: bool = False,
    shelf: float | None = None,
) -> list[Scenario]:
    """Project steady/+5%/optional shelf with a nonincreasing four-point IV decline."""
    if not math.isfinite(volatility) or volatility <= 0:
        raise ValueError("Scenario IV must be finite and positive")
    floor = min(1e-6, volatility)
    projected = max(floor, volatility - 0.04)
    at = Exchange().projection(now, trading_sessions=trading_sessions)
    values = [("steady", spot), ("+5% bounce", spot * 1.05)]
    if shelf is not None:
        if not math.isfinite(shelf) or shelf <= 0:
            raise ValueError("Supplied shelf must be finite and positive")
        values.append(("supplied/detected shelf", shelf))
    return [
        Scenario(
            label,
            at,
            "five trading sessions" if trading_sessions else "five calendar days",
            level,
            volatility,
            projected,
            floor,
            projected == floor,
            price(side, level, strike, years_remaining(at, expiry), projected, rate, dividend),
        )
        for label, level in values
    ]


def position_levels(
    entry_cost: float, *, first: float = 0.15, second: float = 0.25, loss: float = 0.20
) -> tuple[float, float, float]:
    """Compute saved-position target/floor levels from entered per-share cost, never midpoint."""
    if not all(math.isfinite(value) for value in (entry_cost, first, second, loss)):
        raise ValueError("Cost and rule fractions must be finite")
    if entry_cost <= 0 or first <= 0 or second <= 0 or not 0 < loss < 1:
        raise ValueError("Cost/profit fractions must be positive and loss fraction between 0 and 1")
    return entry_cost * (1 + first), entry_cost * (1 + second), entry_cost * (1 - loss)


def spread_greeks(long: Greeks, short: Greeks) -> Greeks:
    """Net per-share Greeks of one long leg minus one short leg."""
    return Greeks(
        delta=long.delta - short.delta,
        gamma=long.gamma - short.gamma,
        theta_per_day=long.theta_per_day - short.theta_per_day,
        vega_per_point=long.vega_per_point - short.vega_per_point,
    )


def spread_scenarios(
    side: Side,
    spot: float,
    long_strike: float,
    short_strike: float,
    long_volatility: float,
    short_volatility: float,
    now: datetime,
    expiry: datetime,
    *,
    rate: float = 0.042,
    dividend: float = 0,
    trading_sessions: bool = False,
    shelf: float | None = None,
) -> list[Scenario]:
    """Project net long-minus-short spread value with each leg's IV down four points."""
    long = scenarios(
        side,
        spot,
        long_strike,
        long_volatility,
        now,
        expiry,
        rate=rate,
        dividend=dividend,
        trading_sessions=trading_sessions,
        shelf=shelf,
    )
    short = scenarios(
        side,
        spot,
        short_strike,
        short_volatility,
        now,
        expiry,
        rate=rate,
        dividend=dividend,
        trading_sessions=trading_sessions,
        shelf=shelf,
    )
    return [
        Scenario(
            first.label,
            first.at,
            first.horizon,
            first.spot,
            first.current_iv,
            first.projected_iv,
            first.floor,
            first.floor_binding or second.floor_binding,
            first.premium - second.premium,
        )
        for first, second in zip(long, short, strict=True)
    ]


def credit_levels(
    credit: float, *, first: float = 0.50, second: float = 0.25, loss: float = 1.0
) -> tuple[float, float, float]:
    """Debit-to-close thresholds for a short-premium position from its entered credit."""
    if not all(math.isfinite(value) for value in (credit, first, second, loss)):
        raise ValueError("Credit and rule fractions must be finite")
    if credit <= 0 or not 0 < second < first < 1 or loss <= 0:
        raise ValueError("Credit must be positive with 0 < second < first < 1 and positive loss")
    return credit * first, credit * second, credit * (1 + loss)
