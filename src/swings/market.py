"""Narrow read-only Tradier adapter and lossless, separately validated quote evidence."""

import asyncio
import json
import math
import re
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

import httpx

from swings.config import Config
from swings.models import CONTRACT_PATTERN, SYMBOL_PATTERN
from swings.state import Store

Endpoint = Literal["quotes", "history", "options/expirations", "options/chains"]
ENDPOINTS = {"quotes", "history", "options/expirations", "options/chains"}
MAX_RESPONSE = 2 * 1024 * 1024


class MarketError(Exception):
    """Sanitized provider failure; never includes request headers or source bodies."""

    def __init__(self, code: str, *, retry_after: float | None = None) -> None:
        self.code = code
        self.retry_after = retry_after
        super().__init__(f"Tradier {code}; check authenticated diagnostics/configuration")


def objects(value: object) -> list[dict[str, Any]]:
    """Normalize documented singleton/list/null shapes, rejecting other schemas."""
    values = [] if value is None else value if isinstance(value, list) else [value]
    result: list[dict[str, Any]] = []
    for item in values:
        if not isinstance(item, dict):
            raise MarketError("malformed_schema")
        result.append(item)
    return result


def number(value: object) -> float | None:
    """Accept finite JSON numbers only, without turning booleans/strings into prices."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        result = float(value)
        return result if math.isfinite(result) else None
    return None


def quote_time(value: object) -> datetime | None:
    """Parse documented UTC milliseconds, never Greek timestamp magnitude guesses."""
    numeric = number(value)
    if numeric is None or numeric <= 0:
        return None
    try:
        return datetime.fromtimestamp(numeric / 1000, UTC)
    except (ValueError, OverflowError, OSError):
        return None


def greek_time(value: object) -> datetime | None:
    """Accept explicit ISO-8601 offset timestamps; retain unsupported raw forms separately."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.astimezone(UTC) if parsed.tzinfo else None
    except ValueError:
        return None


@dataclass(frozen=True)
class Quote:
    """Source-timestamped evidence, not an assertion of freshness or entitlement."""

    symbol: str
    bid: float | None
    ask: float | None
    last: float | None
    bid_at: datetime | None
    ask_at: datetime | None
    trade_at: datetime | None
    greek_at: datetime | None
    bid_size: float | None
    ask_size: float | None
    received_at: datetime
    environment: str
    delay: str
    raw: dict[str, Any]
    rejections: tuple[str, ...]
    underlying: str | None = None
    side: str | None = None
    strike: float | None = None
    expiry: date | None = None
    multiplier: int | None = None
    standard: bool = False

    @property
    def midpoint(self) -> float | None:
        """Return a positive noncrossed midpoint only when both sides support it."""
        if self.bid is None or self.ask is None or self.bid <= 0 or self.ask < self.bid:
            return None
        return (self.bid + self.ask) / 2


def normalize_quote(raw: dict[str, Any], config: Config, received_at: datetime) -> Quote:
    """Preserve faithful source fields while making invalid contract/timing evidence explicit."""
    symbol = raw.get("symbol")
    if not isinstance(symbol, str):
        raise MarketError("malformed_schema")
    errors = []
    bid, ask = number(raw.get("bid")), number(raw.get("ask"))
    if bid is None or ask is None or bid <= 0 or ask < bid:
        errors.append("missing, zero or crossed quote sides")
    stamps = [quote_time(raw.get(name)) for name in ("bid_date", "ask_date", "trade_date")]
    if any(value is None for value in stamps):
        errors.append("missing or unsupported quote/trade timestamps")
    greeks = raw.get("greeks")
    if greeks is not None and not isinstance(greeks, dict):
        errors.append("malformed provider Greeks")
    greek_at = greek_time(greeks.get("updated_at")) if isinstance(greeks, dict) else None
    if isinstance(greeks, dict) and greek_at is None:
        errors.append("provider Greek timestamp unavailable/unsupported")
    match = re.fullmatch(CONTRACT_PATTERN, symbol)
    expiry = None
    strike = number(raw.get("strike"))
    standard = False
    if match:
        root, encoded_date, encoded_side, encoded_strike = match.groups()
        try:
            expiry = date.fromisoformat(str(raw.get("expiration_date")))
        except ValueError:
            errors.append("missing expiry metadata")
        standard = (
            raw.get("contract_size") == 100
            and raw.get("root_symbol") == root
            and raw.get("underlying") == root
            and raw.get("option_type") == ("call" if encoded_side == "C" else "put")
            and expiry is not None
            and expiry.strftime("%y%m%d") == encoded_date
            and strike == int(encoded_strike) / 1000
        )
        if not standard:
            errors.append("unsupported or inconsistent option deliverable/identity")
    elif raw.get("type") == "option" or raw.get("option_type") is not None:
        errors.append("unsupported option identity")
    environment = "sandbox" if "sandbox" in config.tradier_origin else "production"
    return Quote(
        symbol=symbol,
        bid=bid,
        ask=ask,
        last=number(raw.get("last")),
        bid_at=stamps[0],
        ask_at=stamps[1],
        trade_at=stamps[2],
        greek_at=greek_at,
        bid_size=number(raw.get("bidsize")),
        ask_size=number(raw.get("asksize")),
        received_at=received_at,
        environment=environment,
        delay="delayed" if environment == "sandbox" else "unknown",
        raw=dict(raw),
        rejections=tuple(errors),
        underlying=raw.get("underlying"),
        side=raw.get("option_type"),
        strike=strike,
        expiry=expiry,
        multiplier=100 if standard else None,
        standard=standard,
    )


class Tradier:
    """Bounded HTTP owner; no account/order endpoints or automatic provider fallback."""

    def __init__(
        self,
        config: Config,
        store: Store,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config = config
        self.store = store
        self.clock = clock
        self.monotonic = monotonic
        self._client = httpx.AsyncClient(
            transport=transport, timeout=15, follow_redirects=False, trust_env=False
        )
        self._slots = asyncio.Semaphore(2)
        self._requests: deque[float] = deque()
        self._blocked_until = 0.0
        self._cache: dict[str, tuple[datetime, dict[str, Any]]] = {}

    async def close(self) -> None:
        """Release connection pools."""
        await self._client.aclose()

    def _budget(self) -> None:
        now = self.monotonic()
        while self._requests and self._requests[0] <= now - 60:
            self._requests.popleft()
        if now < self._blocked_until:
            raise MarketError("throttled", retry_after=self._blocked_until - now)
        if len(self._requests) >= self.config.requests_per_minute:
            raise MarketError("local_budget_exhausted", retry_after=60 - (now - self._requests[0]))
        self._requests.append(now)

    async def _get(self, endpoint: Endpoint, params: dict[str, str]) -> dict[str, Any]:
        if endpoint not in ENDPOINTS:
            raise ValueError("Only allowlisted read-only market endpoints are supported")
        if not self.config.tradier_key:
            raise MarketError("not_configured")
        cache_key = endpoint + json.dumps(params, sort_keys=True)
        if endpoint in {"history", "options/expirations"} and cache_key in self._cache:
            expires, payload = self._cache[cache_key]
            if self.clock() < expires:
                return payload
        async with self._slots:
            self._budget()
            try:
                async with (
                    asyncio.timeout(20),
                    self._client.stream(
                        "GET",
                        f"{self.config.tradier_origin}/markets/{endpoint}",
                        params=params,
                        headers={
                            "Authorization": f"Bearer {self.config.tradier_key}",
                            "Accept": "application/json",
                        },
                    ) as response,
                ):
                    retry = number_header(response.headers.get("Retry-After"))
                    remaining = number_header(response.headers.get("X-Ratelimit-Available"))
                    reset = number_header(response.headers.get("X-Ratelimit-Expiry"))
                    if retry is not None or remaining == 0:
                        wait = (
                            retry
                            if retry is not None
                            else (max(0, reset - self.clock().timestamp()) if reset else 60)
                        )
                        self._blocked_until = self.monotonic() + wait
                    if response.status_code in {401, 403}:
                        self.store.put_document("capability", "current", {"verified": False})
                        raise MarketError("authentication_rejected")
                    if response.status_code == 429:
                        self._blocked_until = max(
                            self._blocked_until, self.monotonic() + (retry or 60)
                        )
                        raise MarketError("throttled", retry_after=retry or 60)
                    if response.status_code != 200:
                        raise MarketError(f"http_{response.status_code}")
                    chunks = bytearray()
                    async for chunk in response.aiter_bytes():
                        chunks.extend(chunk)
                        if len(chunks) > MAX_RESPONSE:
                            raise MarketError("response_too_large")
                    body = bytes(chunks)
            except (httpx.TimeoutException, TimeoutError):
                raise MarketError("timeout") from None
            except httpx.HTTPError:
                raise MarketError("transport_failure") from None
        try:
            payload = json.loads(body)
            if not isinstance(payload, dict):
                raise ValueError
        except ValueError:
            self.store.capture(endpoint, body, self.clock(), "malformed_schema")
            raise MarketError("malformed_schema") from None
        self.store.capture(endpoint, body, self.clock(), None)
        if endpoint in {"history", "options/expirations"}:
            self._cache[cache_key] = (self.clock() + timedelta(hours=6), payload)
        return payload

    async def quotes(self, symbols: list[str]) -> list[Quote]:
        """Batch up to 100 explicit stock/OCC symbols without exposing a free-form URL."""
        if (
            not symbols
            or len(symbols) > 100
            or any(
                re.fullmatch(f"(?:{SYMBOL_PATTERN}|{CONTRACT_PATTERN})", value) is None
                for value in symbols
            )
        ):
            raise ValueError("Quotes require 1-100 standard stock/OCC symbols")
        payload = await self._get("quotes", {"symbols": ",".join(symbols), "greeks": "true"})
        parent = payload.get("quotes")
        if not isinstance(parent, dict):
            raise MarketError("missing_contract")
        result = [
            normalize_quote(raw, self.config, self.clock()) for raw in objects(parent.get("quote"))
        ]
        if set(symbols) != {quote.symbol for quote in result} or len(result) != len(set(symbols)):
            raise MarketError("missing_contract")
        return result

    async def expirations(self, symbol: str) -> list[date]:
        """Read only explicitly named underlying expirations, cached conservatively."""
        self._symbol(symbol)
        payload = await self._get(
            "options/expirations", {"symbol": symbol, "includeAllRoots": "false"}
        )
        parent = payload.get("expirations")
        if not isinstance(parent, dict):
            raise MarketError("malformed_schema")
        value = parent.get("date")
        values = [] if value is None else value if isinstance(value, list) else [value]
        try:
            return sorted({date.fromisoformat(item) for item in values})
        except (ValueError, TypeError):
            raise MarketError("malformed_schema") from None

    async def chain(self, symbol: str, expiry: date) -> list[Quote]:
        """Read one chain; unsupported members remain visible but ineligible."""
        self._symbol(symbol)
        payload = await self._get(
            "options/chains", {"symbol": symbol, "expiration": expiry.isoformat(), "greeks": "true"}
        )
        parent = payload.get("options")
        if not isinstance(parent, dict):
            raise MarketError("malformed_schema")
        return [
            normalize_quote(raw, self.config, self.clock()) for raw in objects(parent.get("option"))
        ]

    async def history(self, symbol: str, start: date, end: date) -> list[dict[str, Any]]:
        """Read bounded daily OHLCV; adjustment provenance remains explicitly unknown."""
        self._symbol(symbol)
        if start > end or (end - start).days > 400:
            raise ValueError("History requires an ordered window of at most 400 days")
        payload = await self._get(
            "history",
            {
                "symbol": symbol,
                "interval": "daily",
                "start": start.isoformat(),
                "end": end.isoformat(),
            },
        )
        parent = payload.get("history")
        if not isinstance(parent, dict):
            raise MarketError("malformed_schema")
        return objects(parent.get("day"))

    @staticmethod
    def _symbol(symbol: str) -> None:
        if re.fullmatch(SYMBOL_PATTERN, symbol) is None:
            raise ValueError("Only standard US equity/ETF symbols are supported")


def number_header(value: str | None) -> float | None:
    """Parse bounded nonnegative numeric provider retry/quota headers."""
    try:
        result = float(value) if value is not None else None
        return result if result is not None and math.isfinite(result) and result >= 0 else None
    except ValueError:
        return None
