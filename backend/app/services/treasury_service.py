"""
Treasury service — lê posições diretamente da tabela transactions.

Cada linha de transação com asset_type = 'tesouro_direto' representa uma compra
ou venda/resgate de Tesouro Direto. O ticker informado pelo usuário é resolvido
pelo catálogo persistido e a cotação atual vem exclusivamente de ``assets.last_price``.
"""
from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access_context import PortfolioAccessContext, PortfolioAccessDenied
from app.models.transaction import OperationType, Transaction
from app.repositories.portfolio_access_repository import get_accessible_portfolio
from app.services.persisted_current_price_query_service import (
    get_persisted_current_prices,
)
from app.services.treasury_catalog_query_service import (
    get_persisted_treasury_commercial_names,
)
from app.services.treasury_catalog_service import resolve_treasury_symbol

TREASURY_ASSET_TYPES = {"tesouro_direto", "tesouro direto", "treasury", "TESOURO_DIRETO"}
READ_TREASURY_POSITIONS = "read_treasury_positions"


def _is_treasury(asset_type: Optional[str]) -> bool:
    if not asset_type:
        return False
    raw = asset_type.value if hasattr(asset_type, "value") else str(asset_type)
    return raw.strip().lower() in {item.lower() for item in TREASURY_ASSET_TYPES}


async def list_treasury_for_access(
    db: AsyncSession,
    access: PortfolioAccessContext,
    only_active: bool = False,
) -> list[dict]:
    await get_accessible_portfolio(
        db, access, required_permission=READ_TREASURY_POSITIONS
    )

    stmt = (
        select(Transaction)
        .where(Transaction.portfolio_id == access.portfolio_id)
        .order_by(Transaction.date.asc(), Transaction.id.asc())
    )

    result = await db.execute(stmt)
    all_txs = result.scalars().all()
    treasury_txs = [tx for tx in all_txs if _is_treasury(tx.asset_type)]
    return await enrich_with_current_prices(db, treasury_txs, only_active=only_active)


async def list_treasury(
    db: AsyncSession,
    portfolio_id: int,
    user_id: int,
    only_active: bool = False,
) -> list[dict]:
    access = PortfolioAccessContext.for_user(
        user_id=user_id,
        portfolio_id=portfolio_id,
        permissions=frozenset({READ_TREASURY_POSITIONS}),
    )
    try:
        return await list_treasury_for_access(db, access, only_active=only_active)
    except PortfolioAccessDenied as exc:
        raise HTTPException(status_code=403, detail="Acesso negado ao portfolio.") from exc


async def get_treasury_by_portfolio(
    db: AsyncSession,
    portfolio_id: int,
    only_active: bool = False,
) -> list[Transaction]:
    stmt = (
        select(Transaction)
        .where(
            Transaction.portfolio_id == portfolio_id,
            Transaction.operation == OperationType.buy,
        )
        .order_by(Transaction.date.desc())
    )

    result = await db.execute(stmt)
    all_txs = result.scalars().all()
    return [tx for tx in all_txs if _is_treasury(tx.asset_type)]


async def _resolve_symbol(db: AsyncSession, raw_ticker: str) -> str:
    return await resolve_treasury_symbol(db, raw_ticker) or raw_ticker


async def enrich_with_current_prices(
    db: AsyncSession,
    transactions: list[Transaction],
    *,
    only_active: bool = False,
) -> list[dict]:
    """Enriquece lotes de Tesouro somente com preços persistidos, abatendo resgates FIFO."""

    if not transactions:
        return []

    symbol_by_raw: dict[str, str] = {}
    for tx in transactions:
        raw = str(tx.ticker or "")
        if raw not in symbol_by_raw:
            symbol_by_raw[raw] = await _resolve_symbol(db, raw)

    # Projeta quantidade remanescente por lote de compra abatendo vendas/resgates FIFO
    indexed_txs = list(enumerate(transactions))
    ordered_txs = sorted(
        indexed_txs,
        key=lambda item: (getattr(item[1], "date", date.min), getattr(item[1], "id", 0) or 0, item[0]),
    )
    lots_by_symbol: dict[str, list[dict]] = {}
    for orig_idx, tx in ordered_txs:
        raw = str(tx.ticker or "")
        sym_key = symbol_by_raw.get(raw, raw).strip().lower()
        op_raw = getattr(tx, "operation", OperationType.buy)
        op_val = op_raw.value if isinstance(op_raw, OperationType) else str(op_raw).lower()
        qty = float(getattr(tx, "quantity", 0) or 0)
        if qty <= 0:
            continue
        if op_val in (OperationType.sell.value, "venda", "resgate"):
            to_redeem = qty
            for lot in lots_by_symbol.get(sym_key, []):
                if to_redeem <= 1e-9:
                    break
                if lot["remaining_qty"] <= 1e-9:
                    continue
                consumed = min(lot["remaining_qty"], to_redeem)
                lot["remaining_qty"] -= consumed
                to_redeem -= consumed
        else:
            lots_by_symbol.setdefault(sym_key, []).append(
                {
                    "tx": tx,
                    "orig_idx": orig_idx,
                    "original_qty": qty,
                    "remaining_qty": qty,
                }
            )

    symbols = sorted({s for s in symbol_by_raw.values() if s})
    persisted_prices = await get_persisted_current_prices(
        db,
        symbols,
        asset_type="TESOURO_DIRETO",
    )
    commercial_names = await get_persisted_treasury_commercial_names(db, symbols)
    price_map = {
        str(symbol).strip().lower(): price
        for symbol, price in persisted_prices.items()
    }

    all_lots = [lot for lots in lots_by_symbol.values() for lot in lots]
    all_lots.sort(key=lambda item: item["orig_idx"])

    result = []
    for lot in all_lots:
        tx = lot["tx"]
        remaining_qty = float(lot["remaining_qty"])
        is_active = remaining_qty > 1e-9
        if only_active and not is_active:
            continue

        purchase_price = float(tx.price)
        original_qty = float(lot["original_qty"])
        raw_fees = getattr(tx, "fees", 0)
        fees = float(raw_fees) if isinstance(raw_fees, (int, float, Decimal)) else 0.0
        proportion = (remaining_qty / original_qty) if original_qty > 0 else 0.0
        effective_qty = remaining_qty if is_active else 0.0
        invested_value = round((effective_qty * purchase_price) + (fees * proportion), 2)

        raw_ticker = str(tx.ticker or "")
        brapi_symbol = symbol_by_raw.get(raw_ticker, raw_ticker)
        commercial_name = commercial_names.get(
            brapi_symbol.strip().lower(),
            brapi_symbol or raw_ticker,
        )
        current_price = price_map.get(brapi_symbol.strip().lower())
        valor_atual = None
        lucro_prejuizo = None
        rentabilidade_pct = None

        if is_active and current_price is not None and current_price > 0 and invested_value > 0:
            valor_atual = round(effective_qty * current_price, 2)
            lucro_prejuizo = round(valor_atual - invested_value, 2)
            rentabilidade_pct = round((lucro_prejuizo / invested_value) * 100, 4)

        purchase_date = tx.date
        result.append({
            "id": tx.id,
            "portfolio_id": tx.portfolio_id,
            "brapi_name": brapi_symbol or raw_ticker,
            "brapi_symbol": brapi_symbol,
            "commercial_name": commercial_name,
            "ticker": raw_ticker,
            "purchase_price": purchase_price,
            "quantity": round(effective_qty, 8),
            "invested_value": invested_value,
            "purchase_date": purchase_date.isoformat() if isinstance(purchase_date, date) else purchase_date,
            "maturity_date": None,
            "is_active": is_active,
            "current_price": current_price,
            "valor_atual": valor_atual,
            "lucro_prejuizo": lucro_prejuizo,
            "rentabilidade_pct": rentabilidade_pct,
            "quantidade_cotas": round(effective_qty, 6),
            "notes": tx.notes,
        })

    return result
