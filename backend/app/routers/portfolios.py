import re
import logging

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db, get_read_db
from app.core.access_context import PortfolioAccessContext
from app.core.deps import get_current_user
from app.core.limiter import limiter
from app.models.user import User
from app.services.monthly_report_pdf_service import (
    READ_PORTFOLIO_MONTHLY_REPORT,
    build_monthly_report_data,
    render_monthly_report_pdf,
)
from app.schemas.rebalance import TaxRebalanceRequest, TaxRebalanceResponse
from app.services.tax_rebalance_service import (
    READ_PORTFOLIO_REBALANCE,
    simulate_tax_aware_rebalance,
)
from app.schemas.asset_portfolio_insight import AssetPortfolioInsightResponse
from app.schemas.portfolio import (
    ClassTargetWithCurrent,
    CSVImportResponse,
    PortfolioCreate,
    PortfolioResponse,
    PortfolioUpdate,
)
from app.schemas.portfolio_ai_analysis import (
    AiQuestionRequest,
    AiQuestionResponse,
    ContributionSimulationRequest,
    ContributionSimulationResponse,
    PortfolioAiAnalysisResponse,
    PortfolioAssetAiAnalysisResponse,
    PortfolioClassAiAnalysisResponse,
    PortfolioIrpfAiBriefResponse,
)
from app.schemas.portfolio_analysis import PortfolioConsolidatedAnalysisResponse
from app.schemas.portfolio_intraday_reconciliation import IntradayReconciliationResponse
from app.schemas.portfolio_positions import PositionGroupResponse
from app.schemas.portfolio_summary import PortfolioSummaryResponse
from app.services import csv_import_service
from app.services.canonical_positions_service import export_canonical_positions_csv
from app.services.portfolio_access_service import (
    DELETE_PORTFOLIO,
    EXPORT_PORTFOLIO_CSV,
    IMPORT_PORTFOLIO_CSV,
    READ_PORTFOLIO,
    READ_PORTFOLIO_ANALYSIS,
    WRITE_PORTFOLIO,
    authorize_portfolio_access,
    build_user_portfolio_access,
)
from app.services.portfolio_positions_access_service import (
    READ_PORTFOLIO_POSITIONS,
    get_authorized_canonical_positions,
    get_authorized_canonical_summary,
)
from app.services.portfolio_objectives_access_service import (
    READ_PORTFOLIO_CLASS_TARGETS,
    get_authorized_class_targets_with_current,
)
from app.services.csv_snapshot_rebuild_service import rebuild_snapshots_after_csv_import
from app.services.csv_ticker_resolution import enrich_csv_dry_run_with_ticker_resolution
from app.services.portfolio_delete_service import delete_portfolio_safely
from app.services.portfolio_intraday_reconciliation_service import (
    get_intraday_reconciliation,
)
from app.services.portfolio_service import (
    create_portfolio,
    get_asset_distribution,
    invalidate_portfolio_cache,
    list_portfolios,
    update_portfolio,
)
from app.services.rentabilidade_cache_service import invalidate_rentabilidade_cache

logger = logging.getLogger(__name__)
_SAFE_TICKER_RE = re.compile(r"^[A-Za-z0-9^.-]{1,32}\Z")

router = APIRouter(tags=["portfolios"])


def _positions_access_context(portfolio_id: int, user: User) -> PortfolioAccessContext:
    return build_user_portfolio_access(
        portfolio_id=portfolio_id,
        user_id=user.id,
        permission=READ_PORTFOLIO_POSITIONS,
    )


async def _authorize_portfolio(
    db: AsyncSession,
    portfolio_id: int,
    user: User,
    permission: str,
):
    access = build_user_portfolio_access(
        portfolio_id=portfolio_id,
        user_id=user.id,
        permission=permission,
    )
    return await authorize_portfolio_access(db, access, required_permission=permission)


_CSV_MESSAGE_EXACT = {
    "CSV file is empty or invalid": "O arquivo CSV está vazio ou inválido",
    "Empty row, skipping": "Linha vazia; o lançamento foi ignorado",
    "ticker is required": "O campo ticker é obrigatório",
    "asset_type is required": "O campo asset_type é obrigatório",
    "operation is required": "O campo operation é obrigatório",
    "quantity is required": "O campo quantity é obrigatório",
    "price is required": "O campo price é obrigatório",
    "quantity must be positive": "A quantidade deve ser maior que zero",
    "price must be positive": "O preço deve ser maior que zero",
    "fees cannot be negative": "As taxas não podem ser negativas",
    "Unauthorized: Portfolio belongs to different user": "A carteira pertence a outro usuário",
}


def _localize_csv_message(message: str) -> str:
    if message in _CSV_MESSAGE_EXACT:
        return _CSV_MESSAGE_EXACT[message]

    replacements = (
        ("Missing required headers:", "Colunas obrigatórias ausentes:"),
        ("asset_type '", "Tipo de ativo '"),
        ("' not supported. Valid:", "' não suportado. Valores aceitos:"),
        ("operation '", "Operação '"),
        ("' not valid. Valid:", "' inválida. Valores aceitos:"),
        ("quantity '", "Quantidade '"),
        ("' is not a valid number", "' não é um número válido"),
        ("price '", "Preço '"),
        ("date '", "Data '"),
        ("' format not recognized (use YYYY-MM-DD)", "' em formato inválido; use AAAA-MM-DD"),
        ("' is in the future", "' está no futuro"),
        ("fees '", "Taxas '"),
        ("currency '", "Moeda '"),
        ("' may not be valid, defaulting to BRL", "' pode ser inválida; será usado BRL"),
        ("Portfolio ", "Carteira "),
        (" not found", " não encontrada"),
        ("Database error:", "Erro ao gravar no banco de dados:"),
        ("Error parsing CSV:", "Erro ao interpretar o CSV:"),
    )
    localized = message
    for source, target in replacements:
        localized = localized.replace(source, target)
    return localized


def _localize_csv_result(result: dict) -> dict:
    result["global_errors"] = [
        _localize_csv_message(str(message))
        for message in result.get("global_errors", [])
    ]
    for row in result.get("rows", []):
        row["errors"] = [
            _localize_csv_message(str(message))
            for message in row.get("errors", [])
        ]
        row["warnings"] = [
            _localize_csv_message(str(message))
            for message in row.get("warnings", [])
        ]
    return result


async def _refresh_after_csv_import(portfolio_id: int) -> None:
    await invalidate_portfolio_cache(portfolio_id)
    await invalidate_rentabilidade_cache(portfolio_id)


@router.get("/", response_model=list[PortfolioResponse])
async def list_user_portfolios(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await list_portfolios(db, current_user.id)


@router.post("/", response_model=PortfolioResponse, status_code=status.HTTP_201_CREATED)
async def create_user_portfolio(
    data: PortfolioCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await create_portfolio(db, current_user.id, data)


@router.get("/{portfolio_id}", response_model=PortfolioResponse)
async def get_user_portfolio(
    portfolio_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await _authorize_portfolio(db, portfolio_id, current_user, READ_PORTFOLIO)


@router.patch("/{portfolio_id}", response_model=PortfolioResponse)
async def update_user_portfolio(
    portfolio_id: int,
    data: PortfolioUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _authorize_portfolio(db, portfolio_id, current_user, WRITE_PORTFOLIO)
    return await update_portfolio(db, portfolio_id, current_user.id, data)


@router.delete("/{portfolio_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user_portfolio(
    portfolio_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _authorize_portfolio(db, portfolio_id, current_user, DELETE_PORTFOLIO)
    await delete_portfolio_safely(db, portfolio_id, current_user.id)


@router.get("/{portfolio_id}/summary", response_model=PortfolioSummaryResponse)
async def portfolio_summary(
    portfolio_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await get_authorized_canonical_summary(
        db, _positions_access_context(portfolio_id, current_user)
    )


@router.get(
    "/{portfolio_id}/positions",
    response_model=list[PositionGroupResponse],
    response_model_exclude_unset=True,
)
async def portfolio_positions(
    portfolio_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await get_authorized_canonical_positions(
        db, _positions_access_context(portfolio_id, current_user)
    )


@router.get(
    "/{portfolio_id}/assets/{ticker}/insights",
    response_model=AssetPortfolioInsightResponse,
)
async def get_asset_portfolio_insights(
    portfolio_id: int,
    ticker: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Retorna correlacao da posicao com a carteira e insights de IA (Issue #58)."""
    clean_ticker = ticker.strip().upper()
    if not _SAFE_TICKER_RE.fullmatch(clean_ticker):
        raise HTTPException(status_code=400, detail="Ticker invalido")
    await _authorize_portfolio(db, portfolio_id, current_user, READ_PORTFOLIO_ANALYSIS)
    from app.services.asset_portfolio_insight_service import (
        asset_portfolio_insight_service,
    )
    return await asset_portfolio_insight_service.get_insight(
        db, portfolio_id, current_user.id, clean_ticker
    )


@router.get(
    "/{portfolio_id}/analysis",
    response_model=PortfolioConsolidatedAnalysisResponse,
    summary="Análise determinística e diagnósticos de alocação por classe (Issue #360)",
)
async def get_portfolio_analysis(
    portfolio_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Retorna análise determinística por classe de ativos e diagnósticos de rebalanceamento."""
    await _authorize_portfolio(db, portfolio_id, current_user, READ_PORTFOLIO_ANALYSIS)
    from app.services.portfolio_analysis_service import PortfolioAnalysisService

    service = PortfolioAnalysisService(db)
    try:
        return await service.get_portfolio_analysis(portfolio_id, current_user.id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get(
    "/{portfolio_id}/ai-analysis",
    response_model=PortfolioAiAnalysisResponse,
    summary="Camada de IA para análise explicável de carteiras e ativos (Issue #361)",
)
@limiter.limit("20/minute")
async def get_portfolio_ai_analysis(
    request: Request,
    portfolio_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Retorna síntese explicativa em linguagem natural gerada por IA com base nas métricas determinísticas."""
    await _authorize_portfolio(db, portfolio_id, current_user, READ_PORTFOLIO_ANALYSIS)
    from app.services.portfolio_ai_analysis_service import PortfolioAiAnalysisService

    service = PortfolioAiAnalysisService(db)
    try:
        return await service.get_ai_analysis(portfolio_id, current_user.id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post(
    "/{portfolio_id}/ai-analysis/simulate-contribution",
    response_model=ContributionSimulationResponse,
    summary="Simulação inteligente de aporte e impacto no rebalanceamento (Issue #361)",
)
@limiter.limit("20/minute")
async def simulate_portfolio_contribution(
    request: Request,
    portfolio_id: int,
    payload: ContributionSimulationRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Simula a distribuição ótima de um novo aporte para acelerar o rebalanceamento da carteira."""
    await _authorize_portfolio(db, portfolio_id, current_user, READ_PORTFOLIO_ANALYSIS)
    from app.services.portfolio_ai_analysis_service import PortfolioAiAnalysisService

    service = PortfolioAiAnalysisService(db)
    try:
        return await service.simulate_contribution(portfolio_id, current_user.id, payload.contribution_amount, strategy=payload.strategy)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post(
    "/{portfolio_id}/ai-analysis/ask",
    response_model=AiQuestionResponse,
    summary="Q&A explicável ancorado estritamente nas métricas determinísticas (Issue #361)",
)
@limiter.limit("20/minute")
async def ask_portfolio_ai(
    request: Request,
    portfolio_id: int,
    payload: AiQuestionRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Responde perguntas sobre diversificação, riscos e rebalanceamento ancoradas nos dados consolidados."""
    await _authorize_portfolio(db, portfolio_id, current_user, READ_PORTFOLIO_ANALYSIS)
    from app.services.portfolio_ai_analysis_service import PortfolioAiAnalysisService

    service = PortfolioAiAnalysisService(db)
    try:
        return await service.answer_ai_question(
            portfolio_id,
            current_user.id,
            payload.question,
            history=payload.history,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get(
    "/{portfolio_id}/ai-analysis/irpf-brief",
    response_model=PortfolioIrpfAiBriefResponse,
    summary="Resumo explicativo de IA ancorado no relatório IRPF calculado",
)
@limiter.limit("20/minute")
async def get_portfolio_irpf_ai_brief(
    request: Request,
    portfolio_id: int,
    ano: int = Query(..., ge=2015, le=2100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Traduz o relatório IRPF já calculado em orientações claras de preenchimento e DARF."""
    await _authorize_portfolio(db, portfolio_id, current_user, READ_PORTFOLIO_ANALYSIS)
    from app.services.portfolio_ai_analysis_service import PortfolioAiAnalysisService

    service = PortfolioAiAnalysisService(db)
    try:
        return await service.generate_irpf_ai_brief(portfolio_id, current_user.id, ano)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get(
    "/{portfolio_id}/ai-analysis/class/{asset_type}",
    response_model=PortfolioClassAiAnalysisResponse,
    summary="Análise de IA detalhada por classe de ativos da carteira ativa",
)
@limiter.limit("20/minute")
async def get_portfolio_class_ai_analysis(
    request: Request,
    portfolio_id: int,
    asset_type: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Analisa uma classe específica da carteira ativa com cotações reais, fundamentos e cobertura de relatórios."""
    await _authorize_portfolio(db, portfolio_id, current_user, READ_PORTFOLIO_ANALYSIS)
    from app.services.portfolio_ai_analysis_service import PortfolioAiAnalysisService

    service = PortfolioAiAnalysisService(db)
    try:
        return await service.get_class_ai_analysis(portfolio_id, current_user.id, asset_type)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get(
    "/{portfolio_id}/ai-analysis/asset/{ticker}",
    response_model=PortfolioAssetAiAnalysisResponse,
    summary="Análise de IA profunda por ativo da carteira ativa (posição + banco + relatórios gerenciais)",
)
@limiter.limit("20/minute")
async def get_portfolio_asset_ai_analysis(
    request: Request,
    portfolio_id: int,
    ticker: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Analisa um ativo em custódia confrontando posição, histórico, fundamentos e relatórios gerenciais."""
    await _authorize_portfolio(db, portfolio_id, current_user, READ_PORTFOLIO_ANALYSIS)
    from app.services.portfolio_ai_analysis_service import PortfolioAiAnalysisService

    service = PortfolioAiAnalysisService(db)
    try:
        return await service.get_asset_ai_analysis(portfolio_id, current_user.id, ticker)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/{portfolio_id}/asset-distribution")
async def asset_distribution(
    portfolio_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _authorize_portfolio(db, portfolio_id, current_user, READ_PORTFOLIO_POSITIONS)
    return await get_asset_distribution(db, portfolio_id, current_user.id)


@router.get(
    "/{portfolio_id}/reconciliation/intraday",
    response_model=IntradayReconciliationResponse,
)
async def intraday_reconciliation(
    portfolio_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _authorize_portfolio(db, portfolio_id, current_user, READ_PORTFOLIO_POSITIONS)
    return await get_intraday_reconciliation(db, portfolio_id, current_user.id)


@router.get(
    "/{portfolio_id}/targets-with-current",
    response_model=list[ClassTargetWithCurrent],
)
async def get_portfolio_targets_with_current(
    portfolio_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    access = build_user_portfolio_access(
        portfolio_id=portfolio_id,
        user_id=current_user.id,
        permission=READ_PORTFOLIO_CLASS_TARGETS,
    )
    return await get_authorized_class_targets_with_current(db, access)


@router.post("/{portfolio_id}/import-transactions", response_model=CSVImportResponse)
@router.post("/{portfolio_id}/import-csv", response_model=CSVImportResponse)
async def import_portfolio_csv(
    portfolio_id: int,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    dry_run: bool = True,
    source: str = Query("auto", description="Origem do arquivo CSV: auto, canonical ou b3"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _authorize_portfolio(db, portfolio_id, current_user, IMPORT_PORTFOLIO_CSV)
    result = await csv_import_service.import_transactions_csv(
        db=db,
        portfolio_id=portfolio_id,
        user_id=current_user.id,
        file=file,
        dry_run=dry_run,
        source=source,
    )
    if dry_run:
        result = await enrich_csv_dry_run_with_ticker_resolution(result)
    result = _localize_csv_result(result)
    if (
        not dry_run
        and result.get("success") is True
        and result.get("imported_count", 0) > 0
    ):
        await _refresh_after_csv_import(portfolio_id)
        background_tasks.add_task(rebuild_snapshots_after_csv_import, portfolio_id)
    return result


@router.get("/{portfolio_id}/export-csv", tags=["csv-import"])
async def export_portfolio_csv(
    portfolio_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _authorize_portfolio(db, portfolio_id, current_user, EXPORT_PORTFOLIO_CSV)
    csv_content = await csv_import_service.export_transactions_csv(db, portfolio_id)
    return Response(
        content=csv_content,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": (
                f'attachment; filename="portfolio_{portfolio_id}_transactions.csv"'
            )
        },
    )


@router.get("/{portfolio_id}/positions/export-csv", tags=["positions", "export"])
@router.get("/{portfolio_id}/export-positions-csv", tags=["positions", "export"])
async def export_portfolio_positions_csv(
    portfolio_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    groups = await get_authorized_canonical_positions(
        db, _positions_access_context(portfolio_id, current_user)
    )
    csv_content = export_canonical_positions_csv(groups)
    return Response(
        content=csv_content,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": (
                f'attachment; filename="portfolio_{portfolio_id}_positions.csv"'
            )
        },
    )


@router.get("/{portfolio_id}/monthly-report/pdf", tags=["reports", "export"])
@limiter.limit("15/minute")
async def download_monthly_report_pdf(
    request: Request,
    portfolio_id: int,
    year: int = Query(..., ge=2000, le=2100),
    month: int = Query(..., ge=1, le=12),
    db: AsyncSession = Depends(get_read_db),
    current_user: User = Depends(get_current_user),
):
    """Gera e retorna o Extrato Executivo Mensal Consolidado da carteira em PDF."""
    access = PortfolioAccessContext.for_user(
        user_id=current_user.id,
        portfolio_id=portfolio_id,
        permissions=frozenset({READ_PORTFOLIO_MONTHLY_REPORT}),
    )
    report_data = await build_monthly_report_data(
        db,
        access,
        year=year,
        month=month,
    )
    pdf_bytes = render_monthly_report_pdf(report_data)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": (
                f'attachment; filename="extrato_mensal_{year}_{month:02d}_{portfolio_id}.pdf"'
            )
        },
    )


@router.post(
    "/{portfolio_id}/rebalance/simulate",
    response_model=TaxRebalanceResponse,
    tags=["rebalance", "metas"],
)
@limiter.limit("30/minute")
async def simulate_portfolio_tax_rebalance(
    request: Request,
    portfolio_id: int,
    payload: TaxRebalanceRequest,
    db: AsyncSession = Depends(get_read_db),
    current_user: User = Depends(get_current_user),
):
    """Simula plano de rebalanceamento tributariamente inteligente em memoria."""
    access = PortfolioAccessContext.for_user(
        user_id=current_user.id,
        portfolio_id=portfolio_id,
        permissions=frozenset({READ_PORTFOLIO_REBALANCE}),
    )
    return await simulate_tax_aware_rebalance(
        db,
        access,
        contribution_amount=payload.contribution_amount,
        allow_sales=payload.allow_sales,
        respect_tax_exemptions=payload.respect_tax_exemptions,
        target_overrides=payload.target_overrides,
    )
