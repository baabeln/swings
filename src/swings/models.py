"""Validated manual position and editable strategy inputs."""

import json
import re
from datetime import date
from decimal import Decimal
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

SYMBOL_PATTERN = r"[A-Z]{1,6}"
CONTRACT_PATTERN = r"([A-Z]{1,6}) *([0-9]{6})([CP])([0-9]{8})"
DEFAULT_WATCHLIST = ("NVDA", "AMD", "CRWV", "SPY", "AAPL", "MSFT")


class Rules(BaseModel):
    """Cost-based alert levels, deliberately separate from order instructions."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    enabled: bool = True
    profit_first: float = Field(default=0.15, gt=0, le=10)
    profit_second: float = Field(default=0.25, gt=0, le=10)
    loss_fraction: float = Field(default=0.20, gt=0, lt=1)
    technical_stop: float | None = Field(default=None, gt=0)
    dte_days: int = Field(default=14, ge=0, le=365)
    hysteresis: float = Field(default=0.02, gt=0, le=0.5)
    credit_first: float = Field(default=0.50, gt=0, lt=1)
    credit_second: float = Field(default=0.25, gt=0, lt=1)
    credit_loss: float = Field(default=1.0, gt=0, le=10)

    @model_validator(mode="after")
    def ordered_credit(self) -> Self:
        """The second credit capture must leave less premium than the first."""
        if self.credit_second >= self.credit_first:
            raise ValueError("Second credit buyback level must be below the first")
        return self


class ContractIdentity(BaseModel):
    """Resolve standard OCC identity from either its symbol or its component fields."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    symbol: str = Field(pattern=f"^{SYMBOL_PATTERN}$")
    contract: str = ""
    side: Literal["call", "put"]
    strike: float = Field(gt=0, le=99999.999)
    expiry: date

    @model_validator(mode="before")
    @classmethod
    def complete_identity(cls, value: object) -> object:
        if not isinstance(value, dict):
            return value
        values = value.copy()
        for key in ("symbol", "contract"):
            if isinstance(values.get(key), str):
                values[key] = values[key].strip().upper()
        contract = values.get("contract")
        if contract:
            if not isinstance(contract, str) or not (
                match := re.fullmatch(CONTRACT_PATTERN, contract)
            ):
                raise ValueError("Only standard OCC long calls/puts are supported")
            root, expiry, side, strike = match.groups()
            try:
                expiration = date(2000 + int(expiry[:2]), int(expiry[2:4]), int(expiry[4:6]))
            except ValueError:
                raise ValueError("OCC identity must contain a valid expiration date") from None
            values["contract"] = f"{root}{expiry}{side}{strike}"
            for key, decoded in (
                ("symbol", root),
                ("expiry", expiration),
                ("side", "call" if side == "C" else "put"),
                ("strike", int(strike) / 1000),
            ):
                if key not in values or values[key] in ("", None):
                    values[key] = decoded
        return values

    @model_validator(mode="after")
    def standard_identity(self) -> Self:
        """Reject adjusted roots and inconsistent OCC identity rather than guessing."""
        if not 2000 <= self.expiry.year <= 2099:
            raise ValueError("OCC expiration year must be between 2000 and 2099")
        strike = Decimal(str(self.strike)) * 1000
        if strike != strike.to_integral_value():
            raise ValueError("OCC strike must have no more than three decimal places")
        contract = (
            f"{self.symbol}{self.expiry:%y%m%d}"
            f"{'C' if self.side == 'call' else 'P'}{int(strike):08d}"
        )
        if self.contract and self.contract != contract:
            raise ValueError("Contract identity must match symbol, expiry, side and strike")
        self.contract = contract
        return self


class Position(ContractIdentity):
    """A manual standard long option, in premium-per-share cost units."""

    quantity: int = Field(gt=0, le=1_000_000, strict=True)
    entry_cost: float = Field(gt=0)
    multiplier: Literal[100] = 100
    shelf: float | None = Field(default=None, gt=0)
    projection: Literal["calendar", "trading"] = "calendar"
    rules: Rules = Field(default_factory=Rules)

    @property
    def analysis_identity(self) -> str:
        """Bind cached financial values to their inputs, independently of alert rules."""
        return self.model_dump_json(exclude={"rules"})

    @property
    def structure(self) -> str:
        return "long"

    @property
    def legs(self) -> tuple[str, ...]:
        return (self.contract,)

    @property
    def label(self) -> str:
        return f"{self.symbol} {self.expiry} {self.strike:g} {self.side}"

    @property
    def basis(self) -> float:
        """Per-share premium paid (debit, positive)."""
        return self.entry_cost

    @property
    def size(self) -> int:
        return self.quantity


def occ(symbol: str, expiry: date, side: Literal["call", "put"], strike: float) -> str:
    """Build a validated standard OCC contract symbol."""
    return ContractIdentity(symbol=symbol, side=side, strike=strike, expiry=expiry).contract


class VerticalSpread(BaseModel):
    """A bull call debit spread or bull put credit spread, net premium per share."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    structure: Literal["vertical"] = "vertical"
    symbol: str = Field(pattern=f"^{SYMBOL_PATTERN}$")
    expiry: date
    side: Literal["call", "put"]
    long_strike: float = Field(gt=0, le=99999.999)
    short_strike: float = Field(gt=0, le=99999.999)
    quantity: int = Field(gt=0, le=1_000_000, strict=True)
    net_premium: float = Field(gt=0)
    multiplier: Literal[100] = 100
    shelf: float | None = Field(default=None, gt=0)
    projection: Literal["calendar", "trading"] = "calendar"
    rules: Rules = Field(default_factory=Rules)

    @model_validator(mode="after")
    def bullish_vertical(self) -> Self:
        """Only bull call debit and bull put credit verticals; premium inside the width."""
        if self.long_strike >= self.short_strike:
            raise ValueError("Bull verticals need the long strike below the short strike")
        if not 0 < self.net_premium < self.width:
            raise ValueError("Net premium must be positive and less than the strike width")
        self.long_contract, self.short_contract  # noqa: B018 - validates OCC identity
        return self

    @property
    def direction(self) -> Literal["debit", "credit"]:
        """Bull call spreads are paid for; bull put spreads collect a credit."""
        return "debit" if self.side == "call" else "credit"

    @property
    def width(self) -> float:
        return self.short_strike - self.long_strike

    @property
    def long_contract(self) -> str:
        return occ(self.symbol, self.expiry, self.side, self.long_strike)

    @property
    def short_contract(self) -> str:
        return occ(self.symbol, self.expiry, self.side, self.short_strike)

    @property
    def legs(self) -> tuple[str, ...]:
        return (self.long_contract, self.short_contract)

    @property
    def label(self) -> str:
        kind = "bull call debit" if self.direction == "debit" else "bull put credit"
        return (
            f"{self.symbol} {self.expiry} {self.long_strike:g}/{self.short_strike:g} {kind} spread"
        )

    @property
    def basis(self) -> float:
        return self.net_premium

    @property
    def size(self) -> int:
        return self.quantity

    @property
    def max_profit(self) -> float:
        """Per-share maximum profit at expiry."""
        return self.width - self.net_premium if self.direction == "debit" else self.net_premium

    @property
    def max_loss(self) -> float:
        """Per-share maximum loss at expiry."""
        return self.net_premium if self.direction == "debit" else self.width - self.net_premium

    @property
    def analysis_identity(self) -> str:
        return self.model_dump_json(exclude={"rules"})


class CoveredCall(BaseModel):
    """Short calls written against held shares; credit per share of the short call."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    structure: Literal["covered_call"] = "covered_call"
    symbol: str = Field(pattern=f"^{SYMBOL_PATTERN}$")
    expiry: date
    short_strike: float = Field(gt=0, le=99999.999)
    contracts: int = Field(gt=0, le=1_000_000, strict=True)
    shares_held: int = Field(gt=0, le=100_000_000, strict=True)
    share_cost_basis: float = Field(gt=0)
    credit_received: float = Field(gt=0)
    multiplier: Literal[100] = 100
    shelf: float | None = Field(default=None, gt=0)
    projection: Literal["calendar", "trading"] = "calendar"
    rules: Rules = Field(default_factory=Rules)

    @model_validator(mode="after")
    def covered(self) -> Self:
        """Every written contract must be covered by 100 held shares."""
        if self.shares_held < self.contracts * self.multiplier:
            raise ValueError("Shares held must cover every written contract (100 per contract)")
        self.short_contract  # noqa: B018 - validates OCC identity
        return self

    @property
    def side(self) -> Literal["call"]:
        return "call"

    @property
    def short_contract(self) -> str:
        return occ(self.symbol, self.expiry, "call", self.short_strike)

    @property
    def legs(self) -> tuple[str, ...]:
        return (self.short_contract,)

    @property
    def label(self) -> str:
        return f"{self.symbol} {self.expiry} {self.short_strike:g} covered call"

    @property
    def basis(self) -> float:
        return self.credit_received

    @property
    def size(self) -> int:
        return self.contracts

    @property
    def analysis_identity(self) -> str:
        return self.model_dump_json(exclude={"rules"})


AnyPosition = Position | VerticalSpread | CoveredCall


def parse_position(body: str | bytes) -> AnyPosition:
    """Load a stored position; rows without a structure are single-leg long options."""
    value = json.loads(body)
    structure = value.get("structure") if isinstance(value, dict) else None
    if structure == "vertical":
        return VerticalSpread.model_validate(value)
    if structure == "covered_call":
        return CoveredCall.model_validate(value)
    if structure is not None:
        raise ValueError("Unknown position structure")
    return Position.model_validate(value)


class Strategy(BaseModel):
    """Named conservative scanner settings; not a profitability claim."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    washout: float = Field(default=-0.07, ge=-1, lt=0)
    iv_rank: float = Field(default=80, ge=0, le=100)
    min_dte: int = Field(default=30, ge=1, le=365)
    max_dte: int = Field(default=45, ge=1, le=365)
    min_delta: float = Field(default=0.58, gt=0, lt=1)
    max_delta: float = Field(default=0.68, gt=0, lt=1)
    preferred_delta: float = Field(default=0.62, gt=0, lt=1)
    max_spread: float = Field(default=0.05, gt=0, le=1)
    washout_sigma: float | None = Field(default=1.5, gt=0, le=10)
    iv_premium: float | None = Field(default=0.10, gt=-1, le=5)
    max_half_life: float = Field(default=8.0, gt=0, le=252)

    @model_validator(mode="after")
    def ordered_bands(self) -> Self:
        """Reject inverted candidate bands."""
        if (
            self.min_dte > self.max_dte
            or not self.min_delta <= self.preferred_delta <= self.max_delta
        ):
            raise ValueError("Candidate minimums must not exceed maximums")
        return self
