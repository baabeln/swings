"""Application composition: source evidence into cached analytics and daily captures."""

import json
from dataclasses import asdict
from datetime import datetime, timedelta
from typing import Any

from fastapi.encoders import jsonable_encoder

from swings.calendar import (
    CUTOFF_METHOD,
    DISPLAY_ZONE,
    NEW_YORK,
    Assumptions,
    CalendarUnavailable,
    Earnings,
    Exchange,
    capability_valid,
    configuration_identity,
    quote_gate,
)
from swings.config import Config
from swings.market import MarketError, Quote, Tradier
from swings.models import DEFAULT_WATCHLIST, Position, Strategy
from swings.monitor import evaluate_position
from swings.pricing import MODEL, greeks, implied_volatility, scenarios, years_remaining
from swings.scanner import (
    IV_METHOD,
    IVObservation,
    TenorIV,
    constant_maturity,
    iv_context,
    normalize_history,
    realized_volatility,
    save_daily_iv,
    screen,
    volume_shelves,
)
from swings.state import Store


class MarketWork:
    """Own orchestration, not pure calculations; all source failures remain visible."""

    def __init__(self, config: Config, store: Store, provider: Tradier, exchange: Exchange) -> None:
        self.config, self.store, self.provider, self.exchange = config, store, provider, exchange

    def watchlist(self) -> list[str]:
        """Return saved editable symbols, preserving an intentionally empty watchlist."""
        value = self.store.document("watchlist", "current")
        return list(DEFAULT_WATCHLIST) if value is None else list(json.loads(value))

    def assumptions(self, now: datetime) -> Assumptions:
        """Date reference defaults once, never auto-refresh their claimed knowledge."""
        value = self.store.document("settings", "assumptions")
        if value is None:
            result = Assumptions(checked_at=now)
            self.store.put_document("settings", "assumptions", result.model_dump(mode="json"))
            return result
        return Assumptions.model_validate_json(value)

    def scan_inputs(self, symbol: str) -> dict[str, str | None]:
        """Bind a scan to saved inputs without provider access or read-side mutations."""
        return {
            "configuration": configuration_identity(self.config),
            "strategy": self.store.document("settings", "strategy"),
            "assumptions": self.store.document("settings", "assumptions"),
            "earnings": self.store.document("earnings", symbol),
            "history": self.store.document("history", symbol),
        }

    def scan_view(self, symbol: str, now: datetime) -> dict[str, Any] | None:
        """Qualify retained matches against current gates without altering their provenance."""
        saved = self.store.document("scan", symbol)
        if saved is None:
            return None
        result: dict[str, Any] = json.loads(saved)
        inputs = self.scan_inputs(symbol)
        reason = None
        if result.get("inputs") != inputs:
            reason = "saved inputs changed or were not bound to this scan"
        elif not capability_valid(self.store, self.config):
            reason = "production-data capability unverified"
        elif not result.get("valid_until") or not (
            datetime.fromisoformat(result["at"])
            <= now
            <= datetime.fromisoformat(result["valid_until"])
        ):
            reason = "quote evidence expired or scan is future-dated"
        else:
            earnings_json = inputs["earnings"]
            earnings = Earnings.model_validate_json(earnings_json) if earnings_json else None
            reason = earnings.exclusion(symbol, now) if earnings else "earnings unknown"
            if reason is None:
                try:
                    if not self.exchange.is_open(now, symbol):
                        reason = "regular session closed"
                except CalendarUnavailable as error:
                    reason = str(error)
        if reason is not None:
            explanation = f"Historical scan; provisional only: {reason}. Refresh required."
            if result.get("reason"):
                explanation += f" Scan reason: {result['reason']}"
            result.update(eligible=False, reason=explanation)
        return result

    def unavailable(self, key: str, position: Position, now: datetime, reason: str) -> None:
        """Keep previous dated observations visible without mislabeling them as refreshed."""
        previous = self.store.document("analysis", key)
        value = (
            json.loads(previous)
            if previous
            else {"as_of": now.isoformat(), "position_inputs": position.analysis_identity}
        )
        value.update(state="unavailable", reason=reason, checked_at=now.isoformat())
        self.store.put_document("analysis", key, value)

    def analyze(
        self, position: Position, underlying: Quote, option: Quote, now: datetime
    ) -> dict[str, Any]:
        """Keep observed bid-side values distinct from local models and source Greeks."""
        assumptions = self.assumptions(now)
        bid, ask = option.bid, option.ask
        result: dict[str, Any] = {
            "position_inputs": position.analysis_identity,
            "state": "research only",
            "reason": quote_gate(underlying, option, now),
            "as_of": option.received_at.isoformat(),
            "display_at": option.received_at.astimezone(DISPLAY_ZONE).isoformat(),
            "bid": bid,
            "ask": ask,
            "midpoint": option.midpoint,
            "return_pct": round((bid / position.entry_cost - 1) * 100, 4)
            if bid is not None and bid > 0
            else None,
            "contract_value": round(bid * position.multiplier, 4) if bid is not None else None,
            "position_value": round(bid * position.multiplier * position.quantity, 4)
            if bid is not None
            else None,
            "source": "Tradier",
            "source_environment": option.environment,
            "bid_at": option.bid_at.isoformat() if option.bid_at else None,
            "ask_at": option.ask_at.isoformat() if option.ask_at else None,
            "trade_at": option.trade_at.isoformat() if option.trade_at else None,
            "provider_greeks": {
                "values": option.raw.get("greeks"),
                "as_of": option.greek_at.isoformat() if option.greek_at else "unavailable",
                "label": "ORATS provider comparison, not local Greeks",
            },
        }
        try:
            cutoff = self.exchange.option_close(position.symbol, position.expiry, expiry=True)
        except CalendarUnavailable as error:
            result.update(state="unavailable", reason=str(error))
            return result
        years = years_remaining(now, cutoff)
        if years == 0:
            if underlying.last is None or underlying.last <= 0:
                result.update(
                    state="expired", reason="IV/Greeks unavailable; terminal payoff needs spot"
                )
                return result
            result.update(
                state="expired",
                reason="terminal payoff only; IV/Greeks unavailable",
                terminal_payoff=max(
                    0,
                    underlying.last - position.strike
                    if position.side == "call"
                    else position.strike - underlying.last,
                ),
            )
            return result
        if underlying.last is None or underlying.last <= 0 or option.midpoint is None:
            result.update(
                state="unavailable", reason="positive synchronized market prices unavailable"
            )
            return result
        iv = implied_volatility(
            position.side,
            option.midpoint,
            underlying.last,
            position.strike,
            years,
            assumptions.rate,
            assumptions.dividend_yield,
        )
        if iv.value is None:
            result.update(state="unavailable", reason=iv.reason)
            return result
        model = greeks(
            position.side,
            underlying.last,
            position.strike,
            years,
            iv.value,
            assumptions.rate,
            assumptions.dividend_yield,
        )
        if model is None:
            result.update(state="unavailable", reason="local Greeks unavailable")
            return result
        shelf = position.shelf
        stored_scan = self.store.document("scan", position.symbol)
        if shelf is None and stored_scan:
            shelf_values = json.loads(stored_scan).get("shelves", {}).get("levels", [])
            if shelf_values:
                shelf = float(shelf_values[0])
        projections = scenarios(
            position.side,
            underlying.last,
            position.strike,
            iv.value,
            now,
            cutoff,
            rate=assumptions.rate,
            dividend=assumptions.dividend_yield,
            trading_sessions=position.projection == "trading",
            shelf=shelf,
        )
        result.update(
            model=MODEL,
            iv=iv.value,
            greeks=asdict(model),
            scenarios=jsonable_encoder([asdict(item) for item in projections]),
            rate=assumptions.rate,
            dividend_yield=assumptions.dividend_yield,
            assumption_source=assumptions.source,
            assumption_at=assumptions.checked_at.isoformat(),
            expiry_at=cutoff.isoformat(),
        )
        if result["reason"] is None:
            result["reason"] = (
                "fresh quote inputs; European-model approximation"
                if capability_valid(self.store, self.config)
                else "production capability unverified; research estimates only"
            )
        return result

    async def poll_positions(self, now: datetime) -> None:
        """Batch position quotes once; no replay of previous clock ticks."""
        rows = self.store.rows("SELECT * FROM positions WHERE closed=0")
        if not rows:
            return
        positions = [(row["id"], Position.model_validate_json(row["body"])) for row in rows]
        symbols = sorted({value for _, p in positions for value in (p.symbol, p.contract)})
        quotes: dict[str, Quote] = {}
        try:
            for index in range(0, len(symbols), 100):
                batch = await self.provider.quotes(symbols[index : index + 100])
                quotes.update({quote.symbol: quote for quote in batch})
        except MarketError as error:
            for key, position in positions:
                self.unavailable(key, position, now, error.code)
            raise
        verified = capability_valid(self.store, self.config)
        for key, position in positions:
            underlying, option = quotes[position.symbol], quotes[position.contract]
            self.store.put_document(
                "analysis", key, self.analyze(position, underlying, option, self.provider.clock())
            )
            evaluate_position(
                self.store,
                key,
                underlying,
                option,
                self.provider.clock(),
                self.config,
                self.exchange,
                verified=verified,
            )

    async def scan_symbol(self, symbol: str, now: datetime, *, daily: bool) -> None:
        """Capture bounded per-symbol research and only comparable validated daily IV."""
        assumptions = self.assumptions(now)
        inputs = self.scan_inputs(symbol)
        strategy = Strategy.model_validate_json(inputs["strategy"] or Strategy().model_dump_json())
        try:
            self.exchange.option_close(symbol, now.astimezone(NEW_YORK).date())
        except CalendarUnavailable as error:
            self.store.put_document(
                "scan",
                symbol,
                {
                    "at": now.isoformat(),
                    "eligible": False,
                    "reason": str(error),
                    "filters": [],
                    "candidates": [],
                },
            )
            return
        underlying = (await self.provider.quotes([symbol]))[0]
        if underlying.last is None or underlying.last <= 0:
            self.store.put_document(
                "scan",
                symbol,
                {
                    "at": now.isoformat(),
                    "eligible": False,
                    "reason": "underlying trade unavailable",
                    "filters": [],
                    "candidates": [],
                },
            )
            return
        raw_history = await self.provider.history(
            symbol, now.date() - timedelta(days=180), now.date()
        )
        consistency = inputs["history"]
        inconsistent = bool(consistency and json.loads(consistency).get("inconsistent"))
        history = normalize_history(
            raw_history, now.astimezone(NEW_YORK).date(), inconsistent=inconsistent
        )
        expirations = await self.provider.expirations(symbol)
        target = now + timedelta(days=30)
        supported = []
        for expiry in expirations:
            try:
                cutoff = self.exchange.option_close(symbol, expiry, expiry=True)
            except CalendarUnavailable:
                continue
            if cutoff > now:
                supported.append((cutoff, expiry))
        before = [item for item in supported if item[0] <= target]
        after = [item for item in supported if item[0] >= target]
        selected = {
            expiry
            for _, expiry in ([max(before)] if before else []) + ([min(after)] if after else [])
        }
        selected.update(
            expiry
            for _, expiry in supported
            if strategy.min_dte <= (expiry - now.date()).days <= strategy.max_dte
        )
        options = []
        for expiry in sorted(selected):
            chain = await self.provider.chain(symbol, expiry)
            options.extend(chain)
        checked_at = self.provider.clock()
        points = []
        for option in options:
            if (
                option.side != "call"
                or option.strike is None
                or option.midpoint is None
                or option.expiry is None
                or quote_gate(underlying, option, checked_at) is not None
            ):
                continue
            cutoff = self.exchange.option_close(symbol, option.expiry, expiry=True)
            iv = implied_volatility(
                "call",
                option.midpoint,
                underlying.last,
                option.strike,
                years_remaining(checked_at, cutoff),
                assumptions.rate,
                assumptions.dividend_yield,
            )
            if iv.value is not None:
                points.append(
                    TenorIV(
                        cutoff,
                        option.strike,
                        option.symbol,
                        iv.value,
                        {
                            "underlying": underlying.raw,
                            "option": option.raw,
                            "underlying_received_at": underlying.received_at.isoformat(),
                            "option_received_at": option.received_at.isoformat(),
                            "calculated_at": checked_at.isoformat(),
                            "cutoff_method": CUTOFF_METHOD,
                            "assumptions": assumptions.model_dump(mode="json"),
                        },
                    )
                )
        comparable = constant_maturity(points, underlying.last, checked_at)
        verified = capability_valid(self.store, self.config)
        session = self.exchange.session(checked_at.astimezone(NEW_YORK).date())
        captured = False
        if daily and verified and session and session.scan_at <= checked_at < session.closes:
            captured = save_daily_iv(self.store, symbol, comparable, checked_at)
        prior = [
            IVObservation(datetime.fromisoformat(row["session"]).date(), row["iv"], row["method"])
            for row in self.store.rows(
                "SELECT session,iv,method FROM iv_observations WHERE symbol=? AND method=? "
                "ORDER BY session",
                (symbol, IV_METHOD),
            )
        ]
        coverage = self.store.document("coverage", symbol + ":" + IV_METHOD)
        coverage_start = (
            datetime.fromisoformat(json.loads(coverage)["start"]).date() if coverage else None
        )
        context = iv_context(
            prior, comparable.iv, checked_at, self.exchange, coverage_start=coverage_start
        )
        earnings_json = inputs["earnings"]
        earnings = Earnings.model_validate_json(earnings_json) if earnings_json else None
        scan = screen(
            underlying,
            options,
            history,
            context,
            earnings,
            checked_at,
            assumptions,
            strategy,
            self.exchange,
            production_capability=verified,
        )
        rv20, rv20_reason = realized_volatility(history, 20)
        rv60, rv60_reason = realized_volatility(history, 60)
        candidates = {candidate.contract for candidate in scan.candidates}
        stamps = [
            stamp
            for quote in [
                underlying,
                *(option for option in options if option.symbol in candidates),
            ]
            for stamp in (quote.bid_at, quote.ask_at, quote.trade_at, quote.received_at)
            if stamp is not None
        ]
        result = {
            **asdict(scan),
            "inputs": inputs,
            "valid_until": min(stamps) + timedelta(seconds=120) if stamps else None,
            "context": asdict(context),
            "history": history.rejection or history.adjustment,
            "shelves": asdict(volume_shelves(history, underlying.last)),
            "rv20": rv20,
            "rv20_reason": rv20_reason,
            "rv60": rv60,
            "rv60_reason": rv60_reason,
            "searched_expirations": [expiry.isoformat() for expiry in sorted(selected)],
            "current_iv": comparable.iv,
            "iv_reason": comparable.reason,
            "daily_capture": captured,
        }
        self.store.put_document("scan", symbol, jsonable_encoder(result))
