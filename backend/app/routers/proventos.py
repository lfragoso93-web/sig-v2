from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access_context import PortfolioAccessContext
from app.core.database import get_db, get_read_db
from app.core.deps import get_current_user
from app.models.dividend_enums import DividendStatus, DividendType
from app.models.user import User
from app.schemas.proventos import (
    ProventosCalendarForecastResponse,
    ProventosDistributionResponse,
    ProventosListResponse,
    ProventosMonthlyHistoryResponse,
    ProventosSummaryResponse,
)
from app.services.proventos_forecast_service import get_calendar_and_forecast
from app.services.proventos_service import (
    READ_PORTFOLIO_PROVENTOS,
    get_distribution,
    get_monthly_history,
    get_summary,
    list_items,
)

router = APIRouter(prefix="/portfolios/{portfolio_id}/proventos", tags=["proventos"])


def _access_context(portfolio_id: int, user: User) -> PortfolioAccessContext:
    if portfolio_id <= 0:
        raise HTTPException(status_code=404, detail="Carteira nao encontrada.")
    return PortfolioAccessContext.for_user(
        user_id=user.id,
        portfolio_id=portfolio_id,
        permissions=frozenset({READ_PORTFOLIO_PROVENTOS}),
    )


def _parse_status(status: str | None) -> DividendStatus | None:
    if not status:
        return None
    try:
        return DividendStatus(status.upper())
    except ValueError:
        raise HTTPException(
            status_code=422, detail="Status invalido. Use RECEBIDO ou A_RECEBER."
        )


def _parse_dividend_type(dividend_type: str | None) -> DividendType | None:
    if not dividend_type:
        return None
    try:
        return DividendType(dividend_type.upper())
    except ValueError:
        valid = ", ".join(t.value for t in DividendType)
        raise HTTPException(
            status_code=422, detail=f"Tipo de provento invalido. Use um de: {valid}."
        )


@router.get("/summary", response_model=ProventosSummaryResponse)
async def proventos_summary(
    portfolio_id: int,
    status: str | None = Query(None),
    year: int | None = Query(None),
    asset_type: str | None = Query(None),
    dividend_type: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    access = _access_context(portfolio_id, current_user)
    return await get_summary(
        db,
        access,
        status=_parse_status(status),
        year=year,
        asset_type=asset_type,
        dividend_type=_parse_dividend_type(dividend_type),
    )


@router.get("", response_model=ProventosListResponse)
async def list_proventos(
    portfolio_id: int,
    status: str | None = Query(None),
    year: int | None = Query(None),
    asset_type: str | None = Query(None),
    dividend_type: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    access = _access_context(portfolio_id, current_user)
    return await list_items(
        db,
        access,
        status=_parse_status(status),
        year=year,
        asset_type=asset_type,
        dividend_type=_parse_dividend_type(dividend_type),
        page=page,
        page_size=page_size,
    )


@router.get(
    "/historico-mensal",
    response_model=list[ProventosMonthlyHistoryResponse],
)
async def proventos_historico_mensal(
    portfolio_id: int,
    status: str | None = Query(None),
    year: int | None = Query(None),
    asset_type: str | None = Query(None),
    dividend_type: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    access = _access_context(portfolio_id, current_user)
    return await get_monthly_history(
        db,
        access,
        status=_parse_status(status),
        year=year,
        asset_type=asset_type,
        dividend_type=_parse_dividend_type(dividend_type),
    )


@router.get(
    "/distribuicao",
    response_model=list[ProventosDistributionResponse],
)
async def proventos_distribuicao(
    portfolio_id: int,
    months: int = Query(12, ge=1, le=120),
    status: str | None = Query(None),
    year: int | None = Query(None),
    asset_type: str | None = Query(None),
    dividend_type: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    access = _access_context(portfolio_id, current_user)
    return await get_distribution(
        db,
        access,
        months=months,
        status=_parse_status(status),
        year=year,
        asset_type=asset_type,
        dividend_type=_parse_dividend_type(dividend_type),
    )


@router.get(
    "/calendario-previsao",
    response_model=ProventosCalendarForecastResponse,
    summary="Calendario de proximos proventos e previsao de renda passiva",
)
async def proventos_calendario_previsao(
    portfolio_id: int,
    months_ahead: int = Query(12, ge=3, le=24),
    asset_type: str | None = Query(None),
    db: AsyncSession = Depends(get_read_db),
    current_user: User = Depends(get_current_user),
):
    access = _access_context(portfolio_id, current_user)
    return await get_calendar_and_forecast(
        db,
        access,
        months_ahead=months_ahead,
        asset_type=asset_type,
    )
