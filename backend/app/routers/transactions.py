import asyncio
import logging
import math
from datetime import date, date as DateType
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access_context import PortfolioAccessContext, PortfolioAccessDenied
from app.core.database import AsyncSessionLocal, get_db
from app.core.deps import get_current_user
from app.models.portfolio import Portfolio
from app.models.transaction import OperationType, Transaction
from app.models.user import User
from app.repositories.portfolio_access_repository import (
    get_accessible_portfolio,
    get_accessible_transaction,
)
from app.core.asset_types import normalize_b3_equity_ticker
from app.schemas.transaction import (
    CorporateFractionSettlementOut,
    CorporateFractionSettlementUpsert,
    CorporateLifecycleEventOut,
    PagedTransactions,
    TransactionClassSummary,
    TransactionCreate,
    TransactionOut,
    TransactionUpdate,
    UpcomingCorporateEventOut,
    PortfolioCorporateRightOut,
    TransactionBulkDeleteRequest,
    TransactionBulkDeleteResponse,
)
from app.services.portfolio_asset_corporate_lifecycle_service import (
    READ_PORTFOLIO_CORPORATE_LIFECYCLE,
    load_portfolio_asset_corporate_lifecycle,
    load_portfolio_pending_corporate_fractions,
    load_upcoming_portfolio_corporate_events,
)
from app.services.portfolio_corporate_fraction_settlement_service import (
    WRITE_PORTFOLIO_CORPORATE_FRACTIONS,
    delete_portfolio_corporate_fraction_settlement,
    list_portfolio_corporate_fraction_settlements,
    reconcile_portfolio_corporate_fraction_settlements,
    upsert_portfolio_corporate_fraction_settlement,
)
from app.services.portfolio_corporate_rights_service import (
    load_portfolio_corporate_rights,
)
from app.services.crypto_transaction_eligibility_service import (
    CryptoTransactionEligibilityError,
    require_catalog_crypto_asset,
)
from app.services.portfolio_service import invalidate_portfolio_cache
from app.services.portfolio_snapshot_rebuild_queue import (
    get_coalesce_delay_seconds,
    get_portfolio_snapshot_lock,
    pop_next_snapshot_rebuild_date,
    register_snapshot_rebuild_request,
    release_snapshot_rebuild_worker,
)
from app.services.transaction_service import (
    list_portfolio_transaction_classes,
    list_transactions_paginated,
)
from app.services.transaction_write_service import (
    _current_quantity,
    TransactionWriteError,
    WRITE_PORTFOLIO_TRANSACTIONS,
    create_transaction_record,
    resolve_fixed_income_contract_for_write,
)

log = logging.getLogger(__name__)

router = APIRouter()

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _to_operation(value: str) -> OperationType:
    try:
        return OperationType(value)
    except ValueError:
        raise HTTPException(
            status_code=422,
            detail=f"operation invalida: '{value}'. Use 'buy' ou 'sell'.",
        )


async def _get_portfolio(portfolio_id: int, user: User, db: AsyncSession) -> Portfolio:
    result = await db.execute(
        select(Portfolio).where(
            Portfolio.id == portfolio_id,
            Portfolio.user_id == user.id,
        )
    )
    p = result.scalar_one_or_none()
    if not p:
        raise HTTPException(status_code=404, detail="Carteira nao encontrada.")
    return p


def _transaction_write_access(
    portfolio_id: int,
    user: User,
) -> PortfolioAccessContext:
    if portfolio_id <= 0:
        raise HTTPException(status_code=404, detail="Transacao nao encontrada.")
    return PortfolioAccessContext.for_user(
        user_id=user.id,
        portfolio_id=portfolio_id,
        permissions=frozenset({WRITE_PORTFOLIO_TRANSACTIONS}),
    )


async def _validate_crypto_transaction_asset(
    db: AsyncSession,
    ticker: str,
    asset_type: str,
) -> None:
    if asset_type != "CRIPTO":
        return

    try:
        await require_catalog_crypto_asset(db, ticker)
    except CryptoTransactionEligibilityError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


async def _calc_current_quantity(
    db: AsyncSession,
    portfolio_id: int,
    ticker: str,
    asset_type: str,
    exclude_tx_id: int | None = None,
    as_of_date: date | None = None,
) -> float:
    return await _current_quantity(
        db,
        portfolio_id,
        ticker,
        asset_type,
        as_of_date=as_of_date,
        exclude_tx_id=exclude_tx_id,
    )


async def _validate_sell(
    db: AsyncSession,
    portfolio_id: int,
    ticker: str,
    asset_type: str,
    quantity: float,
    exclude_tx_id: int | None = None,
    as_of_date: date | None = None,
) -> None:
    current_qty = await _calc_current_quantity(
        db,
        portfolio_id,
        ticker,
        asset_type,
        exclude_tx_id=exclude_tx_id,
        as_of_date=as_of_date,
    )
    if quantity > current_qty and not math.isclose(quantity, current_qty, rel_tol=1e-7, abs_tol=1e-7):
        raise HTTPException(
            status_code=400,
            detail=(
                f"Quantidade insuficiente para venda de {ticker}. "
                f"Posicao atual: {current_qty:.4f} | Tentativa: {quantity:.4f}"
            ),
        )


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get("/{portfolio_id}/transactions", response_model=PagedTransactions)
async def list_transactions(
    portfolio_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    asset_type: Optional[str] = Query(None),
    ticker: Optional[str] = Query(None),
    operation: Optional[str] = Query(None),
    date_from: Optional[DateType] = Query(None),
    date_to: Optional[DateType] = Query(None),
    sort: Optional[str] = Query("desc", pattern="^(asc|desc)$"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _get_portfolio(portfolio_id, current_user, db)

    if operation and operation.lower() not in {"buy", "sell"}:
        raise HTTPException(
            status_code=422,
            detail=f"operation invalida: '{operation}'. Use 'buy' ou 'sell'.",
        )

    return await list_transactions_paginated(
        db=db,
        portfolio_id=portfolio_id,
        page=page,
        page_size=page_size,
        asset_type=asset_type,
        ticker=ticker,
        operation=operation,
        date_from=date_from,
        date_to=date_to,
        sort=sort or "desc",
    )


@router.get(
    "/{portfolio_id}/transactions/classes",
    response_model=list[TransactionClassSummary],
)
async def list_transaction_classes(
    portfolio_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _get_portfolio(portfolio_id, current_user, db)
    return await list_portfolio_transaction_classes(db, portfolio_id)


@router.get(
    "/{portfolio_id}/corporate-events/pending-fractions",
    response_model=list[CorporateLifecycleEventOut],
)
async def list_portfolio_pending_corporate_fractions(
    portfolio_id: int,
    pending_only: bool = False,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    access = PortfolioAccessContext.for_user(
        user_id=current_user.id,
        portfolio_id=portfolio_id,
        permissions=frozenset({READ_PORTFOLIO_CORPORATE_LIFECYCLE}),
    )
    try:
        kwargs = {}
        import inspect
        sig = inspect.signature(load_portfolio_pending_corporate_fractions)
        if "pending_only" in sig.parameters:
            kwargs["pending_only"] = pending_only
        return await load_portfolio_pending_corporate_fractions(
            db,
            access=access,
            **kwargs,
        )
    except PortfolioAccessDenied as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get(
    "/{portfolio_id}/corporate-events/upcoming",
    response_model=list[UpcomingCorporateEventOut],
)
async def list_portfolio_upcoming_corporate_events(
    portfolio_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    access = PortfolioAccessContext.for_user(
        user_id=current_user.id,
        portfolio_id=portfolio_id,
        permissions=frozenset({READ_PORTFOLIO_CORPORATE_LIFECYCLE}),
    )
    try:
        return await load_upcoming_portfolio_corporate_events(
            db,
            access=access,
        )
    except PortfolioAccessDenied as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get(
    "/{portfolio_id}/corporate-events/rights",
    response_model=list[PortfolioCorporateRightOut],
)
async def list_portfolio_corporate_rights(
    portfolio_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    access = PortfolioAccessContext.for_user(
        user_id=current_user.id,
        portfolio_id=portfolio_id,
        permissions=frozenset({READ_PORTFOLIO_CORPORATE_LIFECYCLE}),
    )
    try:
        return await load_portfolio_corporate_rights(db, access=access)
    except PortfolioAccessDenied as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get(
    "/{portfolio_id}/corporate-events/fraction-settlements",
    response_model=list[CorporateFractionSettlementOut],
)
async def list_portfolio_fraction_settlements_route(
    portfolio_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    access = PortfolioAccessContext.for_user(
        user_id=current_user.id,
        portfolio_id=portfolio_id,
        permissions=frozenset({READ_PORTFOLIO_CORPORATE_LIFECYCLE}),
    )
    try:
        return await list_portfolio_corporate_fraction_settlements(
            db,
            access=access,
        )
    except PortfolioAccessDenied as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put(
    "/{portfolio_id}/corporate-events/fraction-settlements",
    response_model=CorporateFractionSettlementOut,
)
async def upsert_portfolio_fraction_settlement_route(
    portfolio_id: int,
    payload: CorporateFractionSettlementUpsert,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    access = PortfolioAccessContext.for_user(
        user_id=current_user.id,
        portfolio_id=portfolio_id,
        permissions=frozenset({WRITE_PORTFOLIO_CORPORATE_FRACTIONS}),
    )
    try:
        settlement = await upsert_portfolio_corporate_fraction_settlement(
            db,
            access=access,
            source_event_id=payload.source_event_id,
            gross_amount_brl=payload.gross_amount_brl,
            settlement_date=payload.settlement_date,
            notes=payload.notes,
        )
    except PortfolioAccessDenied as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    background_tasks.add_task(
        _run_snapshot_backfill,
        portfolio_id=portfolio_id,
        tx_date=settlement["event_date"],
    )
    background_tasks.add_task(
        invalidate_portfolio_cache,
        portfolio_id=portfolio_id,
    )
    return settlement


@router.delete(
    "/{portfolio_id}/corporate-events/fraction-settlements",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_portfolio_fraction_settlement_route(
    portfolio_id: int,
    background_tasks: BackgroundTasks,
    source_event_id: str = Query(..., min_length=1, max_length=160),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    access = PortfolioAccessContext.for_user(
        user_id=current_user.id,
        portfolio_id=portfolio_id,
        permissions=frozenset({WRITE_PORTFOLIO_CORPORATE_FRACTIONS}),
    )
    try:
        rebuild_from = await delete_portfolio_corporate_fraction_settlement(
            db,
            access=access,
            source_event_id=source_event_id,
        )
    except PortfolioAccessDenied as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    background_tasks.add_task(
        _run_snapshot_backfill,
        portfolio_id=portfolio_id,
        tx_date=rebuild_from,
    )
    background_tasks.add_task(
        invalidate_portfolio_cache,
        portfolio_id=portfolio_id,
    )


@router.get(
    "/{portfolio_id}/assets/{ticker}/corporate-events",
    response_model=list[CorporateLifecycleEventOut],
)
async def list_asset_corporate_lifecycle(
    portfolio_id: int,
    ticker: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    access = PortfolioAccessContext.for_user(
        user_id=current_user.id,
        portfolio_id=portfolio_id,
        permissions=frozenset({READ_PORTFOLIO_CORPORATE_LIFECYCLE}),
    )
    try:
        return await load_portfolio_asset_corporate_lifecycle(
            db,
            access=access,
            ticker=ticker,
        )
    except PortfolioAccessDenied as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(
    "/{portfolio_id}/transactions",
    response_model=TransactionOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_transaction(
    portfolio_id: int,
    payload: TransactionCreate,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _get_portfolio(portfolio_id, current_user, db)

    try:
        tx = await create_transaction_record(
            db,
            portfolio_id=portfolio_id,
            access=PortfolioAccessContext.for_user(
                user_id=current_user.id,
                portfolio_id=portfolio_id,
                permissions=frozenset({WRITE_PORTFOLIO_TRANSACTIONS}),
            ),
            payload=payload,
        )
    except PortfolioAccessDenied as exc:
        raise HTTPException(status_code=404, detail="Carteira nao encontrada.") from exc
    except TransactionWriteError as exc:
        detail = str(exc)
        status_code = 400 if detail.startswith("Quantidade insuficiente") else 422
        raise HTTPException(status_code=status_code, detail=detail) from exc

    reconciled_from = None
    if tx.asset_type != "RENDA_FIXA":
        _, reconciled_from = await reconcile_portfolio_corporate_fraction_settlements(
            db,
            portfolio_id=portfolio_id,
            tickers=[tx.ticker],
            commit=True,
        )
    backfill_from = min(payload.date, reconciled_from) if reconciled_from else payload.date

    # O CRUD de transacoes deve permanecer deterministico e local. Ingestao de
    # mercado (precos, logos, eventos e proventos) pertence a pipelines opt-in.
    background_tasks.add_task(
        _run_snapshot_backfill,
        portfolio_id=portfolio_id,
        tx_date=backfill_from,
    )
    background_tasks.add_task(
        invalidate_portfolio_cache,
        portfolio_id=portfolio_id,
    )

    return tx


@router.patch(
    "/{portfolio_id}/transactions/{transaction_id}",
    response_model=TransactionOut,
)
async def update_transaction(
    portfolio_id: int,
    transaction_id: int,
    payload: TransactionUpdate,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    access = _transaction_write_access(portfolio_id, current_user)
    try:
        tx = await get_accessible_transaction(
            db,
            access,
            transaction_id=transaction_id,
            required_permission=WRITE_PORTFOLIO_TRANSACTIONS,
        )
    except PortfolioAccessDenied as exc:
        raise HTTPException(status_code=404, detail="Transacao nao encontrada.") from exc

    old_ticker = tx.ticker
    old_asset_type = tx.asset_type
    ticker = payload.ticker.strip().upper() if payload.ticker is not None else tx.ticker
    asset_type = payload.asset_type if payload.asset_type is not None else tx.asset_type
    if asset_type in {"ACAO", "FII", "ETF_NACIONAL", "BDR", "ETF", "AÇÃO"}:
        ticker = normalize_b3_equity_ticker(ticker, asset_type)
    operation = (
        _to_operation(payload.operation)
        if payload.operation is not None
        else tx.operation
    )
    quantity = payload.quantity if payload.quantity is not None else tx.quantity
    price = payload.price if payload.price is not None else tx.price
    fees = payload.fees if payload.fees is not None else tx.fees
    tx_date = payload.date if payload.date is not None else tx.date
    currency = payload.currency if payload.currency is not None else tx.currency
    notes = payload.notes if "notes" in payload.model_fields_set else tx.notes
    fixed_income_contract_id = (
        payload.fixed_income_contract_id
        if "fixed_income_contract_id" in payload.model_fields_set
        else tx.fixed_income_contract_id
    )
    contract_payload = (
        payload.fixed_income_contract
        if "fixed_income_contract" in payload.model_fields_set
        else None
    )
    if (
        "fixed_income_contract_id" in payload.model_fields_set
        and fixed_income_contract_id is not None
        and contract_payload is not None
    ):
        raise HTTPException(
            status_code=422,
            detail="Informe um contrato existente ou novos metadados, nao ambos",
        )

    if asset_type != "RENDA_FIXA":
        if (
            "fixed_income_contract_id" in payload.model_fields_set
            and fixed_income_contract_id is not None
        ) or contract_payload is not None:
            raise HTTPException(
                status_code=422,
                detail="Contrato de Renda Fixa so pode ser associado a transacao RENDA_FIXA",
            )
        fixed_income_contract_id = None
    elif contract_payload is not None:
        fixed_income_contract_id = None

    await _validate_crypto_transaction_asset(db, ticker, asset_type)

    if operation == OperationType.sell:
        await _validate_sell(
            db,
            portfolio_id,
            ticker,
            asset_type,
            quantity,
            exclude_tx_id=transaction_id,
            as_of_date=tx_date,
        )

    if asset_type == "RENDA_FIXA" and (
        contract_payload is not None or fixed_income_contract_id is not None
    ):
        try:
            fixed_income_contract_id = await resolve_fixed_income_contract_for_write(
                db,
                portfolio_id=portfolio_id,
                asset_type=asset_type,
                contract_id=fixed_income_contract_id,
                contract_payload=contract_payload,
            )
        except TransactionWriteError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    invalidate_from = min(tx.date, tx_date)

    from app.services.transaction_write_service import _resolve_tx_fx_and_price_brl

    explicit_fx = (
        payload.fx_rate
        if payload.fx_rate is not None
        else (
            float(tx.fx_rate)
            if (
                tx.fx_rate is not None
                and float(tx.fx_rate) > 0
                and tx.date == tx_date
                and (tx.currency or "BRL").upper() == currency.upper()
                and tx.asset_type == asset_type
            )
            else None
        )
    )
    resolved_fx, resolved_price_brl = await _resolve_tx_fx_and_price_brl(
        db,
        asset_type=asset_type,
        currency=currency,
        tx_date=tx_date,
        price=float(price),
        explicit_fx_rate=explicit_fx,
    )

    tx.ticker = ticker
    tx.asset_type = asset_type
    tx.operation = operation
    tx.quantity = quantity
    tx.price = price
    tx.fx_rate = resolved_fx
    tx.price_brl = resolved_price_brl
    tx.fees = fees
    tx.date = tx_date
    tx.currency = currency
    tx.notes = notes
    tx.fixed_income_contract_id = fixed_income_contract_id

    if old_ticker != ticker and normalize_b3_equity_ticker(old_ticker, tx.asset_type) == ticker:
        await db.execute(
            update(Transaction)
            .where(
                Transaction.portfolio_id == portfolio_id,
                Transaction.ticker == old_ticker,
                Transaction.asset_type == tx.asset_type,
            )
            .values(ticker=ticker)
        )

    await db.commit()
    await db.refresh(tx)
    reconciled_from = None
    if asset_type != "RENDA_FIXA" or old_asset_type != "RENDA_FIXA":
        _, reconciled_from = await reconcile_portfolio_corporate_fraction_settlements(
            db,
            portfolio_id=portfolio_id,
            tickers=[old_ticker, ticker],
            commit=True,
        )
    backfill_from = min(invalidate_from, reconciled_from) if reconciled_from else invalidate_from

    background_tasks.add_task(
        _run_snapshot_backfill,
        portfolio_id=portfolio_id,
        tx_date=backfill_from,
    )
    background_tasks.add_task(
        invalidate_portfolio_cache,
        portfolio_id=portfolio_id,
    )

    return tx


@router.delete(
    "/{portfolio_id}/transactions/{transaction_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_transaction(
    portfolio_id: int,
    transaction_id: int,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    access = _transaction_write_access(portfolio_id, current_user)
    try:
        tx = await get_accessible_transaction(
            db,
            access,
            transaction_id=transaction_id,
            required_permission=WRITE_PORTFOLIO_TRANSACTIONS,
        )
    except PortfolioAccessDenied as exc:
        raise HTTPException(status_code=404, detail="Transacao nao encontrada.") from exc

    tx_date = tx.date
    tx_ticker = tx.ticker
    tx_asset_type = tx.asset_type

    await db.delete(tx)
    await db.commit()
    reconciled_from = None
    if tx_asset_type != "RENDA_FIXA":
        _, reconciled_from = await reconcile_portfolio_corporate_fraction_settlements(
            db,
            portfolio_id=portfolio_id,
            tickers=[tx_ticker],
            commit=True,
        )
    backfill_from = min(tx_date, reconciled_from) if reconciled_from else tx_date

    background_tasks.add_task(
        _run_snapshot_backfill,
        portfolio_id=portfolio_id,
        tx_date=backfill_from,
    )
    background_tasks.add_task(
        invalidate_portfolio_cache,
        portfolio_id=portfolio_id,
    )


@router.post(
    "/{portfolio_id}/transactions/bulk-delete",
    response_model=TransactionBulkDeleteResponse,
)
async def bulk_delete_transactions(
    portfolio_id: int,
    payload: TransactionBulkDeleteRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    access = _transaction_write_access(portfolio_id, current_user)
    try:
        await get_accessible_portfolio(
            db,
            access,
            required_permission=WRITE_PORTFOLIO_TRANSACTIONS,
        )
    except PortfolioAccessDenied as exc:
        raise HTTPException(status_code=404, detail="Carteira nao encontrada.") from exc

    has_ids = bool(payload.transaction_ids)
    has_filters = any(
        val is not None and (not isinstance(val, str) or bool(val.strip()))
        for val in (
            payload.asset_type,
            payload.ticker,
            payload.operation,
            payload.date_from,
            payload.date_to,
        )
    )
    if not has_ids and not has_filters:
        raise HTTPException(
            status_code=422,
            detail="Informe transaction_ids ou ao menos um filtro para exclusao em lote.",
        )

    stmt = select(Transaction.id, Transaction.date, Transaction.ticker).where(Transaction.portfolio_id == portfolio_id)
    if payload.transaction_ids:
        stmt = stmt.where(Transaction.id.in_(payload.transaction_ids))
    if payload.asset_type:
        stmt = stmt.where(Transaction.asset_type == payload.asset_type.strip().upper())
    if payload.ticker and payload.ticker.strip():
        t = payload.ticker.strip().upper()
        base_t = normalize_b3_equity_ticker(t)
        if base_t != t:
            stmt = stmt.where(Transaction.ticker.in_([t, base_t]))
        else:
            stmt = stmt.where(Transaction.ticker == t)
    if payload.operation:
        stmt = stmt.where(Transaction.operation == _to_operation(payload.operation))
    if payload.date_from:
        stmt = stmt.where(Transaction.date >= payload.date_from)
    if payload.date_to:
        stmt = stmt.where(Transaction.date <= payload.date_to)

    rows = (await db.execute(stmt)).all()
    if not rows:
        return TransactionBulkDeleteResponse(deleted_count=0, earliest_date=None)

    tx_ids = [row[0] for row in rows]
    earliest_date = min(row[1] for row in rows)
    affected_tickers = {row[2] for row in rows if len(row) > 2 and row[2]}

    await db.execute(
        delete(Transaction).where(
            Transaction.portfolio_id == portfolio_id,
            Transaction.id.in_(tx_ids),
        )
    )
    await db.commit()
    reconciled_from = None
    if payload.asset_type != "RENDA_FIXA" and affected_tickers:
        _, reconciled_from = await reconcile_portfolio_corporate_fraction_settlements(
            db,
            portfolio_id=portfolio_id,
            tickers=affected_tickers,
            commit=True,
        )
    backfill_from = min(earliest_date, reconciled_from) if reconciled_from else earliest_date

    background_tasks.add_task(
        _run_snapshot_backfill,
        portfolio_id=portfolio_id,
        tx_date=backfill_from,
    )
    background_tasks.add_task(
        invalidate_portfolio_cache,
        portfolio_id=portfolio_id,
    )

    return TransactionBulkDeleteResponse(
        deleted_count=len(tx_ids),
        earliest_date=earliest_date,
    )


# ---------------------------------------------------------------------------
# Background tasks locais
# ---------------------------------------------------------------------------


async def _run_snapshot_backfill(portfolio_id: int, tx_date: DateType) -> None:
    if not register_snapshot_rebuild_request(portfolio_id, tx_date):
        log.info(
            "[snapshot_backfill] portfolio=%s coalescido com worker ativo (tx_date=%s)",
            portfolio_id,
            tx_date,
        )
        return

    try:
        lock = get_portfolio_snapshot_lock(portfolio_id)
        async with lock:
            delay = get_coalesce_delay_seconds()
            if delay > 0:
                await asyncio.sleep(delay)

            from app.services.portfolio_class_snapshot_service import (
                rebuild_class_snapshots,
            )
            from app.services.portfolio_snapshot_canonical_twr_service import (
                backfill_canonical_snapshots_with_returns,
            )
            from app.services.portfolio_snapshot_service import invalidate_snapshots_from
            from app.services.rentabilidade_cache_service import invalidate_rentabilidade_cache

            while (next_date := pop_next_snapshot_rebuild_date(portfolio_id)) is not None:
                try:
                    async with AsyncSessionLocal() as db:
                        _, reconciled_from = await reconcile_portfolio_corporate_fraction_settlements(
                            db,
                            portfolio_id=portfolio_id,
                            commit=True,
                        )
                        if reconciled_from and reconciled_from < next_date:
                            next_date = reconciled_from
                        deleted = await invalidate_snapshots_from(db, portfolio_id, next_date, commit=True)
                        log.info(
                            (
                                "[snapshot_backfill] portfolio=%s invalida a partir de %s "
                                "(%s removidos)"
                            ),
                            portfolio_id,
                            next_date,
                            deleted,
                        )
                        count = await backfill_canonical_snapshots_with_returns(
                            db=db,
                            portfolio_id=portfolio_id,
                        )
                        class_count = await rebuild_class_snapshots(
                            db=db,
                            portfolio_id=portfolio_id,
                        )
                        remaining_tx_res = await db.execute(
                            select(Transaction.id).where(Transaction.portfolio_id == portfolio_id).limit(1)
                        )
                        if remaining_tx_res.scalar_one_or_none() is None:
                            from app.models.portfolio_snapshot import PortfolioSnapshot
                            from app.models.portfolio_class_snapshot import PortfolioClassSnapshot
                            await db.execute(delete(PortfolioSnapshot).where(PortfolioSnapshot.portfolio_id == portfolio_id))
                            await db.execute(delete(PortfolioClassSnapshot).where(PortfolioClassSnapshot.portfolio_id == portfolio_id))
                        await db.commit()
                        await invalidate_rentabilidade_cache(portfolio_id)
                        log.info(
                            "[snapshot_backfill] portfolio=%s — %s snapshots e %s snapshots de classe recalculados",
                            portfolio_id,
                            count,
                            class_count,
                        )
                except Exception as exc:
                    log.error("[snapshot_backfill] erro para portfolio %s (from=%s): %s", portfolio_id, next_date, exc)
    except Exception as exc:
        log.error("[snapshot_backfill] erro inesperado no coordenador para portfolio %s: %s", portfolio_id, exc)
    finally:
        release_snapshot_rebuild_worker(portfolio_id)
