"""Validated manual position and editable strategy inputs."""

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

    @model_validator(mode="after")
    def ordered_bands(self) -> Self:
        """Reject inverted candidate bands."""
        if (
            self.min_dte > self.max_dte
            or not self.min_delta <= self.preferred_delta <= self.max_delta
        ):
            raise ValueError("Candidate minimums must not exceed maximums")
        return self
