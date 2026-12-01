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
from swings.market import MarketError, Tradier
from swings.models import (
    DEFAULT_WATCHLIST,
    SYMBOL_PATTERN,
    ContractIdentity,
    Position,
    Rules,
    Strategy,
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


def _json_document(store: Store, kind: str, key: str) -> Any:
    value = store.document(kind, key)
    return json.loads(value) if value is not None else None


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
            position = Position.model_validate_json(row["body"])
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
        return render(
            request,
            "dashboard.html",
            positions=positions,
            provider="configured; capability verified"
            if capability_valid(store, config)
            else "configured; production capability unverified"
            if config.tradier_key
            else "not configured",
            polling=config.polling_enabled,
            notifications=config.notifications_enabled,
            watchlist=list(DEFAULT_WATCHLIST) if watchlist is None else watchlist,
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
        position = Position.model_validate_json(rows[0]["body"])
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

    @app.post("/positions/{position_id}/close")
    async def close_position(request: Request, position_id: str, user: User) -> Response:
        app.state.store.close_position(position_id, clock())
        return RedirectResponse("/", status_code=303)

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
            {name: _text(form, name) for name in Strategy.model_fields}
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
