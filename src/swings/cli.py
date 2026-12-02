"""Explicit local administration; no market or message calls at import/startup."""

import argparse
import asyncio
import getpass
import logging
import os
from datetime import UTC, datetime
from pathlib import Path

import uvicorn
from argon2 import PasswordHasher

from swings.calendar import Exchange, diagnose_capability
from swings.config import Config
from swings.market import MarketError, Tradier
from swings.notifications import Sender
from swings.state import Store
from swings.web import create_app
from swings.work import MarketWork


async def _capability(config: Config, symbol: str, rights: bool) -> None:
    store = Store(config.data_dir / "swings.db")
    provider = Tradier(config, store)
    try:
        receipt = await diagnose_capability(
            provider, Exchange(), symbol=symbol, rights_confirmed=rights
        )
        logging.warning(
            "Capability verified=%s environment=%s checked_at=%s reason=%s",
            receipt.verified,
            receipt.environment,
            receipt.checked_at,
            receipt.reason,
        )
        if not receipt.verified:
            raise SystemExit(1)
    finally:
        await provider.close()
        store.close()


async def _notification(config: Config, args: argparse.Namespace) -> None:
    store = Store(config.data_dir / "swings.db")
    sender = Sender(config, store, Exchange())
    try:
        if args.command == "notification-test":
            event_id, status = await sender.probe(args.event_id)
            logging.warning("Synthetic notification event_id=%s status=%s", event_id, status)
            if status != "delivered":
                raise SystemExit(1)
        else:
            sender.accept(
                args.event_id,
                confirm_visible=args.confirm_visible,
                confirm_rights=args.confirm_rights,
                confirm_private_audience=args.confirm_private_audience,
            )
            logging.warning(
                "Visible synthetic receipt accepted; scheduled sending stays configured"
            )
    finally:
        await sender.close()
        store.close()


async def _scan(config: Config, symbols: list[str] | None) -> None:
    """One explicit operator scan while the server is stopped; tickets use the same outbox."""
    if not config.tradier_key:
        raise SystemExit("Tradier is not configured; nothing was scanned")
    store = Store(config.data_dir / "swings.db")
    provider = Tradier(config, store)
    failed = False
    try:
        work = MarketWork(config, store, provider, Exchange())
        for symbol in symbols or work.watchlist():
            try:
                await work.scan_symbol(symbol.upper(), datetime.now(UTC), daily=False)
            except MarketError as error:
                failed = True
                logging.warning("Scan failed; symbol=%s code=%s", symbol, error.code)
                continue
            logging.warning("Scanned symbol=%s", symbol)
        open_tickets = store.rows("SELECT id,symbol FROM tickets WHERE status='ENTRY_READY'")
        for row in open_tickets:
            logging.warning("ENTRY_READY ticket=%s symbol=%s", row["id"], row["symbol"])
    finally:
        await provider.close()
        store.close()
    if failed:
        raise SystemExit(1)


def main() -> None:
    """Start one server or write a protected password hash using hidden input."""
    parser = argparse.ArgumentParser(prog="swings")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve")
    password = commands.add_parser("password")
    password.add_argument("--output", type=Path, required=True)
    capability = commands.add_parser("capability")
    capability.add_argument("--symbol", default="SPY")
    capability.add_argument("--confirm-rights", action="store_true", required=True)
    scan = commands.add_parser(
        "scan", help="scan the watchlist once; run only while the server is stopped"
    )
    scan.add_argument("--symbol", action="append", help="scan only this symbol (repeatable)")
    backup = commands.add_parser("backup")
    backup.add_argument("--database", type=Path, required=True)
    backup.add_argument("--output", type=Path, required=True)
    restore = commands.add_parser("restore")
    restore.add_argument("--snapshot", type=Path, required=True)
    restore.add_argument("--output", type=Path, required=True)
    for name in ("notification-test", "notification-accept"):
        notification = commands.add_parser(name)
        notification.add_argument("--confirm-rights", action="store_true", required=True)
        notification.add_argument("--confirm-private-audience", action="store_true", required=True)
        notification.add_argument("--event-id", required=name == "notification-accept")
        if name == "notification-accept":
            notification.add_argument("--confirm-visible", action="store_true", required=True)
    args = parser.parse_args()
    if args.command == "password":
        value = getpass.getpass("Password: ")
        if len(value) < 12:
            parser.error("Use a password of at least 12 characters")
        if value != getpass.getpass("Confirm password: "):
            parser.error("Passwords do not match")
        descriptor = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w") as stream:
            stream.write(f"SWINGS_PASSWORD_HASH='{PasswordHasher().hash(value)}'\n")
        return
    if args.command == "backup":
        Store.snapshot(args.database, args.output)
        return
    if args.command == "restore":
        Store.restore(args.snapshot, args.output)
        return
    config = Config.from_env()
    if args.command == "capability":
        asyncio.run(_capability(config, args.symbol, args.confirm_rights))
        return
    if args.command == "scan":
        asyncio.run(_scan(config, args.symbol))
        return
    if args.command.startswith("notification-"):
        asyncio.run(_notification(config, args))
        return
    uvicorn.run(create_app(config), host="0.0.0.0", port=config.port, workers=1, access_log=False)
