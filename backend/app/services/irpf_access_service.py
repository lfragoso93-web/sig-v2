"""Authorized entry points for portfolio-scoped IRPF calculations."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access_context import PortfolioAccessContext
from app.repositories.portfolio_access_repository import get_accessible_portfolio
from app.services.irpf_bens_direitos_service import calc_bens_direitos
from app.services.irpf_canonical_capital_gains_service import (
    build_canonical_capital_gains,
)
from app.services.irpf_canonical_income_service import build_canonical_income

READ_PORTFOLIO_IRPF = "read:portfolio_irpf"


async def require_irpf_access(db: AsyncSession, access: PortfolioAccessContext) -> None:
    await get_accessible_portfolio(
        db, access, required_permission=READ_PORTFOLIO_IRPF
    )


async def read_irpf_assets(db: AsyncSession, access: PortfolioAccessContext, year: int):
    await require_irpf_access(db, access)
    return await calc_bens_direitos(db, access.portfolio_id, year)


async def read_irpf_capital_gains_bundle(
    db: AsyncSession, access: PortfolioAccessContext, year: int
):
    await require_irpf_access(db, access)
    return await build_canonical_capital_gains(db, access.portfolio_id, year)


async def read_irpf_capital_gains(
    db: AsyncSession, access: PortfolioAccessContext, year: int
):
    bundle = await read_irpf_capital_gains_bundle(db, access, year)
    return bundle.months


async def read_irpf_income_bundle(
    db: AsyncSession, access: PortfolioAccessContext, year: int
):
    await require_irpf_access(db, access)
    return await build_canonical_income(db, access.portfolio_id, year)


async def read_irpf_income(db: AsyncSession, access: PortfolioAccessContext, year: int):
    bundle = await read_irpf_income_bundle(db, access, year)
    return bundle.dividends, bundle.jcp
