"""Multi-leg structures, entry tickets and their transactional outbox semantics."""

import json
from datetime import UTC, date, datetime, timedelta

import pytest
from pydantic import ValidationError

from swings.calendar import Exchange
from swings.config import Config
from swings.guide import entry_guide, exit_guide, structure_entry_guide
from swings.journal import realized, summarize
from swings.models import CoveredCall, Position, VerticalSpread, parse_position
from swings.monitor import (
    app_link,
    enqueue_ticket,
    evaluate_position,
    event_relevance,
    sanitize_text,
)
from swings.pricing import credit_levels, greeks, spread_greeks, years_remaining
from swings.state import Store, insert_ticket

NOW = datetime(2026, 11, 30, 18, tzinfo=UTC)
UUID = "123e4567-e89b-42d3-a456-426614174000"


def _put_spread(**changes: object) -> VerticalSpread:
    values: dict[str, object] = {
        "symbol": "SPY",
        "expiry": date(2026, 12, 30),
        "side": "put",
        "long_strike": 90,
        "short_strike": 95,
        "quantity": 2,
        "net_premium": 2.0,
    }
    return VerticalSpread(**(values | changes))


def _long() -> Position:
    return Position(
        symbol="SPY",
        contract="SPY261230C00098000",
        side="call",
        strike=98,
        expiry=date(2026, 12, 30),
        quantity=1,
        entry_cost=10,
    )


def test_structure_validation_dispatch_and_payoff_bounds() -> None:
    spread = _put_spread()
    assert spread.direction == "credit" and spread.width == 5
    assert spread.legs == ("SPY261230P00090000", "SPY261230P00095000")
    assert spread.max_profit == pytest.approx(2) and spread.max_loss == pytest.approx(3)
    debit = _put_spread(side="call", net_premium=1.5)
    assert debit.direction == "debit" and debit.max_loss == pytest.approx(1.5)
    for bad in ({"long_strike": 96}, {"net_premium": 5.0}, {"net_premium": 0.0}):
        with pytest.raises(ValidationError):
            _put_spread(**bad)
    with pytest.raises(ValidationError, match="cover"):
        CoveredCall(
            symbol="SPY",
            expiry=date(2026, 12, 30),
            short_strike=105,
            contracts=2,
            shares_held=150,
            share_cost_basis=90,
            credit_received=1.2,
        )
    assert parse_position(spread.model_dump_json()) == spread
    assert parse_position(_long().model_dump_json()) == _long()
    with pytest.raises(ValueError):
        parse_position('{"structure":"iron_condor"}')


def test_bull_put_net_greek_signs_and_credit_levels() -> None:
    years = years_remaining(NOW, NOW + timedelta(days=30))
    long_leg = greeks("put", 100, 90, years, 0.30)
    short_leg = greeks("put", 100, 95, years, 0.30)
    net = spread_greeks(long_leg, short_leg)
    assert net.delta > 0 and net.theta_per_day > 0 and net.vega_per_point < 0
    assert credit_levels(2.0) == (1.0, 0.5, 4.0)
    with pytest.raises(ValueError):
        credit_levels(2.0, first=0.2, second=0.5)


def test_credit_spread_and_covered_call_rules_use_executable_legs(
    config: Config, quote_pair
) -> None:
    store = Store(config.data_dir / "structures.db")
    key = store.save_position(_put_spread(), NOW)
    underlying, long_put = quote_pair(
        symbol="SPY261230P00090000", option_type="put", strike=90, bid=0.30, ask=0.35
    )
    _, short_put = quote_pair(
        symbol="SPY261230P00095000", option_type="put", strike=95, bid=1.15, ask=1.20
    )
    legs = {long_put.symbol: long_put, short_put.symbol: short_put}
    missing = evaluate_position(
        store, key, underlying, None, NOW, config, Exchange(), verified=True, legs={}
    )
    assert missing.price_reason == "current leg quotes unavailable" and missing.events == 0
    # close debit = short ask - long bid = 0.90 <= 50% of the 2.00 credit
    result = evaluate_position(
        store, key, underlying, None, NOW, config, Exchange(), verified=True, legs=legs
    )
    assert result.events == 1
    assert [row["rule"] for row in store.rows("SELECT rule FROM outbox")] == ["profit_first"]

    covered = CoveredCall(
        symbol="SPY",
        expiry=date(2026, 12, 30),
        short_strike=101,
        contracts=1,
        shares_held=100,
        share_cost_basis=90,
        credit_received=2.0,
    )
    call_key = store.save_position(covered, NOW)
    _, short_call = quote_pair(symbol=covered.short_contract, strike=101, bid=1.70, ask=1.75)
    roll = evaluate_position(
        store,
        call_key,
        underlying,
        None,
        NOW,
        config,
        Exchange(),
        verified=True,
        legs={short_call.symbol: short_call},
    )
    assert roll.price_reason is None
    rules = {
        row["rule"]
        for row in store.rows("SELECT rule FROM outbox WHERE position_id=?", (call_key,))
    }
    assert rules == {"roll"}
    store.close()


def test_ticket_dedupe_fill_atomicity_dismiss_expire_and_relevance(config: Config) -> None:
    store = Store(config.data_dir / "tickets.db")
    expires = NOW + timedelta(hours=3)
    with store.transaction() as connection:
        ticket = insert_ticket(connection, "SPY", {"symbol": "SPY"}, NOW, expires)
        assert ticket is not None
        assert insert_ticket(connection, "SPY", {"symbol": "SPY"}, NOW, expires) is None
        assert insert_ticket(connection, "AMD", {}, NOW, NOW) is None
        enqueue_ticket(
            connection,
            ticket_id=ticket,
            summary="SPY entry ready",
            now=NOW,
            expires=expires,
            config=config,
        )
    event = store.rows("SELECT * FROM outbox WHERE ticket_id=?", (ticket,))[0]
    assert (
        event["rule"] == "entry_ready" and f"/tickets/{ticket}" in json.loads(event["body"])["text"]
    )
    assert event_relevance(store, event, NOW, Exchange()) is None
    with pytest.raises(ValueError, match="symbol"):
        store.fill_ticket(ticket, _put_spread(symbol="QQQ"), NOW)
    assert store.ticket(ticket)["status"] == "ENTRY_READY" and not store.rows(
        "SELECT * FROM positions"
    )
    position_id = store.fill_ticket(ticket, _long(), NOW)
    row = store.ticket(ticket)
    assert row["status"] == "FILLED" and row["position_id"] == position_id
    with pytest.raises(ValueError, match="not actionable"):
        store.fill_ticket(ticket, _long(), NOW)
    assert len(store.rows("SELECT * FROM positions")) == 1
    assert event_relevance(store, event, NOW, Exchange()) == "ticket no longer actionable"
    with store.transaction() as connection:
        assert insert_ticket(connection, "SPY", {}, NOW, expires) is None
        other = insert_ticket(connection, "AMD", {}, NOW, expires)
        stale = insert_ticket(connection, "QQQ", {}, NOW, NOW + timedelta(minutes=1))
    store.dismiss_ticket(other, NOW)
    with pytest.raises(ValueError):
        store.dismiss_ticket(other, NOW)
    assert store.expire_tickets(NOW + timedelta(minutes=2)) == 1
    assert store.ticket(stale)["status"] == "EXPIRED"
    store.close()


def test_alert_links_only_to_application_ticket_paths(config: Config) -> None:
    link = app_link(config)
    text = f"see {link}/tickets/{UUID} and {link}/admin and https://evil.invalid/x"
    clean = sanitize_text(text, app_link=link)
    assert f"{link}/tickets/{UUID}" in clean
    assert clean.count("[link removed]") == 2


def test_guides_follow_actual_fill_and_journal_math() -> None:
    entry = entry_guide(
        {
            "symbol": "SPY",
            "candidate": {
                "contract": "SPY261230C00098000",
                "expiry": "2026-12-30",
                "strike": 98.0,
                "indicative_entry": 4.1,
            },
        }
    )
    assert any("Buy to Open" in step.value for step in entry.steps)
    position = _long().model_copy(update={"entry_cost": 4.37})
    plan = exit_guide(position)
    assert any(step.value == "$0.52" for step in plan.steps)
    credit = exit_guide(_put_spread())
    assert any("Buy to Close" in step.value for step in credit.steps)
    assert any("Net Credit" in step.value for step in structure_entry_guide(_put_spread()).steps)
    win = realized(_long(), 12.5)
    assert win["dollars"] == pytest.approx(250) and win["return_pct"] == pytest.approx(25)
    loss = realized(_put_spread(), 3.0)
    assert loss["direction"] == "credit" and loss["dollars"] == pytest.approx(-200)
    summary = summarize([win, loss])
    assert summary.win_rate == 0.5 and summary.expectancy_pct == pytest.approx(-12.5)
    assert summary.total_dollars == pytest.approx(50) and summarize([]).win_rate is None
