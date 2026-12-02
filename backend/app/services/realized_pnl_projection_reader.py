"""Leitura read-only do resultado realizado projetado por carteira."""

from __future__ import annotations

from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.asset_types import normalize_b3_equity_ticker
from app.models.transaction import Transaction
from app.services.corporate_action_position_reader import (
    load_global_corporate_actions_by_ticker,
)
from app.services.fx_rate_reader import load_transaction_usd_fx_rates
from app.services.portfolio_corporate_fraction_settlement_service import (
    apply_portfolio_corporate_fraction_settlements,
)
from app.services.portfolio_service import normalize_type
from app.services.position_timeline_projection import CanonicalRealizedDisposal
from app.services.snapshot_position_projection import project_transaction_timelines

_RENDA_FIXA_TYPE = "RENDA_FIXA"


async def load_realized_pnl_by_ticker(
    db: AsyncSession,
    portfolio_id: int,
    transactions: list[Transaction] | None = None,
) -> dict[str, float]:
    """Projeta PnL realizado sem reconstruir posição com regra paralela."""

    if transactions is None:
        result = await db.execute(
            select(Transaction)
            .where(Transaction.portfolio_id == portfolio_id)
            .order_by(Transaction.date.asc(), Transaction.id.asc())
        )
        loaded = list(result.scalars().all())
    else:
        loaded = list(transactions)

    filtered_transactions = [
        tx
        for tx in loaded
        if normalize_type(tx.asset_type) != _RENDA_FIXA_TYPE
    ]
    if not filtered_transactions:
        return {}

    normalized_tickers = [
        normalize_b3_equity_ticker(
            str(tx.ticker).strip().upper(),
            normalize_type(tx.asset_type),
        )
        for tx in filtered_transactions
    ]
    actions_by_ticker = await load_global_corporate_actions_by_ticker(
        db,
        normalized_tickers,
    )
    actions_by_ticker = await apply_portfolio_corporate_fraction_settlements(
        db,
        portfolio_id=portfolio_id,
        actions_by_ticker=actions_by_ticker,
    )
    fx_rates_by_date = await load_transaction_usd_fx_rates(db, filtered_transactions)
    timelines = project_transaction_timelines(
        transactions=filtered_transactions,
        actions_by_ticker=actions_by_ticker,
        target_date=datetime.now(UTC).date(),
        fx_rates_by_date=fx_rates_by_date,
    )
    return {
        ticker: float(projection.realized_pnl)
        for ticker, (projection, _, _) in timelines.items()
    }


async def load_realized_disposals(
    db: AsyncSession,
    portfolio_id: int,
    *,
    start_date: date,
    end_date: date,
) -> tuple[CanonicalRealizedDisposal, ...]:
    """Lê baixas canônicas no período preservando histórico para formar custo."""

    if end_date < start_date:
        raise ValueError("end_date deve ser igual ou posterior a start_date")

    result = await db.execute(
        select(Transaction)
        .where(
            Transaction.portfolio_id == portfolio_id,
            Transaction.date <= end_date,
        )
        .order_by(Transaction.date.asc(), Transaction.id.asc())
    )
    transactions = [
        tx
        for tx in result.scalars().all()
        if normalize_type(tx.asset_type) != _RENDA_FIXA_TYPE
    ]
    if not transactions:
        return ()

    normalized_tickers = sorted(
        {
            normalize_b3_equity_ticker(
                str(tx.ticker).strip().upper(),
                normalize_type(tx.asset_type),
            )
            for tx in transactions
        }
    )
    actions_by_ticker = await load_global_corporate_actions_by_ticker(
        db,
        normalized_tickers,
    )
    actions_by_ticker = await apply_portfolio_corporate_fraction_settlements(
        db,
        portfolio_id=portfolio_id,
        actions_by_ticker=actions_by_ticker,
    )
    fx_rates_by_date = await load_transaction_usd_fx_rates(db, transactions)
    timelines = project_transaction_timelines(
        transactions=transactions,
        actions_by_ticker=actions_by_ticker,
        target_date=end_date,
        fx_rates_by_date=fx_rates_by_date,
    )
    return tuple(
        disposal
        for projection, _, _ in timelines.values()
        for disposal in projection.realized_disposals
        if start_date <= disposal.disposal_date <= end_date
    )
