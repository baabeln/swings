"""Small synthetic test values; never inherit live application credentials."""

from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from argon2 import PasswordHasher

from swings.calendar import Exchange
from swings.config import Config
from swings.market import Quote, normalize_quote
from swings.pricing import price, years_remaining


@pytest.fixture
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Config:
    """Provide isolated configuration without provider credentials or enabled work."""
    for name in (
        "TRADIER_API_KEY",
        "SWINGS_HERMES_HMAC_SECRET",
        "SWINGS_POLLING_ENABLED",
        "SWINGS_NOTIFICATIONS_ENABLED",
    ):
        monkeypatch.delenv(name, raising=False)
    return Config(
        password_hash=PasswordHasher().hash("synthetic-test-password"),
        session_secret="synthetic-session-secret-not-for-use",
        data_dir=tmp_path,
    )


@pytest.fixture
def quote_pair(config: Config) -> Callable[..., tuple[Quote, Quote]]:
    """Build timestamped synthetic standard quotes, never example holdings."""

    def build(*, now: datetime | None = None, **changes: object) -> tuple[Quote, Quote]:
        now = now or datetime(2026, 11, 30, 18, tzinfo=UTC)
        stamp = now.timestamp() * 1000
        underlying = {
            "symbol": "SPY",
            "bid": 99.99,
            "ask": 100.01,
            "last": 100,
            "bid_date": stamp,
            "ask_date": stamp,
            "trade_date": stamp,
        }
        cutoff = Exchange().option_close("SPY", date(2026, 12, 30), expiry=True)
        premium = price("call", 100, 98, years_remaining(now, cutoff), 0.3)
        option = {
            "symbol": "SPY261230C00098000",
            "underlying": "SPY",
            "root_symbol": "SPY",
            "option_type": "call",
            "strike": 98,
            "expiration_date": "2026-12-30",
            "contract_size": 100,
            "bid": premium - 0.02,
            "ask": premium + 0.02,
            "last": premium,
            "bid_date": stamp,
            "ask_date": stamp,
            "trade_date": stamp,
        }
        option.update(changes)
        return normalize_quote(underlying, config, now), normalize_quote(option, config, now)

    return build
