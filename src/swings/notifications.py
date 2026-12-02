"""Immutable signed delivery with bounded retries and operator-confirmed receiver gates."""

import asyncio
import hashlib
import hmac
import json
import logging
import math
import random
import sqlite3
import ssl
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx

from swings.calendar import Exchange
from swings.config import Config
from swings.monitor import event_relevance, expire_events
from swings.state import Store, encode

logger = logging.getLogger(__name__)
SYNTHETIC_TEXT = "Synthetic integration check; no position data."
_RETRYABLE = ("pending", "retryable", "uncertain")


def configuration_identity(config: Config) -> str:
    """Bind private acceptance to this tier, destination, credentials and trust settings."""
    ca_digest = ""
    if config.hermes_ca_file:
        ca_digest = hashlib.sha256(Path(config.hermes_ca_file).read_bytes()).hexdigest()
    return hmac.new(
        config.session_secret.encode(),
        encode([config.environment, config.hermes_url, config.hermes_secret, ca_digest]),
        hashlib.sha256,
    ).hexdigest()


def acceptance_valid(store: Store, config: Config) -> bool:
    """A deliberate visible-message confirmation is required after configuration changes."""
    raw = store.document("notifications", "acceptance")
    if raw is None:
        return False
    receipt = json.loads(raw)
    return (
        receipt.get("schema_version") == 1
        and receipt.get("identity") == configuration_identity(config)
        and receipt.get("confirmed_visible") is True
        and receipt.get("confirmed_rights") is True
        and receipt.get("confirmed_private_audience") is True
    )


@dataclass(frozen=True)
class Outcome:
    """Only a matching version-one delivered receipt constitutes external delivery."""

    status: str
    reason: str
    retry_after: float = 0


def _retry_after(value: str | None, now: datetime) -> float:
    if value is None:
        return 0
    try:
        seconds = float(value)
    except ValueError:
        try:
            stamp = parsedate_to_datetime(value)
            seconds = (stamp - now).total_seconds() if stamp.tzinfo else 0
        except (ValueError, TypeError, OverflowError):
            return 0
    return max(0, seconds) if math.isfinite(seconds) else 0


class Sender:
    """Own one verified HTTP pool; runtime schedules dispatch separately from market jobs."""

    def __init__(
        self,
        config: Config,
        store: Store,
        exchange: Exchange,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        jitter: Callable[[], float] = random.random,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.config, self.store, self.exchange = config, store, exchange
        self.clock, self.jitter = clock, jitter
        self._lock = asyncio.Lock()
        context = ssl.create_default_context(cafile=config.hermes_ca_file)
        self.client = httpx.AsyncClient(
            verify=context,
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(35, connect=5),
            transport=transport,
        )
        with store.transaction() as connection:
            connection.execute(
                "UPDATE outbox SET status='uncertain',reason='interrupted send; outcome unknown',"
                "next_attempt=? WHERE status='sending'",
                (clock().isoformat(),),
            )
        self._status("disabled" if not config.notifications_enabled else "gated")

    async def close(self) -> None:
        """Close the sender pool only after runtime has stopped its owned send task."""
        await self.client.aclose()

    def _status(self, status: str, reason: str | None = None) -> None:
        self.store.put_document(
            "runtime",
            "sender",
            {"status": status, "reason": reason, "at": self.clock().isoformat()},
        )

    def _suspend(self, reason: str) -> None:
        self.store.put_document(
            "notifications",
            "suspension",
            {"identity": configuration_identity(self.config), "reason": reason},
        )
        self._status("suspended", reason)
        logger.warning("Notification sending suspended; reason=%s", reason)

    async def dispatch(self) -> None:
        """Send a bounded due batch only after explicit configuration-bound acceptance."""
        async with self._lock:
            now = self.clock()
            expire_events(self.store, now)
            if not self.config.notifications_enabled:
                self._status("disabled")
                return
            if not acceptance_valid(self.store, self.config):
                self._status("gated", "receiver contract and visible synthetic acceptance required")
                return
            suspension = self.store.document("notifications", "suspension")
            if suspension:
                saved = json.loads(suspension)
                if saved["identity"] == configuration_identity(self.config):
                    self._status("suspended", saved["reason"])
                    return
            self._status("ready")
            due = self.store.rows(
                "SELECT * FROM outbox WHERE status IN ('pending','retryable','uncertain') "
                "AND next_attempt<=? ORDER BY next_attempt,created_at LIMIT 10",
                (now.isoformat(),),
            )
            for event in due:
                if await self._attempt(event) == "suspended":
                    break

    async def _request(self, event_id: str, body: bytes) -> Outcome:
        signature = hmac.new(self.config.hermes_secret.encode(), body, hashlib.sha256).hexdigest()
        try:
            async with asyncio.timeout(40):
                async with self.client.stream(
                    "POST",
                    self.config.hermes_url,
                    content=body,
                    headers={
                        "Content-Type": "application/json",
                        "X-Webhook-Signature": signature,
                        "X-Request-ID": event_id,
                    },
                ) as response:
                    raw = bytearray()
                    async for chunk in response.aiter_bytes():
                        raw.extend(chunk)
                        if len(raw) > 8192:
                            return Outcome("suspended", "receiver_contract_oversize")
                    delay = _retry_after(response.headers.get("Retry-After"), self.clock())
                    try:
                        payload = json.loads(raw)
                    except (ValueError, UnicodeError):
                        payload = None
                    valid = (
                        isinstance(payload, dict)
                        and type(payload.get("schema_version")) is int
                        and payload["schema_version"] == 1
                        and payload.get("event_id") == event_id
                        and response.headers.get("content-type", "").split(";")[0]
                        == "application/json"
                    )
                    code = response.status_code
                    if code == 200:
                        if (
                            valid
                            and payload.get("status") == "delivered"
                            and isinstance(payload.get("duplicate"), bool)
                        ):
                            return Outcome("delivered", "persisted receiver receipt")
                        return Outcome("suspended", "receiver_contract_mismatch")
                    if code == 202:
                        if valid and payload.get("status") == "pending":
                            return Outcome(
                                "uncertain" if payload.get("uncertain") is True else "pending",
                                "receiver pending; not delivered",
                                delay,
                            )
                        return Outcome("suspended", "receiver_contract_mismatch")
                    if code in {401, 403}:
                        return Outcome("suspended", "receiver_authentication_failed")
                    if 300 <= code < 400 or code in {404, 405}:
                        return Outcome("suspended", "receiver_configuration_failed")
                    if code == 503 and valid and payload.get("status") == "configuration_error":
                        return Outcome("suspended", "receiver_configuration_failed")
                    if code == 410:
                        return Outcome("expired", "receiver rejected expired event")
                    if code in {400, 409, 413, 422}:
                        return Outcome("terminal", f"receiver_validation_{code}")
                    if code == 429:
                        return Outcome("retryable", "receiver_rate_limited", delay)
                    if 500 <= code < 600:
                        if valid and payload.get("status") == "retryable_failure":
                            return Outcome("retryable", "receiver_reported_failure", delay)
                        return Outcome("uncertain", "receiver_unconfirmed", delay)
                    return Outcome("terminal", f"unsupported_receiver_status_{code}")
        except (httpx.HTTPError, TimeoutError) as error:
            cause: BaseException | None = error
            while cause is not None:
                if isinstance(cause, ssl.SSLError):
                    return Outcome("suspended", "receiver_tls_verification_failed")
                cause = cause.__cause__
            logger.warning("Notification transport outcome unknown; type=%s", type(error).__name__)
            return Outcome("uncertain", "transport outcome unknown")

    async def _attempt(self, event: sqlite3.Row) -> str:
        now = self.clock()
        reason = event_relevance(self.store, event, now, self.exchange)
        if reason is not None:
            state = "expired" if "expired" in reason else "cancelled"
            self._finish(event["event_id"], state, reason, now)
            return state
        if int(event["attempts"]) >= 8:
            self._finish(event["event_id"], "dead_letter", "retry limit reached", now)
            return "dead_letter"
        body = bytes(event["body"])
        try:
            payload = json.loads(body)
            if (
                not isinstance(payload, dict)
                or payload.get("event_id") != event["event_id"]
                or payload.get("environment") != self.config.environment
                or not event["event_id"].startswith(self.config.environment + ":")
                or type(payload.get("schema_version")) is not int
                or payload["schema_version"] != 1
                or len(body) > 8192
                or not isinstance(payload.get("text"), str)
                or len(payload["text"].encode("utf-16-le")) > 3600
            ):
                raise ValueError("Invalid immutable event")
        except (ValueError, UnicodeError, TypeError):
            self._finish(event["event_id"], "terminal", "invalid stored event", now)
            return "terminal"
        with self.store.transaction() as connection:
            claimed = connection.execute(
                "UPDATE outbox SET status='sending',attempts=attempts+1,reason=NULL "
                "WHERE event_id=? AND status IN ('pending','retryable','uncertain')",
                (event["event_id"],),
            ).rowcount
        if not claimed:
            return "cancelled"
        try:
            outcome = await self._request(event["event_id"], body)
        except asyncio.CancelledError:
            self._finish(event["event_id"], "uncertain", "interrupted send; outcome unknown", now)
            raise
        now = self.clock()
        state, reason = outcome.status, outcome.reason
        next_attempt = now
        attempts = int(event["attempts"]) + 1
        if state in _RETRYABLE:
            delay = min(300, 2**attempts * (1 + 0.2 * self.jitter()))
            next_attempt = now + timedelta(seconds=max(delay, outcome.retry_after))
            if now >= datetime.fromisoformat(event["expires_at"]) or (
                next_attempt >= datetime.fromisoformat(event["expires_at"])
            ):
                state, reason = "expired", f"{reason}; next attempt would exceed expiry"
            elif attempts >= 8:
                state, reason = "dead_letter", f"{reason}; retry limit reached"
        self._finish(event["event_id"], state, reason, next_attempt)
        if state == "suspended":
            self._suspend(reason)
        return state

    def _finish(self, event_id: str, state: str, reason: str, next_attempt: datetime) -> None:
        with self.store.transaction() as connection:
            connection.execute(
                "UPDATE outbox SET status=?,reason=?,next_attempt=? WHERE event_id=? "
                "AND (status!='cancelled' OR ?='delivered')",
                (state, reason, next_attempt.isoformat(), event_id, state),
            )

    async def probe(self, event_id: str | None = None) -> tuple[str, str]:
        """Explicit operator-only synthetic send; retries reuse the original stored event."""
        if not self.config.hermes_url or len(self.config.hermes_secret) < 32:
            raise ValueError("Configure the tier-specific receiver URL and HMAC before testing")
        now = self.clock()
        if event_id is None:
            event_id = f"{self.config.environment}:{uuid.uuid4()}"
            expires = now + timedelta(minutes=30)
            body = encode(
                {
                    "schema_version": 1,
                    "event_id": event_id,
                    "occurred_at": now.isoformat(),
                    "expires_at": expires.isoformat(),
                    "environment": self.config.environment,
                    "text": SYNTHETIC_TEXT,
                }
            )
            with self.store.transaction() as connection:
                connection.execute(
                    "INSERT INTO outbox(event_id,body,created_at,expires_at,next_attempt) "
                    "VALUES(?,?,?,?,?)",
                    (event_id, body, now.isoformat(), expires.isoformat(), now.isoformat()),
                )
            self.store.put_document(
                "notifications",
                "probe_request",
                {"event_id": event_id, "identity": configuration_identity(self.config)},
            )
        request = self.store.document("notifications", "probe_request")
        requested = json.loads(request) if request else {}
        if requested.get("event_id") != event_id or requested.get(
            "identity"
        ) != configuration_identity(self.config):
            raise ValueError("A changed receiver configuration requires a new synthetic probe")
        rows = self.store.rows("SELECT * FROM outbox WHERE event_id=?", (event_id,))
        if (
            not rows
            or rows[0]["position_id"] is not None
            or rows[0]["ticket_id"] is not None
            or json.loads(rows[0]["body"]).get("text") != SYNTHETIC_TEXT
        ):
            raise ValueError("Only an existing synthetic probe may be explicitly retried")
        event = rows[0]
        status = event["status"]
        if status in _RETRYABLE and datetime.fromisoformat(event["next_attempt"]) <= now:
            status = await self._attempt(event)
        if status == "delivered":
            self.store.put_document(
                "notifications",
                "probe",
                {
                    "schema_version": 1,
                    "identity": configuration_identity(self.config),
                    "event_id": event_id,
                    "at": now.isoformat(),
                },
            )
        return event_id, status

    def accept(
        self,
        event_id: str,
        *,
        confirm_visible: bool,
        confirm_rights: bool,
        confirm_private_audience: bool,
    ) -> None:
        """Record operator attestation only for the current configuration's delivered probe."""
        raw = self.store.document("notifications", "probe")
        probe = json.loads(raw) if raw else {}
        if (
            not all((confirm_visible, confirm_rights, confirm_private_audience))
            or probe.get("event_id") != event_id
            or probe.get("identity") != configuration_identity(self.config)
        ):
            raise ValueError("Current delivered probe and all explicit confirmations are required")
        self.store.put_document(
            "notifications",
            "acceptance",
            {
                **probe,
                "confirmed_visible": True,
                "confirmed_rights": True,
                "confirmed_private_audience": True,
            },
        )
        with self.store.transaction() as connection:
            connection.execute(
                "DELETE FROM documents WHERE kind='notifications' AND key='suspension'"
            )
            connection.execute(
                "UPDATE outbox SET status='pending',next_attempt=?,"
                "reason='operator reaccepted receiver' "
                "WHERE status='suspended' AND expires_at>?",
                (self.clock().isoformat(), self.clock().isoformat()),
            )
        self._status("ready" if self.config.notifications_enabled else "disabled")
