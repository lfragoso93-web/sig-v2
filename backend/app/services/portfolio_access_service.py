"""Unified PortfolioAccessContext authorization helpers for portfolio-scoped routes."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access_context import PortfolioAccessContext, PortfolioAccessDenied
from app.models.portfolio import Portfolio
from app.repositories.portfolio_access_repository import get_accessible_portfolio

READ_PORTFOLIO = "read:portfolio"
WRITE_PORTFOLIO = "write:portfolio"
DELETE_PORTFOLIO = "delete:portfolio"
READ_PORTFOLIO_ANALYSIS = "read:portfolio_analysis"
READ_PORTFOLIO_TRANSACTIONS = "read:portfolio_transactions"
IMPORT_PORTFOLIO_CSV = "write:portfolio_csv_import"
EXPORT_PORTFOLIO_CSV = "read:portfolio_csv_export"
ADMIN_BACKFILL_SNAPSHOTS = "admin:backfill_portfolio_snapshots"


def build_user_portfolio_access(
    *,
    portfolio_id: int,
    user_id: int,
    permission: str,
    request_id: str | None = None,
) -> PortfolioAccessContext:
    """Build a USER PortfolioAccessContext, failing closed with PortfolioAccessDenied on invalid IDs."""
    if portfolio_id <= 0 or user_id <= 0:
        raise PortfolioAccessDenied("Carteira nao encontrada ou sem permissao")
    return PortfolioAccessContext.for_user(
        user_id=user_id,
        portfolio_id=portfolio_id,
        permissions=frozenset({permission}),
        request_id=request_id,
    )


async def authorize_portfolio_access(
    db: AsyncSession,
    access: PortfolioAccessContext,
    *,
    required_permission: str,
) -> Portfolio:
    """Authorize a portfolio-scoped operation via PortfolioAccessContext."""
    return await get_accessible_portfolio(
        db,
        access,
        required_permission=required_permission,
    )
