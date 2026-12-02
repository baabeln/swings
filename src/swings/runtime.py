"""One process-owned loop; market work never blocks heartbeat or due outbox dispatch."""

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta

from swings.calendar import NEW_YORK, CalendarUnavailable, Exchange, capability_valid
from swings.config import Config
from swings.market import MarketError
from swings.monitor import evaluate_position, expire_events
from swings.state import Store
from swings.work import MarketWork

logger = logging.getLogger(__name__)


class Runtime:
    """Own scheduling tasks, persistent job identities and bounded graceful shutdown."""

    def __init__(
        self,
        config: Config,
        store: Store,
        work: MarketWork,
        exchange: Exchange,
        *,
        clock: Callable[[], datetime],
        monotonic: Callable[[], float] = time.monotonic,
        dispatch: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.config, self.store, self.work, self.exchange = config, store, work, exchange
        self.clock, self.monotonic, self.dispatch = clock, monotonic, dispatch
        self._stop = asyncio.Event()
        self._loop_task: asyncio.Task[None] | None = None
        self._market_task: asyncio.Task[None] | None = None
        self._send_task: asyncio.Task[None] | None = None
        self._heartbeat = monotonic()
        self._last_local = float("-inf")
        self._last_dispatch = float("-inf")
        self._last_retention: str | None = None
        with store.transaction() as connection:
            connection.execute(
                "UPDATE jobs SET status='failed',reason='interrupted restart',updated_at=? "
                "WHERE status='running'",
                (clock().isoformat(),),
            )
            connection.execute(
                "UPDATE documents SET body=json_set(body,'$.status','pending') "
                "WHERE kind='requests' AND key='refresh' "
                "AND json_extract(body,'$.status')='running'"
            )

    @property
    def healthy(self) -> bool:
        """A stalled/dead loop is degraded even when HTTP still serves."""
        return (
            self._loop_task is not None
            and not self._loop_task.done()
            and self.monotonic() - self._heartbeat <= 15
        )

    def start(self) -> None:
        """Start exactly one owned scheduler loop."""
        if self._loop_task is not None:
            raise RuntimeError("Runtime loop already started")
        self._loop_task = asyncio.create_task(self._run(), name="swings-runtime")

    async def close(self) -> None:
        """Stop local tasks before closing HTTP pools and the instance guard."""
        self._stop.set()
        for task in (self._market_task, self._send_task, self._loop_task):
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    async def _run(self) -> None:
        try:
            while not self._stop.is_set():
                await self.step(self.clock())
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=1)
                except TimeoutError:
                    continue
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.error("Runtime loop stopped; error_type=%s", type(error).__name__)
            raise

    def _due(self, job: str, session: str, now: datetime) -> bool:
        rows = self.store.rows("SELECT * FROM jobs WHERE job=? AND session=?", (job, session))
        if not rows:
            return True
        if rows[0]["status"] == "complete":
            return False
        return now >= datetime.fromisoformat(rows[0]["updated_at"]) + timedelta(seconds=60)

    def expected_jobs(self, now: datetime) -> dict[str, str]:
        """Share current scheduled-work identities with readiness, excluding empty/closed work."""
        if not self.config.polling_enabled:
            return {}
        symbols = set(self.work.watchlist()) | {
            json.loads(row["body"])["symbol"]
            for row in self.store.rows("SELECT body FROM positions WHERE closed=0")
        }
        if not symbols:
            return {}
        day = now.astimezone(NEW_YORK).date()
        session = self.exchange.session(day)
        if session is None:
            return {}
        jobs: dict[str, str] = {}
        watchlist = sorted(set(self.work.watchlist()))
        if (
            watchlist
            and session.opens + timedelta(minutes=15) <= now < session.scan_at
            and capability_valid(self.store, self.config)
        ):
            jobs.update(("open-scan:" + symbol, day.isoformat()) for symbol in watchlist)
        if session.scan_at <= now < session.closes:
            jobs.update(("scan:" + symbol, day.isoformat()) for symbol in sorted(symbols))
        closes = [session.closes]
        for symbol in symbols:
            try:
                closes.append(self.exchange.option_close(symbol, day))
            except CalendarUnavailable:
                continue
        if session.opens <= now < max(closes):
            tick = int((now - session.opens).total_seconds() // (self.config.polling_minutes * 60))
            jobs["poll"] = f"{day.isoformat()}:{tick}"
        return jobs

    def market_ready(self, now: datetime) -> bool:
        """Retain historical diagnostics without letting irrelevant jobs poison readiness."""
        try:
            expected = self.expected_jobs(now)
        except CalendarUnavailable:
            logger.error("Market readiness failed; exchange calendar unavailable")
            return False
        return not any(
            self.store.rows(
                "SELECT 1 FROM jobs WHERE job=? AND session=? AND status='failed'",
                (job, session),
            )
            for job, session in expected.items()
        )

    async def step(self, now: datetime) -> None:
        """Evaluate only the current session/tick, never replay every missed tick."""
        self._heartbeat = self.monotonic()
        if self._heartbeat - self._last_local >= 5:
            expire_events(self.store, now)
            self.store.expire_tickets(now)
            if self.config.polling_enabled:
                for row in self.store.rows("SELECT id FROM positions WHERE closed=0"):
                    evaluate_position(
                        self.store,
                        row["id"],
                        None,
                        None,
                        now,
                        self.config,
                        self.exchange,
                        verified=False,
                        reminders_only=True,
                    )
            self._last_local = self._heartbeat
        if self._last_retention != now.date().isoformat():
            self.store.retain(now)
            self._last_retention = now.date().isoformat()
        if (
            self.config.notifications_enabled
            and self.dispatch is not None
            and self._heartbeat - self._last_dispatch >= 5
            and (self._send_task is None or self._send_task.done())
        ):
            self._send_task = asyncio.create_task(self._dispatch(), name="swings-outbox")
            self._last_dispatch = self._heartbeat
        if self._market_task is not None and not self._market_task.done():
            return
        manual = self.store.document("requests", "refresh")
        if manual and json.loads(manual)["status"] == "pending":
            requested = json.loads(manual)
            requested["status"] = "running"
            self.store.put_document("requests", "refresh", requested)
            self._market_task = asyncio.create_task(
                self._job("manual", requested["at"], now), name="swings-manual"
            )
            return
        for job, session in self.expected_jobs(now).items():
            if self._due(job, session, now):
                self._market_task = asyncio.create_task(
                    self._job(job, session, now), name="swings-market"
                )
                return

    async def _dispatch(self) -> None:
        try:
            assert self.dispatch is not None
            await self.dispatch()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.error("Outbox dispatch failed; error_type=%s", type(error).__name__)
            self.store.put_document(
                "runtime", "sender", {"status": "failed", "reason": "internal_error"}
            )

    async def _job(self, job: str, session: str, now: datetime) -> None:
        with self.store.transaction() as connection:
            prior = connection.execute(
                "SELECT status FROM jobs WHERE job=? AND session=?", (job, session)
            ).fetchone()
            if prior and prior["status"] == "complete":
                return
            connection.execute(
                "INSERT INTO jobs VALUES(?,?, 'running',?,NULL) ON CONFLICT(job,session) "
                "DO UPDATE SET status='running',updated_at=excluded.updated_at,reason=NULL",
                (job, session, now.isoformat()),
            )
        status, reason = "complete", None
        unscanned = list(self.work.watchlist()) if job == "manual" else []
        try:
            async with asyncio.timeout(120):
                if job.startswith("scan:"):
                    await self.work.scan_symbol(job.removeprefix("scan:"), now, daily=True)
                elif job.startswith("open-scan:"):
                    await self.work.scan_symbol(job.removeprefix("open-scan:"), now, daily=False)
                else:
                    await self.work.poll_positions(now)
                    if job == "manual":
                        first_failure = await self._manual_scans(unscanned)
                        if first_failure is not None:
                            status, reason = "failed", first_failure
        except TimeoutError:
            status, reason = "failed", "job_deadline_exceeded"
            logger.warning("Market job exceeded its bounded deadline")
            self._mark_unscanned(unscanned, "refresh deadline exceeded before this symbol")
        except MarketError as error:
            status, reason = "failed", error.code
            logger.warning("Market job failed; code=%s", error.code)
            if job.startswith(("scan:", "open-scan:")):
                self._scan_failed(job.split(":", 1)[1], error.code)
            self._mark_unscanned(unscanned, f"refresh stopped: {error.code}")
        except asyncio.CancelledError:
            status, reason = "failed", "interrupted shutdown; current work may retry after restart"
            raise
        except Exception as error:
            status, reason = "failed", "internal_error"
            logger.error("Market job failed; error_type=%s", type(error).__name__)
        finally:
            with self.store.transaction() as connection:
                connection.execute(
                    "UPDATE jobs SET status=?,reason=?,updated_at=? WHERE job=? AND session=?",
                    (status, reason, self.clock().isoformat(), job, session),
                )
                if job == "manual":
                    connection.execute(
                        "UPDATE documents SET body=json_set(body,'$.status',?) "
                        "WHERE kind='requests' AND key='refresh'",
                        (status,),
                    )

    async def _manual_scans(self, unscanned: list[str]) -> str | None:
        """Scan each symbol independently so one provider error cannot hide later symbols."""
        first_failure = None
        while unscanned:
            symbol = unscanned[0]
            try:
                await self.work.scan_symbol(symbol, self.clock(), daily=False)
            except MarketError as error:
                logger.warning("Manual scan failed; symbol=%s code=%s", symbol, error.code)
                self._scan_failed(symbol, error.code)
                first_failure = first_failure or error.code
            unscanned.pop(0)
        return first_failure

    def _scan_failed(self, symbol: str, reason: str) -> None:
        self.store.put_document(
            "scan",
            symbol,
            {
                "at": self.clock().isoformat(),
                "eligible": False,
                "reason": reason,
                "filters": [],
                "candidates": [],
            },
        )

    def _mark_unscanned(self, symbols: list[str], reason: str) -> None:
        """Explain never-reached symbols without overwriting an older dated scan."""
        for symbol in symbols:
            if self.store.document("scan", symbol) is None:
                self._scan_failed(symbol, f"not scanned: {reason}")

    async def wait_market(self) -> None:
        """Join a currently dispatched bounded job, useful for shutdown/isolated acceptance."""
        if self._market_task is not None:
            await self._market_task
