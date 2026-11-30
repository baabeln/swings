"""Real normalization and allowlisting with only the HTTP boundary faked."""

from dataclasses import replace
from datetime import UTC, datetime

import httpx
import pytest

from swings.config import Config
from swings.market import MarketError, Tradier, normalize_quote
from swings.state import Store


@pytest.mark.parametrize("shape", ["singleton", "list", "null"])
async def test_shapes_and_timestamp_provenance(config: Config, shape: str) -> None:
    now = datetime(2026, 11, 30, 18, tzinfo=UTC)
    raw = {
        "symbol": "XYZ",
        "bid": 99,
        "ask": 100,
        "last": 99.5,
        "bidsize": 5,
        "bid_date": now.timestamp() * 1000,
        "ask_date": now.timestamp() * 1000,
        "trade_date": now.timestamp() * 1000,
        "greeks": {"updated_at": "2026-11-30T17:00:00Z", "mid_iv": 0.3},
    }
    value = raw if shape == "singleton" else [raw] if shape == "list" else None
    store = Store(config.data_dir / "market.db")
    provider = Tradier(
        replace(config, tradier_key="synthetic-fake-token"),
        store,
        clock=lambda: now,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"quotes": {"quote": value}})
        ),
    )
    if shape == "null":
        with pytest.raises(MarketError, match="missing_contract"):
            await provider.quotes(["XYZ"])
    else:
        quote = (await provider.quotes(["XYZ"]))[0]
        assert quote.bid_at == now and quote.greek_at != quote.bid_at
        assert quote.bid_size == 5 and quote.raw == raw
    await provider.close()
    store.close()


async def test_read_only_origin_and_header_boundary(config: Config) -> None:
    store = Store(config.data_dir / "market.db")
    seen = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert request.headers["Authorization"] == "Bearer synthetic-fake-token"
        assert "synthetic-fake-token" not in str(request.url)
        assert request.method == "GET" and request.url.host == "sandbox.tradier.com"
        return httpx.Response(200, json={"expirations": {"date": "2026-12-18"}})

    provider = Tradier(
        replace(
            config,
            tradier_key="synthetic-fake-token",
            tradier_origin="https://sandbox.tradier.com/v1",
        ),
        store,
        transport=httpx.MockTransport(respond),
    )
    await provider.expirations("XYZ")
    await provider.expirations("XYZ")
    assert len(seen) == 1
    with pytest.raises(ValueError, match="allowlisted"):
        await provider._get("accounts/orders", {})  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        await provider.quotes(["XYZ&token=secret"])
    await provider.close()
    store.close()


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (401, "authentication_rejected"),
        (403, "authentication_rejected"),
        (429, "throttled"),
        (302, "http_302"),
        (500, "http_500"),
    ],
)
async def test_failures_are_classified_and_redacted(
    config: Config, caplog, status: int, code: str
) -> None:
    store = Store(config.data_dir / "market.db")
    provider = Tradier(
        replace(config, tradier_key="synthetic-fake-token"),
        store,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                status,
                text="sensitive-source-body synthetic-fake-token",
                headers={"Retry-After": "9"},
            )
        ),
    )
    with pytest.raises(MarketError) as error:
        await provider.quotes(["XYZ"])
    assert error.value.code == code
    assert "synthetic-fake-token" not in str(error.value) + caplog.text
    assert "sensitive-source-body" not in str(error.value) + caplog.text
    if status in {401, 403}:
        assert store.document("capability", "current") == '{"verified":false}'
    await provider.close()
    store.close()


async def test_transport_schema_and_budget(config: Config) -> None:
    store = Store(config.data_dir / "market.db")
    provider = Tradier(
        replace(config, tradier_key="synthetic-fake-token", requests_per_minute=1),
        store,
        transport=httpx.MockTransport(lambda request: httpx.Response(200, text="not JSON")),
    )
    with pytest.raises(MarketError, match="malformed_schema"):
        await provider.quotes(["XYZ"])
    with pytest.raises(MarketError, match="local_budget"):
        await provider.quotes(["XYZ"])
    assert store.rows("SELECT rejection FROM captures")[0][0] == "malformed_schema"
    await provider.close()
    store.close()


@pytest.mark.parametrize(
    "field,value",
    [("bid", 0), ("ask", -1), ("bid_date", None), ("contract_size", 10), ("root_symbol", "XYZ1")],
)
def test_invalid_quote_evidence_is_not_disguised(config: Config, field: str, value: object) -> None:
    now = datetime(2026, 11, 30, 18, tzinfo=UTC)
    raw = {
        "symbol": "XYZ261218C00100000",
        "underlying": "XYZ",
        "root_symbol": "XYZ",
        "option_type": "call",
        "expiration_date": "2026-12-18",
        "strike": 100,
        "contract_size": 100,
        "bid": 5,
        "ask": 5.2,
        "last": 5.1,
        "bid_date": now.timestamp() * 1000,
        "ask_date": now.timestamp() * 1000,
        "trade_date": now.timestamp() * 1000,
        "greeks": {"updated_at": 1234567890},
    }
    raw[field] = value
    quote = normalize_quote(raw, config, now)
    assert quote.raw[field] == value and quote.rejections
    assert quote.greek_at is None
    if field in {"root_symbol", "contract_size"}:
        assert not quote.standard
