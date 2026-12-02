"""Testes DB-first para benchmarks diários (CDI e IBOV) da página Rentabilidade."""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.database import Base
from app.models.asset import Asset
from app.models.asset_price import AssetPrice
from app.models.rate_history import RateHistory
from app.schemas.rentabilidade import DailyBenchmarkResponse
from app.services.rentabilidade_benchmark_service import (
    get_persisted_daily_benchmarks,
)


@pytest.mark.asyncio
async def test_get_persisted_daily_benchmarks_returns_cdi_ibov_and_explicit_monthly_ipca():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with factory() as db:
            ibov = Asset(ticker="^BVSP", name="Ibovespa", asset_type="ETF_NACIONAL", currency="BRL")
            db.add(ibov)
            await db.flush()

            db.add_all([
                # Prior trading day baseline before window start
                AssetPrice(
                    asset_id=ibov.id,
                    timestamp=datetime(2026, 3, 2, 18, 0, tzinfo=timezone.utc),
                    close=Decimal("100000.00"),
                    source="b3",
                ),
                AssetPrice(
                    asset_id=ibov.id,
                    timestamp=datetime(2026, 3, 3, 18, 0, tzinfo=timezone.utc),
                    close=Decimal("101000.00"),
                    source="b3",
                ),
                AssetPrice(
                    asset_id=ibov.id,
                    timestamp=datetime(2026, 3, 4, 18, 0, tzinfo=timezone.utc),
                    close=Decimal("100495.00"),
                    source="b3",
                ),
                RateHistory(indicator="CDI", date=date(2026, 3, 3), rate_daily=Decimal("0.045")),
                RateHistory(indicator="CDI", date=date(2026, 3, 4), rate_daily=Decimal("0.045")),
                RateHistory(indicator="IPCA", date=date(2026, 3, 1), rate_monthly=Decimal("0.42")),
            ])
            await db.commit()

            payload = await get_persisted_daily_benchmarks(
                db,
                days=2,
                end_date=date(2026, 3, 5),
            )
            validated = DailyBenchmarkResponse.model_validate(payload)
            assert validated.source == "persisted_benchmark_history"
            assert validated.availability["CDI"].available is True
            assert validated.availability["IBOV"].available is True
            assert validated.availability["IPCA"].available is False
            assert validated.availability["IPCA"].status == "monthly_only"

            by_date = {p.date: p for p in validated.points}
            assert by_date["2026-03-03"].cdi_daily_pct == pytest.approx(0.045)
            assert by_date["2026-03-03"].ibov_daily_pct == pytest.approx(1.0)
            assert by_date["2026-03-03"].ipca_daily_pct is None
            assert by_date["2026-03-04"].ibov_daily_pct == pytest.approx(-0.5)
    finally:
        await engine.dispose()
