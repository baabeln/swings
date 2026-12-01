"""Presentation-only number and time formatting for server-rendered pages."""

import math
from collections.abc import Callable
from datetime import datetime
from typing import Any

from swings.calendar import DISPLAY_ZONE

MISSING = "—"


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def money(value: Any, places: int = 2, *, signed: bool = False, exact: bool = False) -> str:
    """Format dollars with the sign before the symbol, e.g. ``-$0.26`` or ``$1,955.00``.

    ``exact`` keeps up to four decimals when the value has them, for user-entered
    sub-cent costs; computed values are rounded to ``places``.
    """
    number = _number(value)
    if number is None:
        return MISSING
    if exact:
        digits = f"{abs(number):.4f}".rstrip("0").split(".")[1]
        places = max(places, len(digits))
    number = round(number, places)
    text = f"{abs(number):,.{places}f}"
    if number < 0:
        return f"-${text}"
    return f"+${text}" if signed and number > 0 else f"${text}"


def fixed(value: Any, places: int = 2) -> str:
    """Format a plain number to a fixed number of decimals."""
    number = _number(value)
    return MISSING if number is None else f"{number:,.{places}f}"


def percent(value: Any, places: int = 2, *, fraction: bool = False, signed: bool = False) -> str:
    """Format a percentage; ``fraction=True`` converts 0.3185 to ``31.85%``."""
    number = _number(value)
    if number is None:
        return MISSING
    number = number * 100 if fraction else number
    return f"{number:+.{places}f}%" if signed else f"{number:.{places}f}%"


def when(value: Any, *, date_only: bool = False) -> str:
    """Render an aware ISO timestamp in the display timezone, e.g. ``Dec 1, 2026 12:39 PM CST``."""
    if value is None or value == "":
        return MISSING
    try:
        stamp = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    except ValueError:
        return str(value)
    if stamp.tzinfo is None and not date_only:
        return str(value)
    local = stamp.astimezone(DISPLAY_ZONE) if stamp.tzinfo is not None else stamp
    day = f"{local:%b} {local.day}, {local.year}"
    if date_only:
        return day
    return f"{day} {local.hour % 12 or 12}:{local:%M %p %Z}"


FILTERS: dict[str, Callable[..., str]] = {
    "money": money,
    "fixed": fixed,
    "percent": percent,
    "when": when,
}
