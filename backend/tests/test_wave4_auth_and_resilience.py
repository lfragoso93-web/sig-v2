"""Unit tests for Wave 4: unified PortfolioAccessContext routes and HTTP provider resilience."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi import BackgroundTasks, HTTPException

from app.core.access_context import PortfolioAccessDenied
from app.integrations.http_resilience import (
    ProviderCircuitBreaker,
    ProviderCircuitOpenError,
    resilient_get,
)
from app.routers import admin as admin_router
from app.routers import portfolios as portfolios_router
from app.routers import transactions as transactions_router
from app.services.portfolio_access_service import (
    READ_PORTFOLIO,
    build_user_portfolio_access,
)


def _denied_db() -> AsyncMock:
    db = AsyncMock()
    result = Mock()
    result.scalar_one_or_none.return_value = None
    db.execute.return_value = result
    return db


def test_build_user_portfolio_access_rejects_non_positive_ids() -> None:
    with pytest.raises(PortfolioAccessDenied):
        build_user_portfolio_access(portfolio_id=0, user_id=1, permission=READ_PORTFOLIO)
    with pytest.raises(PortfolioAccessDenied):
        build_user_portfolio_access(portfolio_id=-5, user_id=1, permission=READ_PORTFOLIO)
    with pytest.raises(PortfolioAccessDenied):
        build_user_portfolio_access(portfolio_id=1, user_id=0, permission=READ_PORTFOLIO)


@pytest.mark.asyncio
async def test_portfolios_routes_enforce_portfolio_access_context_before_service() -> None:
    db = _denied_db()
    user = SimpleNamespace(id=7)

    with pytest.raises(PortfolioAccessDenied):
        await portfolios_router.get_user_portfolio(portfolio_id=99, db=db, current_user=user)
    with pytest.raises(PortfolioAccessDenied):
        await portfolios_router.delete_user_portfolio(portfolio_id=99, db=db, current_user=user)
    with pytest.raises(PortfolioAccessDenied):
        await portfolios_router.asset_distribution(portfolio_id=99, db=db, current_user=user)
    with pytest.raises(PortfolioAccessDenied):
        await portfolios_router.intraday_reconciliation(portfolio_id=99, db=db, current_user=user)
    with pytest.raises(PortfolioAccessDenied):
        await portfolios_router.get_portfolio_analysis(portfolio_id=99, db=db, current_user=user)

    assert db.execute.await_count == 5


@pytest.mark.asyncio
async def test_transactions_read_routes_enforce_portfolio_access_context() -> None:
    db = _denied_db()
    user = SimpleNamespace(id=7)

    with pytest.raises(PortfolioAccessDenied):
        await transactions_router.list_transactions(portfolio_id=99, db=db, current_user=user)
    with pytest.raises(PortfolioAccessDenied):
        await transactions_router.list_transaction_classes(
            portfolio_id=99, db=db, current_user=user
        )

    assert db.execute.await_count == 2


@pytest.mark.asyncio
async def test_admin_snapshot_backfill_one_validates_portfolio_via_system_context() -> None:
    db = _denied_db()
    bg = BackgroundTasks()

    with pytest.raises(HTTPException) as invalid_exc:
        await admin_router.admin_snapshot_backfill_one(
            portfolio_id=0,
            background_tasks=bg,
            force=False,
            db=db,
            _=SimpleNamespace(id=1),
        )
    assert invalid_exc.value.status_code == 404
    assert bg.tasks == []

    with pytest.raises(PortfolioAccessDenied):
        await admin_router.admin_snapshot_backfill_one(
            portfolio_id=999,
            background_tasks=bg,
            force=False,
            db=db,
            _=SimpleNamespace(id=1),
        )
    assert bg.tasks == []
    assert db.execute.await_count == 1


@pytest.mark.asyncio
async def test_resilient_get_retries_transient_503_and_recovers(monkeypatch) -> None:
    sleeps: list[float] = []

    async def _fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr("app.integrations.http_resilience.asyncio.sleep", _fake_sleep)

    req = httpx.Request("GET", "https://example.test/quote")
    responses = [
        httpx.Response(503, request=req),
        httpx.Response(429, headers={"Retry-After": "1.5"}, request=req),
        httpx.Response(200, json={"ok": True}, request=req),
    ]
    client = AsyncMock(spec=httpx.AsyncClient)
    client.get.side_effect = responses
    breaker = ProviderCircuitBreaker(failure_threshold=3, cooldown_seconds=30.0)

    resp = await resilient_get(
        client,
        "https://example.test/quote",
        provider="test_provider",
        max_retries=2,
        base_backoff_seconds=0.5,
        max_backoff_seconds=4.0,
        breaker=breaker,
    )

    assert resp.status_code == 200
    assert client.get.await_count == 3
    assert sleeps == [0.5, 1.5]
    assert breaker.snapshot()["test_provider"]["consecutive_failures"] == 0
    assert breaker.snapshot()["test_provider"]["state"] == "closed"


@pytest.mark.asyncio
async def test_resilient_get_does_not_retry_404() -> None:
    req = httpx.Request("GET", "https://example.test/missing")
    client = AsyncMock(spec=httpx.AsyncClient)
    client.get.return_value = httpx.Response(404, request=req)
    breaker = ProviderCircuitBreaker(failure_threshold=2, cooldown_seconds=30.0)

    resp = await resilient_get(
        client,
        "https://example.test/missing",
        provider="test_404",
        max_retries=2,
        breaker=breaker,
    )

    assert resp.status_code == 404
    assert client.get.await_count == 1
    assert breaker.snapshot()["test_404"]["consecutive_failures"] == 0


@pytest.mark.asyncio
async def test_circuit_breaker_opens_on_consecutive_timeouts_and_recovers(monkeypatch) -> None:
    async def _no_sleep(_delay: float) -> None:
        return None

    monkeypatch.setattr("app.integrations.http_resilience.asyncio.sleep", _no_sleep)

    client = AsyncMock(spec=httpx.AsyncClient)
    client.get.side_effect = httpx.ReadTimeout("timed out")
    breaker = ProviderCircuitBreaker(failure_threshold=2, cooldown_seconds=30.0)

    for _ in range(2):
        with pytest.raises(httpx.ReadTimeout):
            await resilient_get(
                client,
                "https://example.test/slow",
                provider="slow_provider",
                max_retries=1,
                base_backoff_seconds=0.01,
                breaker=breaker,
            )

    assert breaker.snapshot()["slow_provider"]["state"] == "open"
    assert breaker.snapshot()["slow_provider"]["total_opens"] == 1

    with pytest.raises(ProviderCircuitOpenError):
        await resilient_get(
            client,
            "https://example.test/slow",
            provider="slow_provider",
            breaker=breaker,
        )

    # Simulate cooldown expiry and successful half-open probe
    breaker._states["slow_provider"].opened_until_monotonic = 0.0
    req = httpx.Request("GET", "https://example.test/slow")
    client.get.side_effect = None
    client.get.return_value = httpx.Response(200, request=req)

    resp = await resilient_get(
        client,
        "https://example.test/slow",
        provider="slow_provider",
        breaker=breaker,
    )
    assert resp.status_code == 200
    assert breaker.snapshot()["slow_provider"]["state"] == "closed"
    assert breaker.snapshot()["slow_provider"]["consecutive_failures"] == 0


@pytest.mark.asyncio
async def test_resilient_get_invokes_before_retry_for_rate_limit_accounting(monkeypatch) -> None:
    async def _no_sleep(_delay: float) -> None:
        return None

    monkeypatch.setattr("app.integrations.http_resilience.asyncio.sleep", _no_sleep)

    req = httpx.Request("GET", "https://example.test/budgeted")
    client = AsyncMock(spec=httpx.AsyncClient)
    client.get.side_effect = [
        httpx.Response(503, request=req),
        httpx.Response(502, request=req),
        httpx.Response(200, request=req),
    ]
    before_retry = AsyncMock()
    breaker = ProviderCircuitBreaker(failure_threshold=3, cooldown_seconds=30.0)

    resp = await resilient_get(
        client,
        "https://example.test/budgeted",
        provider="budgeted_provider",
        max_retries=2,
        base_backoff_seconds=0.01,
        breaker=breaker,
        before_retry=before_retry,
    )

    assert resp.status_code == 200
    assert client.get.await_count == 3
    assert before_retry.await_count == 2
