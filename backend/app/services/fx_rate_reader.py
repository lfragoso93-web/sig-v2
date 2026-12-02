"""Leitores DB-first para cotações cambiais persistidas."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.fx_rate import FxRate

USD_BRL_PAIR = "USD-BRL"
_USD_ASSET_TYPES = {"STOCK", "ETF_INTERNACIONAL"}


@dataclass(frozen=True, slots=True)
class PersistedFxRate:
    pair: str
    rate_date: date
    rate: Decimal


def _to_persisted(row: FxRate | None) -> PersistedFxRate | None:
    if row is None:
        return None
    return PersistedFxRate(
        pair=row.pair,
        rate_date=row.rate_date,
        rate=row.rate,
    )


async def load_latest_fx_rate(
    db: AsyncSession,
    *,
    pair: str,
) -> PersistedFxRate | None:
    """Retorna a última cotação persistida do par, sem consultar providers."""

    result = await db.execute(
        select(FxRate)
        .where(FxRate.pair == pair)
        .order_by(FxRate.rate_date.desc(), FxRate.id.desc())
        .limit(1)
    )
    return _to_persisted(result.scalar_one_or_none())


async def load_fx_rate_at_or_before(
    db: AsyncSession,
    *,
    pair: str,
    target_date: date,
) -> PersistedFxRate | None:
    """Resolve o último fixing persistido em ou antes da data-alvo."""

    result = await db.execute(
        select(FxRate)
        .where(
            FxRate.pair == pair,
            FxRate.rate_date <= target_date,
        )
        .order_by(FxRate.rate_date.desc(), FxRate.id.desc())
        .limit(1)
    )
    return _to_persisted(result.scalar_one_or_none())


async def load_usd_brl_rate_at_or_before(
    db: AsyncSession,
    target_date: date,
) -> PersistedFxRate | None:
    """Resolve USD/BRL persistido em ou antes da data-alvo."""

    return await load_fx_rate_at_or_before(
        db,
        pair=USD_BRL_PAIR,
        target_date=target_date,
    )


async def load_usd_brl_rates_for_dates(
    db: AsyncSession,
    target_dates: list[date],
) -> dict[date, PersistedFxRate]:
    """Resolve datas distintas usando somente `fx_rates` persistida.

    A implementação é deliberadamente simples e previsível: cada data distinta
    é resolvida pelo último fixing conhecido em ou antes dela. Não existe
    provider, fallback fixo ou mutação de banco neste leitor.
    """

    resolved: dict[date, PersistedFxRate] = {}
    for target_date in sorted(set(target_dates)):
        row = await load_usd_brl_rate_at_or_before(db, target_date)
        if row is not None:
            resolved[target_date] = row
    return resolved


async def load_latest_usd_brl_rate(db: AsyncSession) -> PersistedFxRate | None:
    """Atalho canônico para a última cotação USD/BRL persistida."""

    return await load_latest_fx_rate(db, pair=USD_BRL_PAIR)


def is_usd_transaction(tx: object) -> bool:
    """Indica se a transação é denominada em USD."""

    currency = str(getattr(tx, "currency", "BRL") or "BRL").strip().upper()
    raw_type = getattr(tx, "asset_type", "")
    asset_type = str(getattr(raw_type, "value", raw_type) or "").strip().upper()
    return currency == "USD" or asset_type in _USD_ASSET_TYPES


async def load_transaction_usd_fx_rates(
    db: AsyncSession,
    transactions: Iterable[object],
) -> dict[date, Decimal]:
    """Resolve cotações USD/BRL históricas persistidas para transações sem ``fx_rate``.

    Retorna dicionário vazio sem executar consultas quando todas as transações
    estão em BRL ou já possuem ``fx_rate`` positivo persistido.
    """

    needed_dates: set[date] = set()
    for tx in transactions:
        if not is_usd_transaction(tx):
            continue
        saved_rate = getattr(tx, "fx_rate", None)
        has_saved_rate = saved_rate is not None and Decimal(str(saved_rate or 0)) > 0
        tx_date = getattr(tx, "date", None)
        if not has_saved_rate and isinstance(tx_date, date):
            needed_dates.add(tx_date)

    if not needed_dates:
        return {}

    resolved = await load_usd_brl_rates_for_dates(db, sorted(needed_dates))
    return {target_date: row.rate for target_date, row in resolved.items()}
