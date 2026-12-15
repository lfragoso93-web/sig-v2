from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access_context import PortfolioAccessContext, PortfolioAccessDenied
from app.core.auth import get_current_user
from app.core.database import get_read_db
from app.models.user import User
from app.services.treasury_service import (
    READ_TREASURY_POSITIONS,
    list_treasury_for_access,
)

router = APIRouter(prefix="/{portfolio_id}/treasury", tags=["treasury"])


@router.get("")
async def list_treasury_investments(
    portfolio_id: int,
    only_active: bool = False,
    db: AsyncSession = Depends(get_read_db),
    current_user: User = Depends(get_current_user),
):
    """
    Lista as posicoes de Tesouro Direto da carteira.

    Lotes sao derivados das transacoes com asset_type = 'tesouro_direto'.
    Cada lote retorna: ticker, purchase_price, quantity, invested_value,
    valor_atual, lucro_prejuizo, rentabilidade_pct.
    """
    access = PortfolioAccessContext.for_user(
        user_id=current_user.id,
        portfolio_id=portfolio_id,
        permissions=frozenset({READ_TREASURY_POSITIONS}),
    )
    try:
        return await list_treasury_for_access(db, access, only_active=only_active)
    except PortfolioAccessDenied as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
