"""Authenticated, server-rendered workflows; reads never call a market provider."""

import json
import logging
import re
import sqlite3
from collections.abc import AsyncIterator, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from starlette.datastructures import FormData

from swings.auth import (
    COOKIE,
    LOGIN_COOKIE,
    SESSION_SECONDS,
    Identity,
    authenticated,
    identity,
    login_token,
    password_login,
    serializer,
    verify_login_token,
)
from swings.calendar import (
    Assumptions,
    Earnings,
    Exchange,
    capability_valid,
    diagnose_capability,
)
from swings.config import Config
from swings.display import FILTERS
from swings.guide import entry_guide, exit_guide, structure_entry_guide
from swings.journal import realized, summarize
from swings.market import MarketError, Tradier
from swings.models import (
    DEFAULT_WATCHLIST,
    SYMBOL_PATTERN,
    ContractIdentity,
    CoveredCall,
    Position,
    Rules,
    Strategy,
    VerticalSpread,
    parse_position,
)
from swings.notifications import Sender
from swings.runtime import Runtime
from swings.state import Store
from swings.work import MarketWork

ROOT = Path(__file__).parent
templates = Jinja2Templates(directory=ROOT / "templates")
templates.env.filters.update(FILTERS)
User = Annotated[Identity, Depends(authenticated)]
logger = logging.getLogger(__name__)


OPTIONAL_STRATEGY = frozenset({"washout_sigma", "iv_premium"})


def _text(form: FormData, key: str, default: str = "", *, strip: bool = True) -> str:
    value = form.get(key, default)
    if not isinstance(value, str) or len(value) > 2048:
        raise ValueError(f"{key} must be a short text value")
    return value.strip() if strip else value


def _contract_identity(form: FormData) -> ContractIdentity:
    source = _text(form, "identity_source")
    if source not in ("", "details", "contract"):
        raise ValueError("Choose contract details or OCC identity as the input source")
    fields = ("contract",) if source == "contract" else ("symbol", "side", "strike", "expiry")
    if not source:
        fields = (*fields, "contract")
    return ContractIdentity.model_validate(
        {key: value for key in fields if (value := _text(form, key))}
    )


def _validation_message(error: ValueError) -> str:
    return (
        "; ".join(
            f"{'.'.join(str(part) for part in item['loc']) or 'Contract'}: {item['msg']}"
            for item in error.errors(include_input=False)
        )
        if isinstance(error, ValidationError)
        else str(error)
    )


def _position(form: FormData) -> Position:
    return Position.model_validate(
        {
            **_contract_identity(form).model_dump(),
            "quantity": int(_text(form, "quantity")),
            "entry_cost": float(_text(form, "entry_cost")),
            "shelf": float(_text(form, "shelf")) if _text(form, "shelf") else None,
            "projection": _text(form, "projection", "calendar"),
            "rules": Rules(
                enabled=_text(form, "enabled") == "true",
                profit_first=float(_text(form, "profit_first", "0.15")),
                profit_second=float(_text(form, "profit_second", "0.25")),
                loss_fraction=float(_text(form, "loss_fraction", "0.20")),
                technical_stop=float(_text(form, "technical_stop"))
                if _text(form, "technical_stop")
                else None,
                dte_days=int(_text(form, "dte_days", "14")),
                hysteresis=float(_text(form, "hysteresis", "0.02")),
            ),
        }
    )


def _optional_float(form: FormData, key: str) -> float | None:
    value = _text(form, key)
    return float(value) if value else None


def _structure(form: FormData) -> VerticalSpread | CoveredCall:
    kind = _text(form, "structure")
    stop = _optional_float(form, "technical_stop")
    common = {
        "symbol": _text(form, "symbol").upper(),
        "expiry": _text(form, "expiry"),
        "shelf": _optional_float(form, "shelf"),
        "rules": Rules(technical_stop=stop, dte_days=int(_text(form, "dte_days", "14"))),
    }
    if kind == "vertical":
        return VerticalSpread.model_validate(
            {
                **common,
                "side": _text(form, "side"),
                "long_strike": float(_text(form, "long_strike")),
                "short_strike": float(_text(form, "short_strike")),
                "quantity": int(_text(form, "quantity")),
                "net_premium": float(_text(form, "net_premium")),
            }
        )
    if kind == "covered_call":
        return CoveredCall.model_validate(
            {
                **common,
                "short_strike": float(_text(form, "short_strike")),
                "contracts": int(_text(form, "contracts")),
                "shares_held": int(_text(form, "shares_held")),
                "share_cost_basis": float(_text(form, "share_cost_basis")),
                "credit_received": float(_text(form, "credit_received")),
            }
        )
    raise ValueError("Choose a vertical spread or covered call")


def _earnings_rows(store: Store, symbols: list[str], now: datetime) -> list[dict[str, Any]]:
    rows = []
    for symbol in symbols:
        raw = store.document("earnings", symbol)
        earnings = Earnings.model_validate_json(raw) if raw else None
        rows.append(
            {
                "symbol": symbol,
                "earnings": earnings,
                "status": earnings.freshness(now) if earnings else "MISSING",
                "exclusion": earnings.exclusion(symbol, now) if earnings else "earnings unknown",
            }
        )
    return rows


def _json_document(store: Store, kind: str, key: str) -> Any:
    value = store.document(kind, key)
    return json.loads(value) if value is not None else None


def _ticket_position(
    body: dict[str, Any],
    entry: float,
    quantity: int,
    *,
    shelf: float | None = None,
    stop: float | None = None,
) -> Position:
    """The monitored long call a logged ticket fill creates, using the actual entry price."""
    candidate = body["candidate"]
    technical = stop if stop is not None else body.get("technical_stop")
    target = shelf if shelf is not None else body.get("shelf")
    return Position(
        symbol=body["symbol"],
        contract=candidate["contract"],
        side="call",
        strike=candidate["strike"],
        expiry=candidate["expiry"],
        quantity=quantity,
        entry_cost=entry,
        shelf=target,
        rules=Rules(technical_stop=technical),
    )


def _projected_pct(store: Store, position_id: str) -> float | None:
    """Model +5% bounce return the originating ticket projected at signal time."""
    rows = store.rows("SELECT body FROM tickets WHERE position_id=?", (position_id,))
    if not rows:
        return None
    body = json.loads(rows[0]["body"])
    entry = body["candidate"]["indicative_entry"]
    bounce = next(
        (item for item in body.get("scenarios") or [] if item["label"] == "+5% bounce"), None
    )
    return round((bounce["premium"] / entry - 1) * 100, 4) if bounce and entry else None


def create_app(
    config: Config, *, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
) -> FastAPI:
    """Build the single-process application; lifespan owns every persistent/HTTP resource."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with AsyncExitStack() as resources:
            store = Store(config.data_dir / "swings.db")
            resources.callback(store.close)
            provider = Tradier(config, store, clock=clock)
            resources.push_async_callback(provider.close)
            app.state.store, app.state.provider = store, provider
            exchange = Exchange()
            sender = Sender(config, store, exchange, clock=clock)
            resources.push_async_callback(sender.close)
            app.state.sender = sender
            runtime = Runtime(
                config,
                store,
                MarketWork(config, store, provider, exchange),
                exchange,
                clock=clock,
                dispatch=sender.dispatch,
            )
            resources.push_async_callback(runtime.close)
            app.state.runtime = runtime
            runtime.start()
            yield

    app = FastAPI(
        title="Swings", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan
    )
    app.state.config, app.state.clock = config, clock
    app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

    def render(request: Request, name: str, *, status: int = 200, **values: Any) -> Response:
        current = identity(request)
        return templates.TemplateResponse(
            request=request,
            name=name,
            status_code=status,
            context={
                "user": current,
                "csrf": current.csrf if current else "",
                "environment": config.environment,
                "now": clock(),
                **values,
            },
        )

    @app.middleware("http")
    async def privacy_headers(request: Request, call_next: Callable[..., Any]) -> Response:
        if request.method == "POST" and (
            "content-length" not in request.headers or "transfer-encoding" in request.headers
        ):
            return HTMLResponse("A bounded Content-Length is required", status_code=411)
        length = request.headers.get("content-length", "0")
        if not length.isdecimal() or int(length) > 32768:
            return HTMLResponse("Request too large", status_code=413)
        response: Response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self'; frame-ancestors 'none'; "
            "form-action 'self'; base-uri 'none'"
        )
        return response

    @app.exception_handler(ValueError)
    async def invalid_input(request: Request, error: ValueError) -> Response:
        return render(request, "error.html", status=400, message=_validation_message(error))

    @app.exception_handler(MarketError)
    async def provider_error(request: Request, error: MarketError) -> Response:
        return render(request, "error.html", status=503, message=str(error))

    @app.get("/healthz")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    async def ready() -> Response:
        store: Store = app.state.store
        try:
            store.rows("SELECT 1")
            healthy = app.state.runtime.healthy and app.state.runtime.market_ready(clock())
        except sqlite3.Error:
            logger.error("Local database readiness failed")
            return Response("not ready", status_code=503, media_type="text/plain")
        return Response(
            "ready" if healthy else "not ready",
            status_code=200 if healthy else 503,
            media_type="text/plain",
        )

    @app.get("/login")
    async def login_form(request: Request) -> Response:
        token = login_token(config)
        response = render(request, "login.html", token=token)
        response.set_cookie(
            LOGIN_COOKIE, token, max_age=600, secure=True, httponly=True, samesite="strict"
        )
        return response

    @app.post("/login")
    async def login(request: Request) -> Response:
        form = await request.form(max_fields=5, max_part_size=4096)
        verify_login_token(request, _text(form, "csrf"))
        user = password_login(
            app.state.store,
            config,
            _text(form, "password", strip=False),
            request.client.host if request.client else "local",
            clock(),
        )
        response = RedirectResponse("/", status_code=303)
        response.set_cookie(
            COOKIE,
            serializer(config).dumps(user.session_id),
            max_age=SESSION_SECONDS,
            secure=True,
            httponly=True,
            samesite="strict",
        )
        response.delete_cookie(LOGIN_COOKIE, secure=True, httponly=True, samesite="strict")
        return response

    @app.post("/logout")
    async def logout(request: Request, user: User) -> Response:
        store: Store = app.state.store
        with store.transaction() as connection:
            connection.execute("DELETE FROM sessions WHERE id=?", (user.session_id,))
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="strict")
        return response

    @app.get("/")
    async def dashboard(request: Request, user: User) -> Response:
        store: Store = app.state.store
        positions = []
        for row in store.rows("SELECT * FROM positions WHERE closed=0 ORDER BY updated_at DESC"):
            position = parse_position(row["body"])
            analysis = _json_document(store, "analysis", row["id"])
            if analysis and analysis.get("position_inputs") != position.analysis_identity:
                analysis = {
                    "state": "unavailable",
                    "reason": "position inputs changed or unverified; refresh required",
                    "as_of": analysis["as_of"],
                }
            positions.append(
                {
                    "id": row["id"],
                    "version": row["version"],
                    "position": position,
                    "analysis": analysis,
                }
            )
        watchlist = _json_document(store, "watchlist", "current")
        watchlist = list(DEFAULT_WATCHLIST) if watchlist is None else watchlist
        held = sorted({item["position"].symbol for item in positions})
        stale = [
            row
            for row in _earnings_rows(store, sorted(set(watchlist) | set(held)), clock())
            if row["status"] != "VALID"
        ]
        return render(
            request,
            "dashboard.html",
            earnings_attention=stale,
            open_tickets=store.rows(
                "SELECT id,symbol,expires_at FROM tickets WHERE status='ENTRY_READY' "
                "AND expires_at>? ORDER BY created_at DESC",
                (clock().isoformat(),),
            ),
            positions=positions,
            provider="configured; capability verified"
            if capability_valid(store, config)
            else "configured; production capability unverified"
            if config.tradier_key
            else "not configured",
            polling=config.polling_enabled,
            notifications=config.notifications_enabled,
            watchlist=watchlist,
        )

    @app.get("/positions/new")
    async def new_position(request: Request, user: User) -> Response:
        return render(
            request,
            "position.html",
            position=None,
            rules=Rules(),
            position_id=None,
            identity_source="details",
        )

    @app.get("/positions/{position_id}/edit")
    async def edit_position(request: Request, position_id: str, user: User) -> Response:
        rows = app.state.store.rows(
            "SELECT body FROM positions WHERE id=? AND closed=0", (position_id,)
        )
        if not rows:
            raise HTTPException(404, "Position not found")
        position = parse_position(rows[0]["body"])
        if not isinstance(position, Position):
            raise HTTPException(404, "Multi-leg positions are closed and re-entered, not edited")
        return render(
            request,
            "position.html",
            position=position,
            rules=position.rules,
            position_id=position_id,
            identity_source="details",
        )

    @app.post("/positions/identity")
    async def resolve_position_identity(request: Request, user: User) -> Response:
        form = await request.form()
        try:
            contract = _contract_identity(form)
        except ValueError as error:
            return Response(
                json.dumps({"error": _validation_message(error)}),
                status_code=400,
                media_type="application/json",
            )
        return Response(contract.model_dump_json(), media_type="application/json")

    @app.post("/positions")
    async def save_position(request: Request, user: User) -> Response:
        form = await request.form()
        try:
            position = _position(form)
        except ValueError as error:
            values = {key: _text(form, key) for key in form}
            rules = {**Rules().model_dump(), **values, "enabled": values.get("enabled") == "true"}
            return render(
                request,
                "position.html",
                status=400,
                position=values,
                rules=rules,
                position_id=_text(form, "position_id"),
                identity_source=_text(form, "identity_source") or "details",
                error=_validation_message(error),
            )
        app.state.store.save_position(
            position, clock(), position_id=_text(form, "position_id") or None
        )
        return RedirectResponse("/", status_code=303)

    @app.get("/structures/new")
    async def new_structure(request: Request, user: User) -> Response:
        return render(request, "structure.html", values={})

    @app.post("/structures")
    async def save_structure(request: Request, user: User) -> Response:
        form = await request.form()
        try:
            position = _structure(form)
        except ValueError as error:
            return render(
                request,
                "structure.html",
                status=400,
                values={key: _text(form, key) for key in form},
                error=_validation_message(error),
            )
        key = app.state.store.save_position(position, clock())
        return RedirectResponse(f"/positions/{key}", status_code=303)

    @app.get("/positions/{position_id}")
    async def position_detail(request: Request, position_id: str, user: User) -> Response:
        store: Store = app.state.store
        rows = store.rows("SELECT * FROM positions WHERE id=?", (position_id,))
        if not rows:
            raise HTTPException(404, "Position not found")
        position = parse_position(rows[0]["body"])
        trade = store.rows("SELECT body FROM trades WHERE position_id=?", (position_id,))
        ticket = store.rows("SELECT id FROM tickets WHERE position_id=?", (position_id,))
        return render(
            request,
            "position_detail.html",
            position_id=position_id,
            position=position,
            closed=bool(rows[0]["closed"]),
            analysis=_json_document(store, "analysis", position_id),
            entry=None if isinstance(position, Position) else structure_entry_guide(position),
            exit=exit_guide(position),
            trade=json.loads(trade[0]["body"]) if trade else None,
            ticket_id=ticket[0]["id"] if ticket else None,
        )

    @app.post("/positions/{position_id}/close")
    async def close_position(request: Request, position_id: str, user: User) -> Response:
        form = await request.form()
        store: Store = app.state.store
        exit_price = _optional_float(form, "exit_price")
        trade = None
        if exit_price is not None:
            rows = store.rows("SELECT body FROM positions WHERE id=? AND closed=0", (position_id,))
            if not rows:
                raise ValueError("Position is missing or already closed")
            position = parse_position(rows[0]["body"])
            trade = realized(position, exit_price)
            closed_at = _text(form, "closed_at")
            trade["closed_at"] = (
                datetime.fromisoformat(closed_at).isoformat() if closed_at else clock().isoformat()
            )
            trade["projected_pct"] = _projected_pct(store, position_id)
        store.close_position(position_id, clock(), trade=trade)
        return RedirectResponse("/journal" if trade else "/", status_code=303)

    @app.get("/journal")
    async def journal(request: Request, user: User) -> Response:
        trades = [json.loads(row["body"]) for row in app.state.store.trades()]
        return render(request, "journal.html", trades=trades, summary=summarize(trades))

    @app.get("/tickets")
    async def tickets(request: Request, user: User) -> Response:
        store: Store = app.state.store
        store.expire_tickets(clock())
        return render(
            request,
            "tickets.html",
            tickets=[{**dict(row), "body": json.loads(row["body"])} for row in store.tickets()],
        )

    @app.get("/tickets/{ticket_id}")
    async def ticket_detail(request: Request, ticket_id: str, user: User) -> Response:
        store: Store = app.state.store
        store.expire_tickets(clock())
        row = store.ticket(ticket_id)
        if row is None:
            raise HTTPException(404, "Ticket not found")
        body = json.loads(row["body"])
        return render(
            request,
            "ticket.html",
            ticket=row,
            body=body,
            guide=entry_guide(body),
            preview=exit_guide(_ticket_position(body, body["candidate"]["indicative_entry"], 1)),
            actionable=row["status"] == "ENTRY_READY",
        )

    @app.post("/tickets/{ticket_id}/fill")
    async def fill_ticket(request: Request, ticket_id: str, user: User) -> Response:
        form = await request.form()
        store: Store = app.state.store
        row = store.ticket(ticket_id)
        if row is None:
            raise HTTPException(404, "Ticket not found")
        body = json.loads(row["body"])
        filled_at = _text(form, "filled_at")
        when = datetime.fromisoformat(filled_at) if filled_at else clock()
        if when.tzinfo is None or when > clock() + timedelta(minutes=5):
            raise ValueError("Filled at needs a UTC offset and cannot be in the future")
        position = _ticket_position(
            body,
            float(_text(form, "actual_entry_price")),
            int(_text(form, "quantity")),
            shelf=_optional_float(form, "shelf"),
            stop=_optional_float(form, "technical_stop"),
        )
        key = store.fill_ticket(ticket_id, position, clock(), filled_at=when)
        return RedirectResponse(f"/positions/{key}", status_code=303)

    @app.post("/tickets/{ticket_id}/dismiss")
    async def dismiss_ticket(request: Request, ticket_id: str, user: User) -> Response:
        app.state.store.dismiss_ticket(ticket_id, clock())
        return RedirectResponse("/tickets", status_code=303)

    @app.get("/earnings")
    async def earnings(request: Request, user: User) -> Response:
        store: Store = app.state.store
        watchlist = _json_document(store, "watchlist", "current")
        watchlist = list(DEFAULT_WATCHLIST) if watchlist is None else watchlist
        held = {
            json.loads(row["body"])["symbol"]
            for row in store.rows("SELECT body FROM positions WHERE closed=0")
        }
        return render(
            request,
            "earnings.html",
            rows=_earnings_rows(store, sorted(set(watchlist) | held), clock()),
        )

    @app.post("/earnings/{symbol}")
    async def stamp_earnings(request: Request, symbol: str, user: User) -> Response:
        form = await request.form()
        symbol = symbol.upper()
        if re.fullmatch(SYMBOL_PATTERN, symbol) is None:
            raise ValueError("Earnings metadata requires a standard symbol")
        now = clock()
        state = _text(form, "state")
        when = _text(form, "date")
        moment = (
            datetime.fromisoformat(when if "T" in when else when + "T16:00:00-05:00")
            if when
            else None
        )
        earnings = Earnings.model_validate(
            {
                "state": state,
                "source": _text(form, "source"),
                "checked_at": now,
                "valid_until": now + timedelta(days=7),
                "event_at": moment if state == "event" else None,
                "known_none_until": moment if state == "known_none" else None,
            }
        )
        app.state.store.put_document("earnings", symbol, earnings.model_dump(mode="json"))
        return RedirectResponse("/earnings", status_code=303)

    @app.get("/scanner")
    async def scanner(request: Request, user: User) -> Response:
        store: Store = app.state.store
        watchlist = _json_document(store, "watchlist", "current")
        if watchlist is None:
            watchlist = list(DEFAULT_WATCHLIST)
        return render(
            request,
            "scanner.html",
            scans=[
                {"symbol": symbol, "result": app.state.runtime.work.scan_view(symbol, clock())}
                for symbol in watchlist
            ],
        )

    @app.get("/settings")
    async def settings(request: Request, user: User) -> Response:
        store: Store = app.state.store
        strategy = Strategy.model_validate_json(
            store.document("settings", "strategy") or Strategy().model_dump_json()
        )
        assumptions = Assumptions.model_validate_json(
            store.document("settings", "assumptions")
            or Assumptions(checked_at=clock()).model_dump_json()
        )
        watchlist = _json_document(store, "watchlist", "current")
        return render(
            request,
            "settings.html",
            watchlist=list(DEFAULT_WATCHLIST) if watchlist is None else watchlist,
            strategy=strategy.model_dump(),
            optional_strategy=OPTIONAL_STRATEGY,
            assumptions=assumptions,
            earnings=store.rows(
                "SELECT key,body FROM documents WHERE kind='earnings' ORDER BY key"
            ),
        )

    @app.post("/settings/watchlist")
    async def save_watchlist(request: Request, user: User) -> Response:
        form = await request.form()
        symbols = list(
            dict.fromkeys(
                item.strip().upper() for item in _text(form, "symbols").split(",") if item.strip()
            )
        )
        if len(symbols) > 20 or any(re.fullmatch(SYMBOL_PATTERN, item) is None for item in symbols):
            raise ValueError("Watchlist accepts up to 20 standard US equity/ETF symbols")
        app.state.store.put_document("watchlist", "current", symbols)
        return RedirectResponse("/settings", status_code=303)

    @app.post("/settings/strategy")
    async def save_strategy(request: Request, user: User) -> Response:
        form = await request.form()
        strategy = Strategy.model_validate(
            {
                name: _text(form, name) or (None if name in OPTIONAL_STRATEGY else "")
                for name in Strategy.model_fields
            }
        )
        app.state.store.put_document("settings", "strategy", strategy.model_dump())
        return RedirectResponse("/settings", status_code=303)

    @app.post("/settings/assumptions")
    async def save_assumptions(request: Request, user: User) -> Response:
        form = await request.form()
        assumptions = Assumptions.model_validate(
            {
                "rate": _text(form, "rate"),
                "dividend_yield": _text(form, "dividend_yield"),
                "checked_at": _text(form, "checked_at"),
                "source": _text(form, "source"),
            }
        )
        app.state.store.put_document("settings", "assumptions", assumptions.model_dump(mode="json"))
        return RedirectResponse("/settings", status_code=303)

    @app.post("/settings/earnings")
    async def save_earnings(request: Request, user: User) -> Response:
        form = await request.form()
        symbol = _text(form, "symbol").upper()
        if re.fullmatch(SYMBOL_PATTERN, symbol) is None:
            raise ValueError("Earnings metadata requires a standard symbol")
        earnings = Earnings.model_validate(
            {
                "state": _text(form, "state"),
                "source": _text(form, "source"),
                "checked_at": _text(form, "checked_at"),
                "valid_until": _text(form, "valid_until"),
                "event_at": _text(form, "event_at") or None,
                "known_none_until": _text(form, "known_none_until") or None,
                "override": _text(form, "override") == "true",
            }
        )
        app.state.store.put_document("earnings", symbol, earnings.model_dump(mode="json"))
        return RedirectResponse("/settings", status_code=303)

    @app.post("/settings/history")
    async def flag_history(request: Request, user: User) -> Response:
        form = await request.form()
        symbol = _text(form, "symbol").upper()
        if re.fullmatch(SYMBOL_PATTERN, symbol) is None:
            raise ValueError("History review requires a standard symbol")
        review = Assumptions.model_validate(
            {"checked_at": _text(form, "checked_at"), "source": _text(form, "source")}
        )
        app.state.store.put_document(
            "history",
            symbol,
            {
                "inconsistent": _text(form, "inconsistent") == "true",
                "checked_at": review.checked_at.isoformat(),
                "source": review.source,
            },
        )
        return RedirectResponse("/settings", status_code=303)

    @app.post("/refresh")
    async def refresh(request: Request, user: User) -> Response:
        if not config.tradier_key:
            raise ValueError("Tradier not configured; positions remain saved")
        store: Store = app.state.store
        with store.transaction() as connection:
            prior = connection.execute(
                "SELECT body FROM documents WHERE kind='requests' AND key='refresh'"
            ).fetchone()
            if prior and clock() - datetime.fromisoformat(json.loads(prior["body"])["at"]) < (
                timedelta(seconds=30)
            ):
                raise HTTPException(429, "Refresh debounced; wait 30 seconds")
            connection.execute(
                "INSERT INTO documents VALUES('requests','refresh',?) ON CONFLICT(kind,key) "
                "DO UPDATE SET body=excluded.body",
                (json.dumps({"at": clock().isoformat(), "status": "pending"}),),
            )
        return RedirectResponse("/", status_code=303)

    @app.get("/diagnostics")
    async def diagnostics(request: Request, user: User) -> Response:
        store: Store = app.state.store
        pending = store.rows(
            "SELECT count(*) AS count,min(created_at) AS oldest FROM outbox "
            "WHERE status NOT IN ('delivered','expired','cancelled','terminal','dead_letter')"
        )[0]
        oldest_age = (
            max(0, int((clock() - datetime.fromisoformat(pending["oldest"])).total_seconds()))
            if pending["oldest"]
            else 0
        )
        return render(
            request,
            "diagnostics.html",
            jobs=store.rows("SELECT * FROM jobs ORDER BY updated_at DESC LIMIT 30"),
            events=store.rows(
                "SELECT event_id,status,attempts,created_at,expires_at,reason FROM outbox "
                "ORDER BY created_at DESC LIMIT 50"
            ),
            provider_configured=bool(config.tradier_key),
            capability=capability_valid(store, config),
            polling=config.polling_enabled,
            notifications=config.notifications_enabled,
            loop_healthy=app.state.runtime.healthy,
            sender_status=_json_document(store, "runtime", "sender"),
            pending_count=pending["count"],
            oldest_age=oldest_age,
            monitor_states=store.rows(
                "SELECT key,body FROM documents WHERE kind='monitor' ORDER BY key"
            ),
        )

    @app.post("/diagnostics/capability")
    async def capability(request: Request, user: User) -> Response:
        form = await request.form()
        if _text(form, "confirm_rights") != "true":
            raise ValueError("Explicit operator confirmation of data-use rights is required")
        receipt = await diagnose_capability(
            app.state.provider,
            Exchange(),
            symbol=_text(form, "symbol", "SPY"),
            rights_confirmed=True,
        )
        if not receipt.verified:
            raise ValueError(receipt.reason or "Capability diagnostic did not pass")
        return RedirectResponse("/diagnostics", status_code=303)

    return app
