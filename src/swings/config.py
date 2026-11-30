"""Validated runtime configuration; secrets never participate in representations."""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Self, cast
from urllib.parse import urlsplit

from argon2 import extract_parameters
from argon2.exceptions import InvalidHashError

TRADIER_ORIGINS = ("https://api.tradier.com/v1", "https://sandbox.tradier.com/v1")
Environment = Literal["production", "staging", "development"]


def _boolean(values: dict[str, str], name: str) -> bool:
    value = values.get(name, "false").lower()
    if value not in {"true", "false"}:
        raise ValueError(f"{name} must be true or false")
    return value == "true"


@dataclass(frozen=True)
class Config:
    """Validated settings, loaded explicitly by the entry point."""

    password_hash: str = field(repr=False)
    session_secret: str = field(repr=False)
    environment: Environment = "development"
    data_dir: Path = Path("/data")
    port: int = 8080
    tradier_key: str = field(default="", repr=False)
    tradier_origin: str = TRADIER_ORIGINS[0]
    polling_enabled: bool = False
    notifications_enabled: bool = False
    polling_minutes: int = 10
    requests_per_minute: int = 20
    hermes_url: str = ""
    hermes_secret: str = field(default="", repr=False)
    hermes_ca_file: str | None = None

    def __post_init__(self) -> None:
        try:
            extract_parameters(self.password_hash)
        except (InvalidHashError, ValueError):
            raise ValueError(
                "SWINGS_PASSWORD_HASH must be an Argon2 hash; use swings password"
            ) from None
        if len(self.session_secret) < 32:
            raise ValueError("SWINGS_SESSION_SECRET must contain at least 32 characters")
        if self.environment not in {"production", "staging", "development"}:
            raise ValueError("SWINGS_ENV must be production, staging or development")
        if self.tradier_origin not in TRADIER_ORIGINS:
            raise ValueError("TRADIER_API_BASE_URL must use a documented Tradier origin")
        if not 1 <= self.port <= 65535:
            raise ValueError("PORT must be between 1 and 65535")
        if not 5 <= self.polling_minutes <= 15:
            raise ValueError("SWINGS_POLLING_MINUTES must be between 5 and 15")
        if not 1 <= self.requests_per_minute <= 20:
            raise ValueError("SWINGS_REQUESTS_PER_MINUTE must be between 1 and 20")
        if self.hermes_url:
            url = urlsplit(self.hermes_url)
            route = "swings-alerts-staging" if self.environment == "staging" else "swings-alerts"
            if (
                url.scheme != "https"
                or not url.hostname
                or url.username
                or url.password
                or url.query
                or url.fragment
                or url.path != f"/webhooks/{route}"
                or self.environment == "development"
            ):
                raise ValueError("SWINGS_HERMES_URL must be the tier-specific HTTPS webhook")
        if self.notifications_enabled and (not self.hermes_url or len(self.hermes_secret) < 32):
            raise ValueError(
                "Notifications require a tier-specific URL and 32-character HMAC secret"
            )
        if self.hermes_ca_file and not Path(self.hermes_ca_file).is_file():
            raise ValueError("SWINGS_HERMES_CA_FILE must name an operator-provided CA file")

    @classmethod
    def from_env(cls, values: dict[str, str] | None = None) -> Self:
        """Load only Swings runtime values, never another application's files."""
        env = dict(os.environ) if values is None else values
        try:
            return cls(
                password_hash=env.get("SWINGS_PASSWORD_HASH", ""),
                session_secret=env.get("SWINGS_SESSION_SECRET", ""),
                environment=cast(Environment, env.get("SWINGS_ENV", "development")),
                data_dir=Path(env.get("SWINGS_DATA_DIR", "/data")),
                port=int(env.get("PORT", "8080")),
                tradier_key=env.get("TRADIER_API_KEY", ""),
                tradier_origin=env.get("TRADIER_API_BASE_URL", TRADIER_ORIGINS[0]).rstrip("/"),
                polling_enabled=_boolean(env, "SWINGS_POLLING_ENABLED"),
                notifications_enabled=_boolean(env, "SWINGS_NOTIFICATIONS_ENABLED"),
                polling_minutes=int(env.get("SWINGS_POLLING_MINUTES", "10")),
                requests_per_minute=int(env.get("SWINGS_REQUESTS_PER_MINUTE", "20")),
                hermes_url=env.get("SWINGS_HERMES_URL", ""),
                hermes_secret=env.get("SWINGS_HERMES_HMAC_SECRET", ""),
                hermes_ca_file=env.get("SWINGS_HERMES_CA_FILE") or None,
            )
        except ValueError as exc:
            if str(exc).startswith("invalid literal"):
                raise ValueError("PORT and polling/request intervals must be integers") from None
            raise
