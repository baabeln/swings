"""Transactional rule episodes and immutable outbox creation, separate from delivery."""

import json
import re
import sqlite3
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial

from swings.calendar import NEW_YORK, CalendarUnavailable, Exchange, quote_gate
from swings.config import Config
from swings.market import Quote
from swings.models import AnyPosition, CoveredCall, Position, VerticalSpread, parse_position
from swings.pricing import credit_levels, position_levels
from swings.state import Store, encode


@dataclass(frozen=True)
class Evaluation:
    """An evaluation exposes why price monitoring could not run."""

    events: int
    price_reason: str | None


UUID_PATH = r"/(?:tickets|positions)/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"


def app_link(config: Config) -> str:
    """The static application origin that alerts may link to."""
    return (
        "https://swings-staging.abelnhome.com"
        if config.environment == "staging"
        else "https://swings.abelnhome.com"
    )


def sanitize_text(text: str, *, app_link: str) -> str:
    """Neutralize mentions and non-application links, remove controls and cap UTF-16 units."""
    allowed = re.compile(re.escape(app_link) + f"(?:{UUID_PATH})?")
    clean = "".join(
        char
        for char in text
        if (char >= " " or char == "\n") and not (0xD800 <= ord(char) <= 0xDFFF)
    )
    clean = re.sub(
        r"(?i)\b(?:[a-z][a-z0-9+.-]*://|www\.|discord\.gg/)\S+",
        lambda match: match[0] if allowed.fullmatch(match[0]) else "[link removed]",
        clean,
    )
    clean = re.sub(r"@(?!\u200b)", "@\u200b", clean)
    units, output = 0, []
    for char in clean:
        units += 2 if ord(char) > 0xFFFF else 1
        if units > 1800:
            break
        output.append(char)
    return "".join(output)


def _transition(
    connection: sqlite3.Connection,
    *,
    key: str,
    version: int,
    position: AnyPosition,
    rule: str,
    condition: bool,
    recovered: bool,
    threshold: float,
    observed: float,
    now: datetime,
    as_of: datetime,
    config: Config,
) -> int:
    prior = connection.execute(
        "SELECT * FROM rule_state WHERE position_id=? AND version=? AND rule=?",
        (key, version, rule),
    ).fetchone()
    armed = bool(prior["armed"]) if prior else True
    episode = int(prior["episode"]) if prior else 0
    if not armed and recovered and rule != "dte":
        armed = True
    count = 0
    if armed and condition:
        episode += 1
        event_id = f"{config.environment}:{uuid.uuid4()}"
        expires = now + timedelta(hours=24) if rule == "dte" else now + timedelta(minutes=30)
        observation = "current condition" if prior is None else "crossing"
        link = app_link(config)
        target = link if isinstance(position, Position) else f"{link}/positions/{key}"
        text = sanitize_text(
            f"{position.label}: "
            f"{rule} {observation}; threshold {threshold:g}, indicative observed {observed:g}. "
            f"Tradier as-of {as_of.isoformat()}. Research alert, not an order. {target}",
            app_link=link,
        )
        body = encode(
            {
                "schema_version": 1,
                "event_id": event_id,
                "occurred_at": now.isoformat(),
                "expires_at": expires.isoformat(),
                "environment": config.environment,
                "text": text,
            }
        )
        connection.execute(
            "INSERT INTO outbox(event_id,position_id,version,rule,episode,body,"
            "created_at,expires_at,next_attempt) VALUES(?,?,?,?,?,?,?,?,?)",
            (
                event_id,
                key,
                version,
                rule,
                episode,
                body,
                now.isoformat(),
                expires.isoformat(),
                now.isoformat(),
            ),
        )
        armed, count = False, 1
    connection.execute(
        "INSERT INTO rule_state VALUES(?,?,?,?,?,?) ON CONFLICT(position_id,version,rule) "
        "DO UPDATE SET episode=excluded.episode,armed=excluded.armed,"
        "last_observed=excluded.last_observed",
        (key, version, rule, episode, int(armed), now.isoformat()),
    )
    return count


def enqueue_ticket(
    connection: sqlite3.Connection,
    *,
    ticket_id: str,
    summary: str,
    now: datetime,
    expires: datetime,
    config: Config,
) -> str:
    """Insert one deduplicated ENTRY_READY outbox event inside the ticket transaction."""
    event_id = f"{config.environment}:{uuid.uuid4()}"
    link = app_link(config)
    text = sanitize_text(
        f"ENTRY_READY {summary}. Research ticket, not an order; verify in the broker. "
        f"{link}/tickets/{ticket_id}",
        app_link=link,
    )
    body = encode(
        {
            "schema_version": 1,
            "event_id": event_id,
            "occurred_at": now.isoformat(),
            "expires_at": expires.isoformat(),
            "environment": config.environment,
            "text": text,
        }
    )
    connection.execute(
        "INSERT INTO outbox(event_id,ticket_id,rule,body,created_at,expires_at,next_attempt) "
        "VALUES(?,?,'entry_ready',?,?,?,?)",
        (event_id, ticket_id, body, now.isoformat(), expires.isoformat(), now.isoformat()),
    )
    return event_id


def evaluate_position(
    store: Store,
    key: str,
    underlying: Quote | None,
    option: Quote | None,
    now: datetime,
    config: Config,
    exchange: Exchange,
    *,
    verified: bool,
    reminders_only: bool = False,
    legs: Mapping[str, Quote] | None = None,
) -> Evaluation:
    """Commit valid current-condition/crossing transitions with their outbox insertion.

    Single-leg positions take their quote as ``option``; multi-leg positions take ``legs``
    keyed by OCC contract, and every leg must pass the same quote gate.
    """
    events = 0
    price_reason = None
    with store.transaction() as connection:
        row = connection.execute("SELECT * FROM positions WHERE id=?", (key,)).fetchone()
        if row is None or row["closed"]:
            return Evaluation(0, "position missing or closed")
        position = parse_position(row["body"])
        if not position.rules.enabled:
            return Evaluation(0, "position rules disabled")
        quotes = (
            [option]
            if isinstance(position, Position)
            else [(legs or {}).get(contract) for contract in position.legs]
        )
        try:
            cutoff = exchange.option_close(position.symbol, position.expiry, expiry=True)
        except CalendarUnavailable as error:
            return Evaluation(0, str(error))
        if now >= cutoff:
            return Evaluation(0, "expired position; price monitoring unavailable")
        rules = position.rules
        version = int(row["version"])
        transition = partial(
            _transition,
            connection,
            key=key,
            version=version,
            position=position,
            now=now,
            config=config,
        )
        dte = (position.expiry - now.astimezone(NEW_YORK).date()).days
        events += transition(
            rule="dte",
            condition=0 <= dte <= rules.dte_days,
            recovered=False,
            threshold=float(rules.dte_days),
            observed=float(dte),
            as_of=now,
        )
        if reminders_only:
            return Evaluation(events, "local DTE-only evaluation")
        if not verified:
            price_reason = "production-data capability unverified"
        elif not exchange.is_open(now, position.symbol):
            price_reason = "supported regular session closed"
        elif underlying is None or any(quote is None for quote in quotes):
            price_reason = (
                "current quote pair unavailable"
                if isinstance(position, Position)
                else "current leg quotes unavailable"
            )
        elif any(
            quote is not None and quote.symbol != contract
            for quote, contract in zip(quotes, position.legs, strict=True)
        ):
            price_reason = "position/quote contract mismatch"
        elif any(quote is not None and quote.environment != "production" for quote in quotes):
            price_reason = "production data unavailable"
        else:
            price_reason = next(
                (
                    reason
                    for quote in quotes
                    if quote is not None
                    and (reason := quote_gate(underlying, quote, now)) is not None
                ),
                None,
            )
        if price_reason is None:
            assert underlying is not None
            gated = [quote for quote in quotes if quote is not None]
            events += _price_rules(position, underlying, gated, transition, now)
        prior_monitor = connection.execute(
            "SELECT body FROM documents WHERE kind='monitor' AND key=?", (key,)
        ).fetchone()
        last_usable = (
            json.loads(prior_monitor["body"]).get("last_usable") if prior_monitor else None
        )
        connection.execute(
            "INSERT INTO documents VALUES('monitor',?,?) ON CONFLICT(kind,key) "
            "DO UPDATE SET body=excluded.body",
            (
                key,
                encode(
                    {
                        "checked_at": now.isoformat(),
                        "price_reason": price_reason,
                        "last_usable": now.isoformat() if price_reason is None else last_usable,
                    }
                ).decode(),
            ),
        )
    return Evaluation(events, price_reason)


def _price_rules(
    position: AnyPosition,
    underlying: Quote,
    quotes: list[Quote],
    transition: partial[int],
    now: datetime,
) -> int:
    """Executable-side premium rules per structure, then the underlying technical stop."""
    rules, events = position.rules, 0
    as_of = max((quote.received_at for quote in quotes), default=now)
    if isinstance(position, Position) or (
        isinstance(position, VerticalSpread) and position.direction == "debit"
    ):
        if isinstance(position, Position):
            value, as_of = quotes[0].bid, quotes[0].bid_at or now
        else:
            value = quotes[0].bid - quotes[1].ask  # type: ignore[operator]
        assert value is not None
        first, second, loss = position_levels(
            position.basis,
            first=rules.profit_first,
            second=rules.profit_second,
            loss=rules.loss_fraction,
        )
        recovery = position.basis * rules.hysteresis
        for name, threshold in (("profit_first", first), ("profit_second", second)):
            events += transition(
                rule=name,
                condition=value >= threshold,
                recovered=value <= threshold - recovery,
                threshold=threshold,
                observed=value,
                as_of=as_of,
            )
        events += transition(
            rule="premium_loss",
            condition=value <= loss,
            recovered=value >= loss + recovery,
            threshold=loss,
            observed=value,
            as_of=as_of,
        )
    else:
        if isinstance(position, VerticalSpread):
            close = quotes[1].ask - quotes[0].bid  # type: ignore[operator]
        else:
            close = quotes[0].ask
        assert close is not None
        credit = position.basis
        first, second, loss = credit_levels(
            credit, first=rules.credit_first, second=rules.credit_second, loss=rules.credit_loss
        )
        recovery = credit * rules.hysteresis
        for name, threshold in (("profit_first", first), ("profit_second", second)):
            events += transition(
                rule=name,
                condition=close <= threshold,
                recovered=close >= threshold + recovery,
                threshold=threshold,
                observed=close,
                as_of=as_of,
            )
        events += transition(
            rule="premium_loss",
            condition=close >= loss,
            recovered=close <= loss - recovery,
            threshold=loss,
            observed=close,
            as_of=as_of,
        )
    spot = underlying.last
    if isinstance(position, CoveredCall) and spot is not None and spot > 0:
        level = position.short_strike * 0.99
        events += transition(
            rule="roll",
            condition=spot >= level,
            recovered=spot < level * (1 - rules.hysteresis),
            threshold=level,
            observed=spot,
            as_of=underlying.trade_at or now,
        )
    if rules.technical_stop is not None and spot is not None and spot > 0:
        events += transition(
            rule="underlying_stop",
            condition=spot <= rules.technical_stop,
            recovered=spot >= rules.technical_stop * (1 + rules.hysteresis),
            threshold=rules.technical_stop,
            observed=spot,
            as_of=underlying.trade_at or now,
        )
    return events


def expire_events(store: Store, now: datetime) -> None:
    """Expire unsent events independently of the market polling cadence."""
    with store.transaction() as connection:
        connection.execute(
            "UPDATE outbox SET status='expired',reason='event expired' WHERE expires_at<=? "
            "AND status NOT IN ('delivered','cancelled','expired')",
            (now.isoformat(),),
        )


def event_relevance(
    store: Store, event: sqlite3.Row, now: datetime, exchange: Exchange
) -> str | None:
    """Recheck position/version/expiry immediately before each external send attempt."""
    if datetime.fromisoformat(event["expires_at"]) <= now:
        return "event expired"
    ticket_id = event["ticket_id"]
    if ticket_id is not None:
        tickets = store.rows("SELECT status,expires_at FROM tickets WHERE id=?", (ticket_id,))
        if not tickets or tickets[0]["status"] != "ENTRY_READY":
            return "ticket no longer actionable"
        if datetime.fromisoformat(tickets[0]["expires_at"]) <= now:
            return "ticket expired"
        return None
    if event["position_id"] is None:
        return None
    rows = store.rows("SELECT * FROM positions WHERE id=?", (event["position_id"],))
    if not rows or rows[0]["closed"] or rows[0]["version"] != event["version"]:
        return "position closed, missing or rule version changed"
    position = parse_position(rows[0]["body"])
    if not position.rules.enabled:
        return "position rules disabled"
    try:
        cutoff = exchange.option_close(position.symbol, position.expiry, expiry=True)
    except CalendarUnavailable:
        return "expiry rule unavailable"
    if now >= cutoff:
        return "expired position"
    if (
        event["rule"] == "dte"
        and (position.expiry - now.astimezone(NEW_YORK).date()).days > position.rules.dte_days
    ):
        return "DTE reminder no longer relevant"
    return None
