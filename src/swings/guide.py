"""Copy-ready broker ticket fields; pure text so no order can ever be placed from here."""

from dataclasses import dataclass
from typing import Any

from swings.models import AnyPosition, CoveredCall, Position, VerticalSpread
from swings.pricing import credit_levels, position_levels

TRAIL_FRACTION = 0.12
TRAIL_ARM = "08:35 CT, after opening spreads normalize"


@dataclass(frozen=True)
class Step:
    """One labelled broker field and the value to type or select."""

    field: str
    value: str


@dataclass(frozen=True)
class Guide:
    """An ordered broker entry form plus explanatory notes."""

    title: str
    steps: tuple[Step, ...]
    notes: tuple[str, ...] = ()


def _money(value: float) -> str:
    return f"${value:,.2f}"


def entry_guide(ticket: dict[str, Any]) -> Guide:
    """Fidelity Trader+ entry fields for a long call ENTRY_READY ticket snapshot."""
    candidate = ticket["candidate"]
    return Guide(
        "Fidelity Trader+ Web / mobile: single-leg entry",
        (
            Step("Symbol", ticket["symbol"]),
            Step("Trade", "Options"),
            Step("Action", "Buy to Open"),
            Step("Contract", f"{candidate['expiry']} {candidate['strike']:g} Call"),
            Step("OCC symbol", candidate["contract"]),
            Step("Quantity", "your sized contract count"),
            Step("Order type", "Limit"),
            Step("Limit price", _money(candidate["indicative_entry"])),
            Step("Time in force", "Day"),
        ),
        (
            "The limit is the signal-time midpoint; re-check the live quote before sending.",
            "Swings never places orders. Log the actual fill below so monitoring uses your cost.",
        ),
    )


def structure_entry_guide(position: VerticalSpread | CoveredCall) -> Guide:
    """Multi-leg entry fields; Fidelity verticals are entered as one strategy order."""
    if isinstance(position, VerticalSpread):
        side = position.side.capitalize()
        expiry = position.expiry.isoformat()
        if position.direction == "credit":
            legs = (
                Step("Leg 1", f"Sell to Open {expiry} {position.short_strike:g} {side}"),
                Step("Leg 2", f"Buy to Open {expiry} {position.long_strike:g} {side}"),
                Step("Order type", "Net Credit"),
            )
        else:
            legs = (
                Step("Leg 1", f"Buy to Open {expiry} {position.long_strike:g} {side}"),
                Step("Leg 2", f"Sell to Open {expiry} {position.short_strike:g} {side}"),
                Step("Order type", "Net Debit"),
            )
        return Guide(
            "Fidelity Trader+ Web / mobile: vertical spread entry",
            (
                Step("Symbol", position.symbol),
                Step("Strategy", "Vertical"),
                *legs,
                Step("Quantity", str(position.quantity)),
                Step("Limit price", _money(position.net_premium)),
                Step("Time in force", "Day"),
            ),
            ("Both legs must fill together; never leg in one side at a time.",),
        )
    return Guide(
        "Fidelity Trader+ Web / mobile: covered call entry",
        (
            Step("Symbol", position.symbol),
            Step("Trade", "Options"),
            Step("Action", "Sell to Open"),
            Step("Contract", f"{position.expiry} {position.short_strike:g} Call"),
            Step("Quantity", str(position.contracts)),
            Step("Order type", "Limit"),
            Step("Limit price", _money(position.credit_received)),
            Step("Time in force", "Day"),
        ),
        (f"Requires {position.contracts * 100} shares held; you hold {position.shares_held}.",),
    )


def exit_guide(position: AnyPosition) -> Guide:
    """Exit fields recomputed from the logged actual entry, never from model prices."""
    rules = position.rules
    stop = rules.technical_stop
    floor_note = (
        f"Underlying technical invalidation: {position.symbol} at or below {_money(stop)}."
        if stop is not None
        else "No underlying technical stop is saved for this position."
    )
    if isinstance(position, Position) or (
        isinstance(position, VerticalSpread) and position.direction == "debit"
    ):
        first, second, loss = position_levels(
            position.basis,
            first=rules.profit_first,
            second=rules.profit_second,
            loss=rules.loss_fraction,
        )
        single = isinstance(position, Position)
        trail = round(position.basis * TRAIL_FRACTION, 2)
        steps = [
            Step("Profit exit 1", f"Sell to Close, Limit {_money(first)}"),
            Step("Profit exit 2", f"Sell to Close, Limit {_money(second)}"),
            Step("Time in force", "GTC" if single else "Day (multi-leg)"),
            Step("Option stop-limit", f"trigger {_money(loss)}, limit {_money(loss * 0.95)}"),
        ]
        notes = [floor_note]
        if single:
            steps.append(Step("Fidelity mobile trailing stop ($)", _money(trail)))
            notes.append(f"Arm the dollar trailing stop only after {TRAIL_ARM}.")
        notes.append("Stop orders can gap through their limit; alerts do not cap loss.")
        return Guide("Exit plan from your actual entry", tuple(steps), tuple(notes))
    first, second, loss = credit_levels(
        position.basis, first=rules.credit_first, second=rules.credit_second, loss=rules.credit_loss
    )
    steps = [
        Step("Profit exit 1", f"Buy to Close, Limit {_money(first)} (net debit)"),
        Step("Profit exit 2", f"Buy to Close, Limit {_money(second)} (net debit)"),
        Step("Time in force", "Day" if isinstance(position, VerticalSpread) else "GTC"),
        Step("Loss review", f"debit to close at or above {_money(loss)}"),
    ]
    notes = [floor_note]
    if isinstance(position, CoveredCall):
        roll = _money(position.short_strike * 0.99)
        steps.append(Step("Roll review", f"{position.symbol} at or above {roll}"))
        notes.append("Roll or close before assignment risk; the DTE reminder also applies.")
    return Guide("Exit plan from your actual credit", tuple(steps), tuple(notes))
