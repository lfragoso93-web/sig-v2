"""Componentes compartilhados do snapshot TWR consolidado.

Este módulo contém apenas regras auxiliares reutilizadas pela fronteira canônica
de snapshots e pela checagem silenciosa de cobertura. Ele não executa backfill
nem representa um writer alternativo de ``PortfolioSnapshot``.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Mapping
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Iterable

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.asset_types import DEDICATED_PRICE_TYPES, NO_QUOTE_TYPES
from app.models.asset import AssetType
from app.models.portfolio_snapshot import PortfolioSnapshot
from app.models.transaction import OperationType, Transaction
from app.services.fx_rate_reader import is_usd_transaction

logger = logging.getLogger(__name__)

_ZERO = Decimal("0")
_MONEY = Decimal("0.01")
_TECHNICAL_EVENT_PREFIX = "Evento corporativo - troca de ticker"
_NON_MARKET_VALUATION_TYPES = NO_QUOTE_TYPES | DEDICATED_PRICE_TYPES


def decimal_value(value: object) -> Decimal:
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value or 0))


def _operation_value_brl(
    tx: Transaction,
    fx_rates_by_date: Mapping[date, Decimal] | None = None,
) -> tuple[Decimal, Decimal, Decimal]:
    saved = getattr(tx, "fx_rate", None)
    if saved is not None and decimal_value(saved) > _ZERO:
        fx_rate = decimal_value(saved)
    elif (
        is_usd_transaction(tx)
        and fx_rates_by_date is not None
        and tx.date in fx_rates_by_date
        and decimal_value(fx_rates_by_date[tx.date]) > _ZERO
    ):
        fx_rate = decimal_value(fx_rates_by_date[tx.date])
    else:
        fx_rate = Decimal("1")
    quantity = decimal_value(tx.quantity)
    price = decimal_value(tx.price) * fx_rate
    fees = decimal_value(tx.fees) * fx_rate
    return quantity, price, fees


def _is_technical_transaction(tx: Transaction) -> bool:
    return str(getattr(tx, "notes", "") or "").startswith(_TECHNICAL_EVENT_PREFIX)


def _transaction_asset_type(tx: Transaction) -> AssetType:
    raw = getattr(getattr(tx, "asset_type", None), "value", getattr(tx, "asset_type", None))
    try:
        return AssetType(str(raw))
    except (ValueError, TypeError):
        logger.warning(
            "[snapshot_twr] asset_type invalido para %s: %s; usando ACAO",
            getattr(tx, "ticker", "?"),
            raw,
        )
        return AssetType.ACAO


def build_open_quote_requirements(
    transactions: Iterable[Transaction],
    target_date: date,
    *,
    actions_by_ticker: Mapping[str, Iterable] | None = None,
) -> list[tuple[str, AssetType]]:
    """Retorna apenas posições abertas que dependem de cotação de mercado."""
    quantities: dict[str, Decimal] = defaultdict(lambda: _ZERO)
    asset_types: dict[str, AssetType] = {}

    incorporation_extinguish_dates: dict[str, list[date]] = defaultdict(list)
    if actions_by_ticker:
        seen_events: set[tuple[str, date]] = set()
        for actions in actions_by_ticker.values():
            for action in actions:
                spec = getattr(action, "incorporation_spec", None)
                if spec is None:
                    continue
                ev_date = getattr(action, "event_date", None)
                src_ticker = str(spec.get("source_ticker", "")).upper().strip()
                if ev_date is not None and src_ticker and ev_date <= target_date:
                    key = (src_ticker, ev_date)
                    if key not in seen_events:
                        seen_events.add(key)
                        incorporation_extinguish_dates[src_ticker].append(ev_date)
        for ev_dates in incorporation_extinguish_dates.values():
            ev_dates.sort()

    for tx in transactions:
        if tx.date > target_date:
            break
        ticker = str(tx.ticker).upper().strip()
        asset_types[ticker] = _transaction_asset_type(tx)
        quantity = decimal_value(tx.quantity)
        if tx.operation == OperationType.buy:
            quantities[ticker] += quantity
        elif tx.operation == OperationType.sell:
            quantities[ticker] -= quantity

    for src_ticker, ev_dates in incorporation_extinguish_dates.items():
        if src_ticker not in quantities:
            continue
        last_extinguish = ev_dates[-1]
        # Recalcula apenas movimentações posteriores à data efetiva da incorporação.
        post_qty = _ZERO
        for tx in transactions:
            if tx.date > target_date:
                break
            if str(tx.ticker).upper().strip() != src_ticker or tx.date <= last_extinguish:
                continue
            qty = decimal_value(tx.quantity)
            if tx.operation == OperationType.buy:
                post_qty += qty
            elif tx.operation == OperationType.sell:
                post_qty -= qty
        quantities[src_ticker] = post_qty

    return [
        (ticker, asset_types[ticker])
        for ticker, quantity in quantities.items()
        if quantity > 0 and asset_types[ticker] not in _NON_MARKET_VALUATION_TYPES
    ]


def calculate_transaction_components(
    transactions: Iterable[Transaction],
    target_date: date,
    *,
    fx_rates_by_date: Mapping[date, Decimal] | None = None,
) -> tuple[Decimal, Decimal]:
    """Calcula ganho realizado acumulado e fluxo externo líquido do dia."""
    states: dict[str, tuple[Decimal, Decimal]] = {}
    realized_pnl = _ZERO
    net_external_flow = _ZERO

    for tx in transactions:
        if tx.date > target_date:
            break

        ticker = str(tx.ticker).upper()
        quantity, price, fees = _operation_value_brl(
            tx,
            fx_rates_by_date=fx_rates_by_date,
        )
        held_quantity, held_cost = states.get(ticker, (_ZERO, _ZERO))
        technical = _is_technical_transaction(tx)

        if tx.operation == OperationType.buy:
            held_quantity += quantity
            held_cost += quantity * price + fees
            if tx.date == target_date and not technical:
                net_external_flow += quantity * price + fees

        elif tx.operation == OperationType.sell:
            sold = min(quantity, held_quantity)
            average_cost = held_cost / held_quantity if held_quantity > 0 else _ZERO
            realized_pnl += sold * (price - average_cost) - fees
            held_quantity -= sold
            held_cost -= sold * average_cost
            held_quantity = max(held_quantity, _ZERO)
            held_cost = max(held_cost, _ZERO)
            if tx.date == target_date and not technical:
                net_external_flow -= quantity * price - fees

        states[ticker] = (held_quantity, held_cost)

    return realized_pnl.quantize(_MONEY), net_external_flow.quantize(_MONEY)


def accumulated_dividends_at(
    accumulated_by_payment_date: dict[date, Decimal],
    target_date: date,
) -> Decimal:
    total = _ZERO
    for payment_date, value in accumulated_by_payment_date.items():
        if payment_date > target_date:
            break
        total = value
    return total


async def upsert_enriched_snapshots_batch(
    db: AsyncSession,
    snapshots: list[dict],
) -> None:
    if not snapshots:
        return
    now_utc = datetime.now(timezone.utc)
    for s in snapshots:
        s["updated_at"] = now_utc

    stmt = pg_insert(PortfolioSnapshot).values(snapshots)
    set_cols = {
        c.name: stmt.excluded[c.name]
        for c in PortfolioSnapshot.__table__.columns
        if c.name not in ("id", "portfolio_id", "snapshot_date", "created_at")
    }
    stmt = stmt.on_conflict_do_update(
        constraint="uq_snapshot_portfolio_date",
        set_=set_cols,
    )
    await db.execute(stmt)


async def default_upsert_enriched_snapshot(
    db: AsyncSession,
    portfolio_id: int,
    snapshot_date: date,
    values: dict,
) -> None:
    now_utc = datetime.now(timezone.utc)
    upsert_values = {**values, "updated_at": now_utc}
    stmt = (
        pg_insert(PortfolioSnapshot)
        .values(portfolio_id=portfolio_id, snapshot_date=snapshot_date, **upsert_values)
        .on_conflict_do_update(
            constraint="uq_snapshot_portfolio_date",
            set_=upsert_values,
        )
    )
    await db.execute(stmt)


upsert_enriched_snapshot = default_upsert_enriched_snapshot
