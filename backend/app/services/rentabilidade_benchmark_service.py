"""Leitura DB-first dos benchmarks exibidos na página Rentabilidade."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from dateutil.relativedelta import relativedelta
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock, SYSTEM_CLOCK
from app.models.asset import Asset
from app.models.asset_price import AssetPrice
from app.models.rate_history import RateHistory


_IBOV_TICKERS = {"^BVSP", "IBOV", "IBOVESPA"}


def _month_start(value: date) -> date:
    return value.replace(day=1)


def _period_start(months: int, end_date: date) -> date | None:
    if months <= 0:
        return None
    return _month_start(end_date) - relativedelta(months=months - 1)


def _compound_percent(values: list[Decimal]) -> float:
    factor = Decimal("1")
    for value in values:
        factor *= Decimal("1") + value / Decimal("100")
    return round(float((factor - Decimal("1")) * Decimal("100")), 6)


async def _macro_monthly(
    db: AsyncSession,
    indicator: str,
    start_date: date | None,
    end_date: date,
) -> dict[str, float]:
    query = select(RateHistory).where(
        RateHistory.indicator == indicator,
        RateHistory.date <= end_date,
    )
    if start_date is not None:
        query = query.where(RateHistory.date >= start_date)
    result = await db.execute(query.order_by(RateHistory.date.asc()))

    grouped: dict[str, list[Decimal]] = defaultdict(list)
    for row in result.scalars().all():
        key = row.date.strftime("%Y-%m")
        if indicator == "CDI" and row.rate_daily is not None:
            grouped[key].append(Decimal(str(row.rate_daily)))
        elif indicator == "IPCA" and row.rate_monthly is not None:
            grouped[key] = [Decimal(str(row.rate_monthly))]

    return {key: _compound_percent(values) for key, values in grouped.items() if values}


async def _ibov_monthly(
    db: AsyncSession,
    start_date: date | None,
    end_date: date,
) -> dict[str, float]:
    asset_result = await db.execute(
        select(Asset).where(Asset.ticker.in_(_IBOV_TICKERS)).limit(1)
    )
    asset = asset_result.scalar_one_or_none()
    if asset is None:
        return {}

    upper_ts = datetime.combine(end_date, datetime.max.time(), tzinfo=timezone.utc)
    query = select(AssetPrice).where(
        AssetPrice.asset_id == asset.id,
        AssetPrice.timestamp <= upper_ts,
    )
    start_period: str | None = None
    if start_date is not None:
        start_period = start_date.strftime("%Y-%m")
        prev_month_start = _month_start(start_date) - relativedelta(months=1)
        lower_ts = datetime.combine(prev_month_start, datetime.min.time(), tzinfo=timezone.utc)
        query = query.where(AssetPrice.timestamp >= lower_ts)
    result = await db.execute(query.order_by(AssetPrice.timestamp.asc()))

    closes: dict[str, Decimal] = {}
    for row in result.scalars().all():
        closes[row.timestamp.strftime("%Y-%m")] = Decimal(str(row.close))

    returns: dict[str, float] = {}
    previous: Decimal | None = None
    for period in sorted(closes):
        current = closes[period]
        if previous not in (None, Decimal("0")) and (
            start_period is None or period >= start_period
        ):
            returns[period] = round(float((current / previous - Decimal("1")) * Decimal("100")), 6)
        previous = current
    return returns


async def get_persisted_monthly_benchmarks(
    db: AsyncSession,
    months: int = 12,
    end_date: date | None = None,
    clock: Clock = SYSTEM_CLOCK,
) -> dict:
    reference = end_date or clock.today()
    start = _period_start(months, reference)

    cdi = await _macro_monthly(db, "CDI", start, reference)
    ipca = await _macro_monthly(db, "IPCA", start, reference)
    ibov = await _ibov_monthly(db, start, reference)
    periods = sorted(set(cdi) | set(ipca) | set(ibov))

    return {
        "source": "persisted_benchmark_history",
        "start_date": start.isoformat() if start else None,
        "end_date": reference.isoformat(),
        "availability": {
            "IBOV": {"available": bool(ibov), "status": "available" if ibov else "awaiting_persisted_history"},
            "CDI": {"available": bool(cdi), "status": "available" if cdi else "awaiting_persisted_history"},
            "IPCA": {"available": bool(ipca), "status": "available" if ipca else "awaiting_persisted_history"},
        },
        "points": [
            {
                "period": period,
                "ibov_monthly_pct": ibov.get(period),
                "cdi_monthly_pct": cdi.get(period),
                "ipca_monthly_pct": ipca.get(period),
            }
            for period in periods
        ],
    }


async def _macro_daily(
    db: AsyncSession,
    indicator: str,
    start_date: date | None,
    end_date: date,
) -> dict[str, float]:
    query = select(RateHistory).where(
        RateHistory.indicator == indicator,
        RateHistory.date <= end_date,
    )
    if start_date is not None:
        query = query.where(RateHistory.date >= start_date)
    result = await db.execute(query.order_by(RateHistory.date.asc()))

    daily: dict[str, float] = {}
    for row in result.scalars().all():
        if row.rate_daily is not None:
            daily[row.date.isoformat()] = round(float(Decimal(str(row.rate_daily))), 6)
    return daily


async def _ibov_daily(
    db: AsyncSession,
    start_date: date | None,
    end_date: date,
) -> dict[str, float]:
    asset_result = await db.execute(
        select(Asset).where(Asset.ticker.in_(_IBOV_TICKERS)).limit(1)
    )
    asset = asset_result.scalar_one_or_none()
    if asset is None:
        return {}

    upper_ts = datetime.combine(end_date, datetime.max.time(), tzinfo=timezone.utc)
    query = select(AssetPrice).where(
        AssetPrice.asset_id == asset.id,
        AssetPrice.timestamp <= upper_ts,
    )
    start_iso: str | None = None
    if start_date is not None:
        start_iso = start_date.isoformat()
        # Busca até 15 dias antes para garantir o último fechamento útil anterior à janela
        lower_ts = datetime.combine(
            start_date - timedelta(days=15),
            datetime.min.time(),
            tzinfo=timezone.utc,
        )
        query = query.where(AssetPrice.timestamp >= lower_ts)
    result = await db.execute(query.order_by(AssetPrice.timestamp.asc()))

    closes: dict[str, Decimal] = {}
    for row in result.scalars().all():
        if row.close is not None and Decimal(str(row.close)) > 0:
            closes[row.timestamp.date().isoformat()] = Decimal(str(row.close))

    returns: dict[str, float] = {}
    previous: Decimal | None = None
    for day in sorted(closes):
        current = closes[day]
        if previous not in (None, Decimal("0")) and (
            start_iso is None or day >= start_iso
        ):
            returns[day] = round(
                float((current / previous - Decimal("1")) * Decimal("100")),
                6,
            )
        previous = current
    return returns


async def get_persisted_daily_benchmarks(
    db: AsyncSession,
    days: int = 30,
    end_date: date | None = None,
    clock: Clock = SYSTEM_CLOCK,
) -> dict:
    """Retorna retornos diários de CDI e IBOV lidos exclusivamente do banco.

    IPCA possui divulgação mensal e é reportado explicitamente como ``monthly_only``,
    sem interpolação artificial.
    """
    reference = end_date or clock.today()
    start = reference - timedelta(days=days) if days > 0 else None

    cdi = await _macro_daily(db, "CDI", start, reference)
    ibov = await _ibov_daily(db, start, reference)
    dates = sorted(set(cdi) | set(ibov))

    return {
        "source": "persisted_benchmark_history",
        "start_date": start.isoformat() if start else None,
        "end_date": reference.isoformat(),
        "availability": {
            "IBOV": {
                "available": bool(ibov),
                "status": "available" if ibov else "awaiting_persisted_history",
            },
            "CDI": {
                "available": bool(cdi),
                "status": "available" if cdi else "awaiting_persisted_history",
            },
            "IPCA": {
                "available": False,
                "status": "monthly_only",
            },
        },
        "points": [
            {
                "date": day,
                "ibov_daily_pct": ibov.get(day),
                "cdi_daily_pct": cdi.get(day),
                "ipca_daily_pct": None,
            }
            for day in dates
        ],
    }
