"""Realized-trade journal math; pure functions over logged entry and exit prices."""

import math
from dataclasses import dataclass
from typing import Any

from swings.models import AnyPosition, VerticalSpread


def realized(position: AnyPosition, exit_price: float) -> dict[str, Any]:
    """Realized dollars and percent from the logged entry and the actual per-share exit.

    Long options and debit spreads profit when they are sold above cost; credit spreads and
    covered calls profit when they are bought back below the credit received.
    """
    if not math.isfinite(exit_price) or exit_price < 0:
        raise ValueError("Exit price must be finite and nonnegative")
    debit = position.structure == "long" or (
        isinstance(position, VerticalSpread) and position.direction == "debit"
    )
    size = position.multiplier * position.size
    per_share = exit_price - position.basis if debit else position.basis - exit_price
    return {
        "structure": position.structure,
        "label": position.label,
        "direction": "debit" if debit else "credit",
        "entry": position.basis,
        "exit": exit_price,
        "contracts": position.size,
        "multiplier": position.multiplier,
        "dollars": round(per_share * size, 2),
        "return_pct": round(per_share / position.basis * 100, 4),
    }


@dataclass(frozen=True)
class Summary:
    """Closed-trade statistics; empty journals report no statistics rather than zeros."""

    trades: int
    win_rate: float | None
    average_winner_pct: float | None
    average_loser_pct: float | None
    expectancy_pct: float | None
    total_dollars: float
    projected_pct: float | None


def summarize(trades: list[dict[str, Any]]) -> Summary:
    """Win rate, average winner/loser and per-trade expectancy, with model comparison."""
    returns = [float(trade["return_pct"]) for trade in trades]
    winners = [value for value in returns if value > 0]
    losers = [value for value in returns if value <= 0]
    projected = [
        float(trade["projected_pct"]) for trade in trades if trade.get("projected_pct") is not None
    ]
    count = len(returns)
    return Summary(
        trades=count,
        win_rate=len(winners) / count if count else None,
        average_winner_pct=sum(winners) / len(winners) if winners else None,
        average_loser_pct=sum(losers) / len(losers) if losers else None,
        expectancy_pct=sum(returns) / count if count else None,
        total_dollars=round(sum(float(trade["dollars"]) for trade in trades), 2),
        projected_pct=sum(projected) / len(projected) if projected else None,
    )
