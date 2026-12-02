"""Resultado financeiro por ativo sem promover retorno simples a TWR."""
from __future__ import annotations

from collections import defaultdict

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.asset_display_names import format_asset_display_name
from app.core.asset_types import normalize_b3_equity_ticker
from app.models.transaction import OperationType, Transaction
from app.services.canonical_positions_service import get_canonical_portfolio_positions
from app.services.fx_rate_reader import is_usd_transaction, load_transaction_usd_fx_rates
from app.services.portfolio_service import _fetch_logos_batch, normalize_type
from app.services.realized_pnl_service import get_realized_pnl_by_ticker


def _pct(value: float, base: float) -> float | None:
    if base <= 0:
        return None
    return round(value / base * 100, 4)


async def _transaction_metadata(
    db: AsyncSession,
    portfolio_id: int,
    tickers: list[str] | set[str] | None = None,
) -> dict[str, dict]:
    if tickers is not None and not tickers:
        return {}
    query = (
        select(Transaction)
        .where(Transaction.portfolio_id == portfolio_id)
    )
    if tickers is not None:
        normalized_set = {str(t).strip().upper() for t in tickers if str(t).strip()}
        candidate_tickers = sorted(
            normalized_set | {f"{t}F" for t in normalized_set}
        )
        query = query.where(func.upper(Transaction.ticker).in_(candidate_tickers))
    query = query.order_by(Transaction.date.asc(), Transaction.id.asc())
    result = await db.execute(query)
    txs = list(result.scalars().all())
    fx_rates_by_date = (
        await load_transaction_usd_fx_rates(db, txs)
        if isinstance(db, AsyncSession) and txs
        else {}
    )
    metadata: dict[str, dict] = defaultdict(lambda: {"invested": 0.0, "asset_type": None})
    for tx in txs:
        raw_type = getattr(tx.asset_type, "value", tx.asset_type)
        norm_type = normalize_type(raw_type)
        ticker = normalize_b3_equity_ticker(
            str(tx.ticker or "").upper().strip(),
            norm_type,
        )
        if not ticker:
            continue
        metadata[ticker]["asset_type"] = str(raw_type or "")
        operation = getattr(tx.operation, "value", tx.operation)
        if str(operation).lower() in {OperationType.buy.value, "compra"}:
            saved_fx = getattr(tx, "fx_rate", None)
            if saved_fx is not None and float(saved_fx) > 0:
                fx = float(saved_fx)
            elif is_usd_transaction(tx) and getattr(tx, "date", None) in fx_rates_by_date:
                fx = float(fx_rates_by_date[tx.date])
            else:
                fx = 1.0
            metadata[ticker]["invested"] += (
                float(tx.quantity or 0) * float(tx.price or 0) + float(tx.fees or 0)
            ) * fx
    return dict(metadata)


async def get_canonical_asset_results(
    db: AsyncSession,
    portfolio_id: int,
    user_id: int,
) -> list[dict]:
    """Combina valuation canônico atual e PnL realizado canônico por ticker."""
    groups = await get_canonical_portfolio_positions(db, portfolio_id, user_id)
    realized_by_ticker = await get_realized_pnl_by_ticker(db, portfolio_id)

    open_tickers: set[str] = set()
    rows: list[dict] = []
    for group in groups:
        for position in group.get("positions", []):
            ticker = str(position.get("ticker") or "").upper().strip()
            if not ticker:
                continue
            open_tickers.add(ticker)
            invested = float(position.get("invested_value") or 0)
            current_raw = position.get("current_value")
            current = float(current_raw) if current_raw is not None else invested
            unrealized = round(current - invested, 2)
            realized = round(float(realized_by_ticker.get(ticker, 0)), 2)
            total = round(unrealized + realized, 2)
            rows.append({
                "ticker": ticker,
                "name": format_asset_display_name(
                    position.get("asset_label"),
                    ticker,
                    position.get("asset_type"),
                    fallback_label=ticker,
                ),
                "asset_type": position.get("asset_type"),
                "logo_url": position.get("logo_url"),
                "quantity": float(position.get("quantity") or 0),
                "avg_price": float(
                    position.get("average_price_brl")
                    if position.get("average_price_brl") is not None
                    else (position.get("average_price") or 0)
                ),
                "current_price": (
                    position.get("current_price_brl")
                    if position.get("current_price_brl") is not None
                    else position.get("current_price")
                ),
                "total_invested": round(invested, 2),
                "current_value": round(current, 2),
                "unrealized_pnl": unrealized,
                "unrealized_pct": _pct(unrealized, invested),
                "realized_pnl": realized,
                "total_pnl": total,
                "total_pnl_pct": _pct(total, invested),
                "is_open": True,
                "result_source": "canonical_positions_and_realized_pnl",
            })

    closed_tickers = [
        ticker
        for ticker, realized in realized_by_ticker.items()
        if ticker not in open_tickers and realized != 0
    ]
    metadata = await _transaction_metadata(db, portfolio_id, tickers=closed_tickers) if closed_tickers else {}
    closed_logos = await _fetch_logos_batch(db, closed_tickers) if closed_tickers else {}

    for ticker, realized in realized_by_ticker.items():
        if ticker in open_tickers or realized == 0:
            continue
        info = metadata.get(ticker, {})
        invested = round(float(info.get("invested") or 0), 2)
        rows.append({
            "ticker": ticker,
            "name": format_asset_display_name(
                None,
                ticker,
                info.get("asset_type"),
                fallback_label=ticker,
            ),
            "asset_type": info.get("asset_type"),
            "logo_url": closed_logos.get(ticker),
            "quantity": 0.0,
            "avg_price": 0.0,
            "current_price": None,
            "total_invested": invested,
            "current_value": 0.0,
            "unrealized_pnl": 0.0,
            "unrealized_pct": None,
            "realized_pnl": round(realized, 2),
            "total_pnl": round(realized, 2),
            "total_pnl_pct": _pct(realized, invested),
            "is_open": False,
            "result_source": "canonical_realized_pnl",
        })

    rows.sort(key=lambda row: (not row["is_open"], -abs(row["total_pnl"])))
    return rows
