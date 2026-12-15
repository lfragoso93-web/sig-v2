from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.clock import FrozenClock
from app.middleware.request_id import RequestIdMiddleware, get_current_request_id
from app.services.portfolio_snapshot_read_service import get_enriched_daily_evolution
from app.services.rentabilidade_benchmark_service import (
    get_persisted_daily_benchmarks,
    get_persisted_monthly_benchmarks,
)


@pytest.mark.asyncio
async def test_request_id_middleware_generates_and_propagates_header() -> None:
    observed_ids: list[str] = []

    async def dummy_app(scope, receive, send):
        observed_ids.append(get_current_request_id())
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    middleware = RequestIdMiddleware(dummy_app)

    sent: list[dict] = []

    async def send(msg):
        sent.append(msg)

    async def receive():
        return {"type": "http.request", "body": b""}

    # 1. Sem header -> gera ID de 16 hex
    await middleware({"type": "http", "headers": []}, receive, send)
    start_headers = dict(sent[0]["headers"])
    generated = start_headers[b"x-request-id"].decode("ascii")
    assert len(generated) == 16
    assert observed_ids[-1] == generated

    # 2. Com header seguro -> propaga
    sent.clear()
    await middleware(
        {"type": "http", "headers": [(b"x-request-id", b"req-trace-123")]},
        receive,
        send,
    )
    assert dict(sent[0]["headers"])[b"x-request-id"] == b"req-trace-123"
    assert observed_ids[-1] == "req-trace-123"

    # 3. Com header malformado (injeção) -> ignora e gera novo
    sent.clear()
    await middleware(
        {"type": "http", "headers": [(b"x-request-id", b"bad\r\nid")]},
        receive,
        send,
    )
    sanitized = dict(sent[0]["headers"])[b"x-request-id"].decode("ascii")
    assert sanitized != "bad\r\nid"
    assert len(sanitized) == 16


def test_read_only_routers_use_get_read_db() -> None:
    for rel in [
        "app/routers/public_assets.py",
        "app/routers/fx.py",
        "app/routers/positions.py",
        "app/routers/irpf.py",
        "app/routers/treasury.py",
        "app/routers/recommended_portfolios.py",
    ]:
        src = Path(rel).read_text(encoding="utf-8")
        assert "get_read_db" in src, f"{rel} deve usar get_read_db"


@pytest.mark.asyncio
async def test_read_services_accept_frozen_clock() -> None:
    frozen = FrozenClock(datetime(2026, 6, 15, 12, 0, tzinfo=timezone.utc))
    db = AsyncMock()
    empty_result = MagicMock()
    empty_result.scalars.return_value.all.return_value = []
    empty_result.all.return_value = []
    db.execute.return_value = empty_result

    daily = await get_enriched_daily_evolution(db, portfolio_id=1, days=30, clock=frozen)
    assert daily == []

    monthly_bench = await get_persisted_monthly_benchmarks(db, months=6, clock=frozen)
    assert monthly_bench["end_date"] == "2026-06-15"

    daily_bench = await get_persisted_daily_benchmarks(db, days=7, clock=frozen)
    assert daily_bench["end_date"] == "2026-06-15"
    assert daily_bench["start_date"] == "2026-06-08"
