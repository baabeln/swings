"""Exchange sessions, explicitly supported option cutoffs, and conservative evidence gates."""

import hashlib
import hmac
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Literal, Self
from zoneinfo import ZoneInfo

import exchange_calendars as calendars
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from swings.config import Config
from swings.market import Quote, Tradier
from swings.state import Store

DISPLAY_ZONE = ZoneInfo("America/Chicago")
NEW_YORK = ZoneInfo("America/New_York")
CUTOFF_METHOD = "cboe-C2026100602-faq-20261116-v1"
DESIGNATED_ETFS = frozenset({"SPY", "QQQ", "IWM", "GLD", "XLF"})
REVIEWED_STANDARD_STOCKS = frozenset({"CRWV"})
DESIGNATED_STOCKS = frozenset(
    [
        "AAPL",
        "AMD",
        "AMZN",
        "AVGO",
        "BABA",
        "BAC",
        "F",
        "GOOG",
        "GOOGL",
        "HOOD",
        "INTC",
        "META",
        "MRVL",
        "MSFT",
        "MU",
        "NFLX",
        "NOK",
        "NVDA",
        "ORCL",
        "PFE",
        "PLTR",
        "SNDK",
        "SPCX",
        "TSLA",
        "TSM",
    ]
)
RULE_START = date(2026, 10, 19)
RULE_REVIEW = date(2027, 4, 18)


class CalendarUnavailable(ValueError):
    """The installed calendar or verified instrument rule does not cover this request."""


@dataclass(frozen=True)
class Session:
    """An equity session; scanner cadence always uses its close."""

    day: date
    opens: datetime
    closes: datetime

    @property
    def scan_at(self) -> datetime:
        """Schedule one daily capture fifteen minutes before the equity close."""
        return self.closes - timedelta(minutes=15)


class Exchange:
    """Explicit UTC wrapper; unknown calendar horizons never become weekday guesses."""

    def __init__(self) -> None:
        self.calendar = calendars.get_calendar("XNYS")

    def session(self, day: date) -> Session | None:
        """Return a real session or a known holiday, raising outside calendar coverage."""
        first = self.calendar.first_session.date()
        last = self.calendar.last_session.date()
        if not first <= day <= last:
            raise CalendarUnavailable("Exchange calendar horizon unavailable; update calendar data")
        key = day.isoformat()
        if not self.calendar.is_session(key):
            return None
        return Session(
            day,
            self.calendar.session_open(key).to_pydatetime().astimezone(UTC),
            self.calendar.session_close(key).to_pydatetime().astimezone(UTC),
        )

    def expected_sessions(self, start: date, end: date) -> list[date]:
        """List actual sessions for historical coverage, without extrapolating dates."""
        self.session(start)
        self.session(end)
        return [
            stamp.date()
            for stamp in self.calendar.sessions_in_range(start.isoformat(), end.isoformat())
        ]

    def projection(self, now: datetime, *, trading_sessions: bool = False) -> datetime:
        """Return an explicitly dated five-calendar-day or five-session horizon."""
        require_aware(now)
        if not trading_sessions:
            return now + timedelta(days=5)
        day = now.astimezone(NEW_YORK).date()
        remaining = 5
        while remaining:
            day += timedelta(days=1)
            if self.session(day):
                remaining -= 1
        local = now.astimezone(NEW_YORK)
        return datetime.combine(day, local.timetz(), NEW_YORK).astimezone(UTC)

    def option_close(self, symbol: str, day: date, *, expiry: bool = False) -> datetime:
        """Use verified RTH/expiry rules, including designated ETF and Curb exceptions."""
        if (
            symbol not in DESIGNATED_ETFS | DESIGNATED_STOCKS | REVIEWED_STANDARD_STOCKS
            or not RULE_START <= day <= RULE_REVIEW
        ):
            raise CalendarUnavailable("Instrument cutoff metadata unavailable or due for review")
        session = self.session(day)
        if session is None:
            raise CalendarUnavailable("Expiry/session is not a supported trading day")
        extra = symbol in DESIGNATED_ETFS or (expiry and symbol in DESIGNATED_STOCKS)
        early = session.closes.astimezone(NEW_YORK).hour == 13
        if extra and (not early or day >= date(2026, 11, 16)):
            return session.closes + timedelta(minutes=15)
        if extra and early:
            raise CalendarUnavailable(
                "Pre-2026-11-16 early-close cutoff requires separate evidence"
            )
        return session.closes

    def is_open(self, now: datetime, symbol: str) -> bool:
        """Gate regular-session monitoring, not GTH or stock Curb."""
        require_aware(now)
        session = self.session(now.astimezone(NEW_YORK).date())
        if session is None:
            return False
        closes = self.option_close(symbol, session.day)
        return session.opens <= now < closes


def require_aware(value: datetime) -> None:
    """Reject ambiguous timestamps before performing clock arithmetic."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("A timezone-aware timestamp is required")


def quote_gate(
    underlying: Quote, option: Quote, now: datetime, *, max_age: int = 120, max_skew: int = 60
) -> str | None:
    """Return an explicit unavailable reason, independent of provider Greek age."""
    require_aware(now)
    if (
        option.underlying != underlying.symbol
        or not option.standard
        or option.environment != underlying.environment
    ):
        return "unsupported or mismatched contract identity/environment"
    if option.midpoint is None or underlying.midpoint is None:
        return "missing, zero or crossed quote sides"
    if underlying.last is None or underlying.last <= 0 or option.last is None or option.last <= 0:
        return "missing or nonpositive trade price"
    if option.delay == "delayed" or underlying.delay == "delayed":
        return "delayed source"
    stamps = []
    for quote in (underlying, option):
        for stamp in (quote.bid_at, quote.ask_at, quote.trade_at, quote.received_at):
            if stamp is None:
                return "missing quote/trade timestamp"
            age = (now - stamp).total_seconds()
            if age < -5:
                return "future timestamp exceeds clock tolerance"
            if age > max_age:
                return "stale quote/trade"
            stamps.append(stamp)
    if (max(stamps) - min(stamps)).total_seconds() > max_skew:
        return "underlying/option timestamp skew"
    return None


class Earnings(BaseModel):
    """Dated, sourced manual earnings knowledge; unknown never means known-none."""

    model_config = ConfigDict(extra="forbid")
    state: Literal["event", "known_none", "not_applicable", "unknown"] = "unknown"
    source: str = Field(min_length=1, max_length=200)
    checked_at: AwareDatetime
    valid_until: AwareDatetime
    event_at: AwareDatetime | None = None
    known_none_until: AwareDatetime | None = None
    override: bool = False

    @model_validator(mode="after")
    def dated_knowledge(self) -> Self:
        """Enforce seven-calendar-day maximum knowledge and complete state evidence."""
        if not self.checked_at < self.valid_until <= self.checked_at + timedelta(days=7):
            raise ValueError("Earnings knowledge must expire within seven calendar days")
        if self.state == "event" and self.event_at is None:
            raise ValueError("Event earnings requires a dated event")
        if self.state == "known_none" and self.known_none_until is None:
            raise ValueError("Known-none earnings requires an explicit horizon")
        return self

    def freshness(self, now: datetime) -> Literal["VALID", "EXPIRING SOON", "STALE"]:
        """Knowledge-window status; expiring soon means under 48 hours of validity remain."""
        if not self.checked_at <= now < self.valid_until:
            return "STALE"
        return "EXPIRING SOON" if self.valid_until - now < timedelta(hours=48) else "VALID"

    def exclusion(self, symbol: str, now: datetime) -> str | None:
        """Apply the next-seven-calendar-day rule and explicit saved override."""
        if self.override:
            return None
        if not self.checked_at <= now < self.valid_until:
            return "earnings knowledge stale or future-dated"
        if self.state == "not_applicable":
            return (
                None if symbol in DESIGNATED_ETFS else "not-applicable unverified for this equity"
            )
        horizon = now + timedelta(days=7)
        if (
            self.state == "known_none"
            and self.known_none_until
            and self.known_none_until >= horizon
        ):
            return None
        if self.state == "event" and self.event_at:
            if self.event_at > horizon:
                return None
            return "earnings within seven calendar days or event needs recheck"
        return "earnings unknown or known-none horizon insufficient"


class Assumptions(BaseModel):
    """Dated user assumptions, not claimed live interest/dividend data."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    rate: float = Field(default=0.042, ge=-0.1, le=1)
    dividend_yield: float = Field(default=0, ge=0, le=1)
    checked_at: AwareDatetime
    source: str = Field(
        default="Reference assumptions; not live data", min_length=1, max_length=200
    )


class Capability(BaseModel):
    """Sanitized market-only acceptance; private binding is never rendered or logged."""

    model_config = ConfigDict(extra="forbid")
    verified: bool
    checked_at: AwareDatetime
    environment: str
    rights_confirmed: bool
    configuration_identity: str = Field(repr=False)
    underlying_symbol: str
    option_symbol: str
    underlying_times: list[str]
    option_times: list[str]
    greek_time: str | None
    reason: str | None


def configuration_identity(config: Config) -> str:
    """Bind persisted acceptance to credential/origin without retaining either token value."""
    return hmac.new(
        config.session_secret.encode(),
        (config.tradier_origin + "\n" + config.tradier_key).encode(),
        hashlib.sha256,
    ).hexdigest()


def capability_valid(store: Store, config: Config) -> bool:
    """Reject stale credential/origin acceptance and explicit authentication invalidation."""
    value = store.document("capability", "current")
    if value is None:
        return False
    from pydantic import ValidationError

    try:
        receipt = Capability.model_validate_json(value)
    except ValidationError:
        return False
    return (
        receipt.verified
        and receipt.rights_confirmed
        and receipt.environment == "production"
        and config.tradier_origin == "https://api.tradier.com/v1"
        and hmac.compare_digest(receipt.configuration_identity, configuration_identity(config))
    )


async def diagnose_capability(
    provider: Tradier, exchange: Exchange, *, symbol: str, rights_confirmed: bool
) -> Capability:
    """Explicitly fetch a bounded underlying/chain sample; never access a broker account."""
    now = provider.clock()
    if not rights_confirmed:
        raise ValueError("Operator must explicitly confirm personal-display/notification rights")
    if not exchange.is_open(now, symbol):
        raise ValueError("Capability diagnostic requires a supported open regular session")
    provider.store.put_document("capability", "current", {"verified": False})
    underlying = (await provider.quotes([symbol]))[0]
    expirations = await provider.expirations(symbol)
    future = [expiry for expiry in expirations if 7 <= (expiry - now.date()).days <= 45]
    if not future:
        raise ValueError("Capability diagnostic found no supported near-term expiration")
    chain = await provider.chain(symbol, future[0])
    candidates = [
        option
        for option in chain
        if option.standard
        and option.side == "call"
        and option.midpoint is not None
        and option.strike is not None
        and underlying.last is not None
    ]
    if not candidates:
        raise ValueError("Capability diagnostic found no standard quoted call")
    option = min(candidates, key=lambda item: abs((item.strike or 0) - (underlying.last or 0)))
    if option.expiry is None:
        raise ValueError("Capability diagnostic requires verified expiry metadata")
    exchange.option_close(symbol, option.expiry, expiry=True)
    reason = quote_gate(underlying, option, provider.clock())
    if underlying.environment != "production":
        reason = "production-data capability not established"
    receipt = Capability(
        verified=reason is None,
        checked_at=provider.clock(),
        environment=underlying.environment,
        rights_confirmed=rights_confirmed,
        configuration_identity=configuration_identity(provider.config),
        underlying_symbol=symbol,
        option_symbol=option.symbol,
        underlying_times=[
            stamp.isoformat()
            for stamp in (
                underlying.bid_at,
                underlying.ask_at,
                underlying.trade_at,
                underlying.received_at,
            )
            if stamp is not None
        ],
        option_times=[
            stamp.isoformat()
            for stamp in (option.bid_at, option.ask_at, option.trade_at, option.received_at)
            if stamp is not None
        ],
        greek_time=option.greek_at.isoformat() if option.greek_at else None,
        reason=reason,
    )
    provider.store.put_document("capability", "current", receipt.model_dump(mode="json"))
    return receipt
