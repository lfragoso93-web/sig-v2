"""Leitura canônica do estado de posições em uma data.

Mantém a projeção transaction-derived e eventos corporativos fora dos serviços de
valuation/snapshot para evitar dependências circulares e motores paralelos.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from decimal import Decimal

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
from app.services.snapshot_position_projection import project_snapshot_positions


class TickerState:
    """Estado projetado de um ticker em uma data."""

    __slots__ = (
        "ticker",
        "asset_type",
        "qty",
        "cost",
        "realized_pnl",
        "corporate_action_cash_flows",
        "pending_fraction_cost_basis",
        "is_usd",
    )

    def __init__(self, ticker: str, asset_type: str, is_usd: bool = False):
        self.ticker = ticker
        self.asset_type = asset_type
        self.qty = Decimal("0")
        self.cost = Decimal("0")
        self.realized_pnl = Decimal("0")
        self.corporate_action_cash_flows = ()
        self.pending_fraction_cost_basis = Decimal("0")
        self.is_usd = is_usd


async def build_positions_at(
    db: AsyncSession,
    portfolio_id: int,
    target_date: date,
    *,
    transactions: list[Transaction] | None = None,
    fx_rates_by_date: Mapping[date, Decimal] | None = None,
) -> dict[str, TickerState]:
    if transactions is None:
        result = await db.execute(
            select(Transaction)
            .where(
                Transaction.portfolio_id == portfolio_id,
                Transaction.date <= target_date,
            )
            .order_by(Transaction.date.asc(), Transaction.id.asc())
        )
        transactions = list(result.scalars().all())
    else:
        transactions = [tx for tx in transactions if tx.date <= target_date]
    if not transactions:
        return {}

    normalized_tickers = sorted(
        {
            normalize_b3_equity_ticker(
                str(tx.ticker).strip().upper(),
                str(getattr(tx.asset_type, "value", tx.asset_type) or "").upper(),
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
    resolved_fx = (
        fx_rates_by_date
        if fx_rates_by_date is not None
        else await load_transaction_usd_fx_rates(db, transactions)
    )
    projections = project_snapshot_positions(
        transactions=transactions,
        actions_by_ticker=actions_by_ticker,
        target_date=target_date,
        include_pending_fractions=True,
        include_corporate_action_cash_flows=True,
        fx_rates_by_date=resolved_fx,
    )

    states: dict[str, TickerState] = {}
    for ticker, (projection, asset_type, is_usd) in projections.items():
        state = TickerState(ticker, asset_type, is_usd=is_usd)
        state.qty = projection.quantity
        state.cost = projection.total_cost
        state.realized_pnl = projection.realized_pnl
        state.corporate_action_cash_flows = projection.corporate_action_cash_flows
        state.pending_fraction_cost_basis = sum(
            (
                Decimal(str(pf.cost_basis_brl))
                for pf in projection.pending_corporate_action_fractions
            ),
            Decimal("0"),
        )
        states[ticker] = state

    return states
