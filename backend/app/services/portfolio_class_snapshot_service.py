"""Reconstrução DB-first de patrimônio e TWR diário por classe.

Somente classes cuja precificação histórica é integralmente sustentada por
``asset_prices`` entram no cálculo nesta primeira versão. Classes com motores
dedicados (Tesouro e Renda Fixa) são declaradas indisponíveis, em vez de receber
uma fórmula aproximada ou retorno simples.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.asset_types import normalize_b3_equity_ticker
from app.models.asset import Asset, AssetType
from app.models.asset_price import AssetPrice
from app.models.market_calendar_day import MarketCalendarDay
from app.models.portfolio_class_snapshot import PortfolioClassSnapshot
from app.models.transaction import OperationType, Transaction
from app.services.benchmark_rate_service import BenchmarkCoverageStatus
from app.services.canonical_dividend_aggregation_service import (
    group_received_entitlements_by_day,
)
from app.services.canonical_dividend_entitlement_reader import (
    PortfolioDividendEntitlement,
    load_portfolio_dividend_entitlements,
)
from app.services.class_snapshot_position_projection import (
    aggregate_class_positions,
    project_class_positions_at,
)
from app.services.corporate_action_position_reader import (
    load_global_corporate_actions_by_ticker,
)
from app.services.portfolio_corporate_fraction_settlement_service import (
    apply_portfolio_corporate_fraction_settlements,
)
from app.services.fixed_income_valuation_service import (
    fixed_income_coverage_from_transactions,
    get_fixed_income_totals_from_transactions,
)
from app.services.fx_rate_reader import (
    is_usd_transaction,
    load_transaction_usd_fx_rates,
    load_usd_brl_rate_at_or_before,
    load_usd_brl_rates_for_dates,
)
from app.services.lifecycle_aware_price_service import (
    get_prices_at_date_with_lifecycle,
)
from app.services.treasury_catalog_service import resolve_treasury_symbol
from app.services.twr_service import (
    DailyTwrInput,
    append_compounded_return_pct,
    build_daily_twr_chain,
    calculate_daily_twr_pct,
)

logger = logging.getLogger(__name__)
_ZERO = Decimal(0)
_MONEY = Decimal("0.01")

SUPPORTED_CLASS_TWR_TYPES = {
    AssetType.ACAO,
    AssetType.FII,
    AssetType.ETF_NACIONAL,
    AssetType.ETF_INTERNACIONAL,
    AssetType.STOCK,
    AssetType.BDR,
    AssetType.CRIPTO,
    AssetType.TESOURO_DIRETO,
    AssetType.RENDA_FIXA,
}
UNSUPPORTED_CLASS_TWR_TYPES: set[AssetType] = set()
MARKET_PRICE_CLASS_TWR_TYPES = SUPPORTED_CLASS_TWR_TYPES - {
    AssetType.TESOURO_DIRETO,
    AssetType.RENDA_FIXA,
}
_USD_TYPES = {AssetType.STOCK, AssetType.ETF_INTERNACIONAL}


def _decimal(value: object) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value or 0))


def _asset_type(value: object) -> AssetType | None:
    raw = getattr(value, "value", value)
    try:
        return AssetType(str(raw).upper())
    except (TypeError, ValueError):
        return None


def _next_business_date(value: date) -> date:
    result = value
    while result.weekday() >= 5:
        result += timedelta(days=1)
    return result


def _business_dates(start: date, end: date) -> list[date]:
    dates: list[date] = []
    cursor = start
    while cursor <= end:
        if cursor.weekday() < 5:
            dates.append(cursor)
        cursor += timedelta(days=1)
    return dates


async def _load_required_usd_brl_rates(
    db: AsyncSession,
    start: date,
    end: date,
) -> dict[date, Decimal]:
    """Pré-carrega FX persistido e falha antes de qualquer rebuild parcial."""

    required_dates = _business_dates(start, end)
    if not required_dates:
        return {}

    persisted = await load_usd_brl_rates_for_dates(db, required_dates)
    missing = [target_date for target_date in required_dates if target_date not in persisted]
    if missing:
        raise RuntimeError(
            "cobertura USD-BRL persistida indisponível para snapshots de classe: "
            f"first_missing={missing[0].isoformat()} missing_dates={len(missing)}"
        )

    return {target_date: persisted[target_date].rate for target_date in required_dates}


@dataclass
class ClassReturnState:
    previous_value: Decimal = _ZERO
    accumulated_return_pct: Decimal = _ZERO
    dividends_accumulated: Decimal = _ZERO
    has_incomplete_history: bool = False


def _fixed_income_snapshot_quality(
    coverage: BenchmarkCoverageStatus,
    state: ClassReturnState,
) -> tuple[bool, bool, str]:
    """Return coverage, estimate and status without relabelling a broken chain."""
    coverage_complete = coverage is BenchmarkCoverageStatus.COMPLETE
    if not coverage_complete:
        state.has_incomplete_history = True
        return False, True, f"{coverage.value}_benchmark"
    if state.has_incomplete_history:
        return True, True, "incomplete_history"
    return True, False, "complete"


def class_twr_availability(asset_types: Iterable[AssetType]) -> list[dict]:
    rows = []
    for asset_type in sorted(set(asset_types), key=lambda item: item.value):
        supported = asset_type in SUPPORTED_CLASS_TWR_TYPES
        rows.append(
            {
                "asset_type": asset_type.value,
                "available": supported,
                "status": "available" if supported else "dedicated_history_not_available",
                "reason": None if supported else (
                    "A classe exige valuation histórico dedicado; nenhuma estimativa é exibida."
                ),
            }
        )
    return rows


def _group_received_dividends(
    entitlements: Iterable[PortfolioDividendEntitlement],
) -> dict[tuple[AssetType, date], Decimal]:
    totals: dict[tuple[AssetType, date], Decimal] = {}
    items = list(entitlements)
    for asset_type in SUPPORTED_CLASS_TWR_TYPES:
        by_day, _ = group_received_entitlements_by_day(
            items,
            asset_types=(asset_type.value,),
        )
        totals.update(
            ((asset_type, payment_date), value)
            for payment_date, value in by_day.items()
        )
    return totals


def _operation_brl(
    transaction: Transaction,
    fx_rates_by_date: Mapping[date, Decimal] | None = None,
) -> tuple[Decimal, Decimal, Decimal]:
    saved = getattr(transaction, "fx_rate", None)
    if saved is not None and _decimal(saved) > _ZERO:
        fx_rate = _decimal(saved)
    elif (
        is_usd_transaction(transaction)
        and fx_rates_by_date is not None
        and transaction.date in fx_rates_by_date
        and _decimal(fx_rates_by_date[transaction.date]) > _ZERO
    ):
        fx_rate = _decimal(fx_rates_by_date[transaction.date])
    else:
        fx_rate = Decimal("1")
    quantity = _decimal(transaction.quantity)
    price_brl = _decimal(transaction.price) * fx_rate
    fees_brl = _decimal(transaction.fees) * fx_rate
    return quantity, price_brl, fees_brl


def _net_external_flow_for_day(
    transactions: Iterable[Transaction],
    target_date: date,
    *,
    fx_rates_by_date: Mapping[date, Decimal] | None = None,
) -> Decimal:
    flow = _ZERO
    for transaction in transactions:
        if _next_business_date(transaction.date) != target_date:
            continue
        quantity, price_brl, fees_brl = _operation_brl(
            transaction,
            fx_rates_by_date=fx_rates_by_date,
        )
        if transaction.operation == OperationType.buy:
            flow += quantity * price_brl + fees_brl
        elif transaction.operation == OperationType.sell:
            flow -= quantity * price_brl - fees_brl
    return flow


async def _load_exact_treasury_prices(
    db: AsyncSession,
    tickers: Iterable[str],
    target_date: date,
) -> dict[str, Decimal]:
    normalized = sorted({str(ticker).upper() for ticker in tickers if ticker})
    if not normalized:
        return {}

    start_ts = datetime.combine(
        target_date,
        datetime.min.time(),
        tzinfo=UTC,
    )
    end_ts = datetime.combine(
        target_date,
        datetime.max.time(),
        tzinfo=UTC,
    )
    result = await db.execute(
        select(Asset.ticker, AssetPrice.close)
        .join(AssetPrice, AssetPrice.asset_id == Asset.id)
        .where(
            Asset.asset_type == AssetType.TESOURO_DIRETO.value,
            func.upper(Asset.ticker).in_(normalized),
            AssetPrice.timestamp >= start_ts,
            AssetPrice.timestamp <= end_ts,
        )
        .order_by(AssetPrice.timestamp.desc())
    )
    prices: dict[str, Decimal] = {}
    for ticker, close in result.all():
        key = str(ticker).upper()
        if key not in prices:
            prices[key] = _decimal(close)
    return prices


async def _is_confirmed_non_trading_treasury_date(
    db: AsyncSession,
    target_date: date,
) -> bool:
    """Confirma se a data é dia sem negociação do Tesouro (fim de semana, calendário certificado ou ausência global de PU)."""
    if target_date.weekday() >= 5:
        return True

    calendar_row = (
        await db.execute(
            select(MarketCalendarDay.is_business_day).where(
                MarketCalendarDay.market == "TESOURO_DIRETO_STANDARD",
                MarketCalendarDay.calendar_date == target_date,
            )
        )
    ).scalar_one_or_none()
    if calendar_row is not None:
        return not bool(calendar_row)

    start_ts = datetime.combine(
        target_date,
        datetime.min.time(),
        tzinfo=UTC,
    )
    end_ts = datetime.combine(
        target_date,
        datetime.max.time(),
        tzinfo=UTC,
    )
    any_treasury_price = (
        await db.execute(
            select(AssetPrice.id)
            .join(Asset, Asset.id == AssetPrice.asset_id)
            .where(
                Asset.asset_type == AssetType.TESOURO_DIRETO.value,
                AssetPrice.timestamp >= start_ts,
                AssetPrice.timestamp <= end_ts,
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    return any_treasury_price is None


async def _load_treasury_prices_with_holiday_carry(
    db: AsyncSession,
    tickers: Iterable[str],
    target_date: date,
    *,
    max_lookback_days: int = 5,
) -> dict[str, Decimal]:
    """Carrega PU exato na data; só propaga fechamento anterior quando a data é comprovadamente sem negociação."""
    requested = sorted({str(ticker).upper() for ticker in tickers if ticker})
    if not requested:
        return {}

    found = await _load_exact_treasury_prices(db, requested, target_date)
    missing = [ticker for ticker in requested if ticker not in found]
    if not missing:
        return found

    if not await _is_confirmed_non_trading_treasury_date(db, target_date):
        return found

    step = 1
    while missing and step <= max_lookback_days:
        prior_date = target_date - timedelta(days=step)
        prior_prices = await _load_exact_treasury_prices(db, missing, prior_date)
        for ticker, price in prior_prices.items():
            found.setdefault(ticker, price)
        missing = [ticker for ticker in requested if ticker not in found]
        if missing and not await _is_confirmed_non_trading_treasury_date(db, prior_date):
            break
        step += 1
    return found


async def _upsert_class_snapshots_batch(
    db: AsyncSession,
    snapshots: list[dict],
) -> None:
    if not snapshots:
        return
    stmt = pg_insert(PortfolioClassSnapshot).values(snapshots)
    stmt = stmt.on_conflict_do_update(
        constraint="uq_class_snapshot_portfolio_type_date",
        set_={
            "market_value": stmt.excluded.market_value,
            "cost_basis": stmt.excluded.cost_basis,
            "realized_pnl": stmt.excluded.realized_pnl,
            "unrealized_pnl": stmt.excluded.unrealized_pnl,
            "net_external_flow": stmt.excluded.net_external_flow,
            "dividends_day": stmt.excluded.dividends_day,
            "dividends_accumulated": stmt.excluded.dividends_accumulated,
            "daily_return_pct": stmt.excluded.daily_return_pct,
            "accumulated_return_pct": stmt.excluded.accumulated_return_pct,
            "has_partial_prices": stmt.excluded.has_partial_prices,
            "return_is_estimated": stmt.excluded.return_is_estimated,
            "valuation_status": stmt.excluded.valuation_status,
        },
    )
    await db.execute(stmt)


async def _default_upsert_class_snapshot(
    db: AsyncSession,
    portfolio_id: int,
    asset_type: AssetType,
    snapshot_date: date,
    values: dict,
) -> None:
    record = {
        "portfolio_id": portfolio_id,
        "asset_type": asset_type.value,
        "snapshot_date": snapshot_date,
        **values,
    }
    await _upsert_class_snapshots_batch(db, [record])


_upsert_class_snapshot = _default_upsert_class_snapshot


async def rebuild_class_snapshots(
    db: AsyncSession,
    portfolio_id: int,
    days_back: int | None = None,
    *,
    end_date: date | None = None,
) -> int:
    """Reconstrói a cadeia completa de TWR por classe usando apenas o banco.

    ``days_back`` é aceito por compatibilidade com o endpoint consolidado, mas a
    cadeia por classe é sempre reconstruída desde a primeira operação. Isso evita
    reiniciar o retorno acumulado no meio da série e prioriza fidelidade.
    """
    transaction_result = await db.execute(
        select(Transaction)
        .where(Transaction.portfolio_id == portfolio_id)
        .order_by(Transaction.date.asc(), Transaction.id.asc())
    )
    transactions = list(transaction_result.scalars().all())
    if not transactions:
        return 0

    portfolio_types: set[AssetType] = set()
    for transaction in transactions:
        parsed = _asset_type(transaction.asset_type)
        if parsed is None:
            continue
        portfolio_types.add(parsed)

    supported_transactions = [
        transaction
        for transaction in transactions
        if _asset_type(transaction.asset_type) in SUPPORTED_CLASS_TWR_TYPES
    ]
    market_transactions = [
        transaction
        for transaction in transactions
        if _asset_type(transaction.asset_type) in MARKET_PRICE_CLASS_TWR_TYPES
    ]
    treasury_transactions = [
        transaction
        for transaction in transactions
        if _asset_type(transaction.asset_type) == AssetType.TESOURO_DIRETO
    ]
    fixed_income_transactions = [
        transaction
        for transaction in transactions
        if _asset_type(transaction.asset_type) == AssetType.RENDA_FIXA
    ]
    if not supported_transactions:
        return 0

    if days_back is not None:
        logger.info(
            "[class_twr] portfolio=%s days_back=%s ignorado para preservar cadeia completa",
            portfolio_id,
            days_back,
        )

    today = end_date or datetime.now(UTC).date()
    has_crypto = any(_asset_type(t.asset_type) == AssetType.CRIPTO for t in supported_transactions)
    first_tx_date = supported_transactions[0].date
    start = first_tx_date if has_crypto else _next_business_date(first_tx_date)

    usd_transactions = [
        transaction
        for transaction in market_transactions
        if _asset_type(transaction.asset_type) in _USD_TYPES
    ]
    fx_rates_by_date: dict[date, Decimal] = {}
    fx_start = today
    if usd_transactions:
        first_tx_usd = min(transaction.date for transaction in usd_transactions)
        fx_start = min(start, first_tx_usd) - timedelta(days=5)
        fx_rates_by_date = await _load_required_usd_brl_rates(
            db,
            fx_start,
            today,
        )

    dividends_by_class_day = _group_received_dividends(
        await load_portfolio_dividend_entitlements(db, portfolio_id),
    )

    await db.execute(
        delete(PortfolioClassSnapshot).where(
            PortfolioClassSnapshot.portfolio_id == portfolio_id
        )
    )

    def _clone_tx_for_date(transaction: Transaction, effective_date: date) -> Transaction:
        if effective_date == transaction.date:
            return transaction
        return Transaction(
            id=transaction.id,
            portfolio_id=transaction.portfolio_id,
            asset_type=transaction.asset_type,
            ticker=transaction.ticker,
            operation=transaction.operation,
            date=effective_date,
            quantity=transaction.quantity,
            price=transaction.price,
            currency=transaction.currency,
            fx_rate=transaction.fx_rate,
            price_brl=transaction.price_brl,
            fees=transaction.fees,
            notes=transaction.notes,
            created_at=transaction.created_at,
            updated_at=transaction.updated_at,
            fixed_income_contract_id=transaction.fixed_income_contract_id,
        )

    effective_market_transactions: list[Transaction] = []
    transactions_by_day: dict[date, list[Transaction]] = defaultdict(list)
    for transaction in market_transactions:
        is_crypto = _asset_type(transaction.asset_type) == AssetType.CRIPTO
        effective_date = transaction.date if is_crypto else _next_business_date(transaction.date)
        effective_tx = _clone_tx_for_date(transaction, effective_date)
        effective_market_transactions.append(effective_tx)
        transactions_by_day[effective_date].append(effective_tx)

    effective_treasury_transactions: list[Transaction] = []
    treasury_transactions_by_day: dict[date, list[Transaction]] = defaultdict(list)
    for transaction in treasury_transactions:
        effective_date = _next_business_date(transaction.date)
        effective_tx = _clone_tx_for_date(transaction, effective_date)
        effective_treasury_transactions.append(effective_tx)
        treasury_transactions_by_day[effective_date].append(effective_tx)

    # Alinha data efetiva da Renda Fixa ao próximo dia útil (mesmo critério de
    # _net_external_flow_for_day) para evitar pico/queda artificial em fins de semana.
    effective_fixed_income_transactions: list[Transaction] = [
        _clone_tx_for_date(transaction, _next_business_date(transaction.date))
        for transaction in fixed_income_transactions
    ]

    tx_fx_rates_by_date = await load_transaction_usd_fx_rates(
        db,
        [*effective_market_transactions, *market_transactions],
    )
    if fx_rates_by_date:
        for d_key, d_rate in fx_rates_by_date.items():
            tx_fx_rates_by_date.setdefault(d_key, d_rate)

    normalized_market_tickers = sorted(
        {
            normalize_b3_equity_ticker(
                str(transaction.ticker).strip().upper(),
                str(getattr(transaction.asset_type, "value", transaction.asset_type) or "").upper(),
            )
            for transaction in market_transactions
        }
    )
    actions_by_ticker = await load_global_corporate_actions_by_ticker(
        db,
        normalized_market_tickers,
    )
    actions_by_ticker = await apply_portfolio_corporate_fraction_settlements(
        db,
        portfolio_id=portfolio_id,
        actions_by_ticker=actions_by_ticker,
    )
    treasury_alias_cache: dict[str, str] = {}

    return_states: dict[AssetType, ClassReturnState] = defaultdict(ClassReturnState)
    previous_cash_flow_by_class: dict[AssetType, Decimal] = defaultdict(lambda: _ZERO)
    treasury_inputs: list[DailyTwrInput] = []
    treasury_realized_pnl = _ZERO
    snapshots_buffer: list[dict] = []
    count = 0
    cursor = start

    async def _record_snapshot(
        asset_type: AssetType,
        snapshot_date: date,
        values: dict,
    ) -> None:
        if _upsert_class_snapshot is not _default_upsert_class_snapshot:
            await _upsert_class_snapshot(
                db,
                portfolio_id,
                asset_type,
                snapshot_date,
                values,
            )
            return

        snapshots_buffer.append(
            {
                "portfolio_id": portfolio_id,
                "asset_type": asset_type.value,
                "snapshot_date": snapshot_date,
                **values,
            }
        )
        if len(snapshots_buffer) >= 100:
            await _upsert_class_snapshots_batch(db, snapshots_buffer)
            snapshots_buffer.clear()
    while cursor <= today:
        external_flows: dict[AssetType, Decimal] = defaultdict(lambda: _ZERO)
        for transaction in transactions_by_day.get(cursor, []):
            parsed = _asset_type(transaction.asset_type)
            if parsed not in SUPPORTED_CLASS_TWR_TYPES:
                continue
            quantity, price_brl, fees_brl = _operation_brl(
                transaction,
                fx_rates_by_date=tx_fx_rates_by_date,
            )
            if transaction.operation == OperationType.buy:
                external_flows[parsed] += quantity * price_brl + fees_brl
            elif transaction.operation == OperationType.sell:
                external_flows[parsed] -= quantity * price_brl - fees_brl

        projected_positions = project_class_positions_at(
            effective_market_transactions,
            actions_by_ticker,
            target_date=cursor,
            fx_rates_by_date=tx_fx_rates_by_date,
        )
        open_by_class, realized_by_class = aggregate_class_positions(
            projected_positions.values()
        )

        for asset_type in sorted(
            MARKET_PRICE_CLASS_TWR_TYPES & portfolio_types,
            key=lambda item: item.value,
        ):
            open_positions = open_by_class.get(asset_type, [])
            requirements = [
                (position.ticker, asset_type)
                for position in open_positions
            ]
            if requirements:
                prices, pre_listing, _real_gaps = (
                    await get_prices_at_date_with_lifecycle(
                        db,
                        requirements,
                        cursor,
                    )
                )
            else:
                prices, pre_listing = {}, set()
            fx_rate = Decimal(1)
            if asset_type in _USD_TYPES and requirements:
                fx_rate = fx_rates_by_date.get(cursor)
                if fx_rate is None:
                    prev = cursor - timedelta(days=1)
                    while prev not in fx_rates_by_date and prev >= fx_start:
                        prev -= timedelta(days=1)
                    fx_rate = fx_rates_by_date.get(prev)
                    if fx_rate is None:
                        persisted_fx = await load_usd_brl_rate_at_or_before(db, cursor)
                        if persisted_fx is not None:
                            fx_rate = persisted_fx.rate
                            fx_rates_by_date[cursor] = fx_rate
                        else:
                            raise RuntimeError(
                                f"cobertura USD-BRL persistida indisponível em ou antes de {cursor.isoformat()}"
                            )

            market_value = _ZERO
            cost_basis = _ZERO
            has_pending_fraction = any(
                position.asset_type == asset_type
                and position.has_pending_fraction
                for position in projected_positions.values()
            )
            has_partial_prices = has_pending_fraction
            for position in open_positions:
                ticker_upper = position.ticker.upper()
                close = (
                    None
                    if ticker_upper in pre_listing
                    else prices.get(ticker_upper)
                )
                if close is None:
                    if ticker_upper not in pre_listing:
                        has_partial_prices = True
                    close_decimal = (
                        position.cost / position.quantity
                        if position.quantity > 0
                        else _ZERO
                    )
                else:
                    close_decimal = _decimal(close) * fx_rate
                market_value += position.quantity * close_decimal
                cost_basis += position.cost

            class_state = return_states[asset_type]
            dividends_day = dividends_by_class_day.get((asset_type, cursor), _ZERO)
            cash_flow_total = sum(
                (
                    position.corporate_action_cash_flow_total
                    for position in projected_positions.values()
                    if position.asset_type == asset_type
                ),
                _ZERO,
            )
            pending_fraction_value = sum(
                (
                    position.pending_fraction_cost_basis
                    for position in projected_positions.values()
                    if position.asset_type == asset_type
                ),
                _ZERO,
            )
            cash_flow_day = cash_flow_total - previous_cash_flow_by_class[asset_type]
            previous_cash_flow_by_class[asset_type] = cash_flow_total
            class_state.dividends_accumulated += dividends_day
            twr_value = market_value + pending_fraction_value
            daily_return = calculate_daily_twr_pct(
                class_state.previous_value,
                twr_value,
                net_external_flow=external_flows[asset_type],
                dividends_day=(dividends_day + cash_flow_day),
            )
            class_state.accumulated_return_pct = append_compounded_return_pct(
                class_state.accumulated_return_pct,
                daily_return,
            )
            unrealized_pnl = market_value - cost_basis

            await _record_snapshot(
                asset_type,
                cursor,
                {
                    "market_value": market_value.quantize(_MONEY),
                    "cost_basis": cost_basis.quantize(_MONEY),
                    "realized_pnl": realized_by_class.get(asset_type, _ZERO).quantize(_MONEY),
                    "unrealized_pnl": unrealized_pnl.quantize(_MONEY),
                    "net_external_flow": external_flows[asset_type].quantize(_MONEY),
                    "dividends_day": dividends_day.quantize(_MONEY),
                    "dividends_accumulated": class_state.dividends_accumulated.quantize(_MONEY),
                    "daily_return_pct": daily_return,
                    "accumulated_return_pct": class_state.accumulated_return_pct,
                    "has_partial_prices": has_partial_prices,
                    "return_is_estimated": has_partial_prices,
                    "valuation_status": (
                        "pending_corporate_action_fraction"
                        if has_pending_fraction
                        else (
                            "partial_prices"
                            if has_partial_prices
                            else "complete"
                        )
                    ),
                },
            )
            class_state.previous_value = twr_value
            count += 1

        if AssetType.TESOURO_DIRETO in portfolio_types:
            treasury_state = return_states[AssetType.TESOURO_DIRETO]
            treasury_flow = _ZERO
            for transaction in treasury_transactions_by_day.get(cursor, []):
                quantity, price_brl, fees_brl = _operation_brl(transaction)
                if transaction.operation == OperationType.buy:
                    treasury_flow += quantity * price_brl + fees_brl
                elif transaction.operation == OperationType.sell:
                    treasury_flow -= quantity * price_brl - fees_brl

            treasury_positions = project_class_positions_at(
                effective_treasury_transactions,
                {},
                target_date=cursor,
            )
            treasury_open, treasury_realized = aggregate_class_positions(
                treasury_positions.values()
            )
            treasury_realized_pnl = treasury_realized.get(
                AssetType.TESOURO_DIRETO,
                treasury_realized_pnl,
            )
            open_positions = treasury_open.get(AssetType.TESOURO_DIRETO, [])
            price_date = (
                cursor - timedelta(days=cursor.weekday() - 4)
                if cursor.weekday() >= 5
                else cursor
            )
            resolved_tickers_by_pos: dict[str, str] = {}
            for position in open_positions:
                raw_t = str(position.ticker).upper()
                if raw_t not in treasury_alias_cache:
                    canonical_t = None
                    if isinstance(db, AsyncSession):
                        try:
                            canonical_t = await resolve_treasury_symbol(db, position.ticker)
                        except Exception:
                            canonical_t = None
                    treasury_alias_cache[raw_t] = (
                        canonical_t.strip().upper() if canonical_t else raw_t
                    )
                resolved_tickers_by_pos[raw_t] = treasury_alias_cache[raw_t]

            treasury_prices = await _load_treasury_prices_with_holiday_carry(
                db,
                resolved_tickers_by_pos.values(),
                price_date,
            )
            has_coverage = all(
                resolved_tickers_by_pos[str(position.ticker).upper()] in treasury_prices
                for position in open_positions
            )
            market_value = _ZERO
            cost_basis = _ZERO
            for position in open_positions:
                close = treasury_prices.get(
                    resolved_tickers_by_pos[str(position.ticker).upper()]
                )
                if close is not None:
                    market_value += position.quantity * close
                cost_basis += position.cost

            treasury_income_day = dividends_by_class_day.get(
                (AssetType.TESOURO_DIRETO, cursor),
                _ZERO,
            )
            treasury_state.dividends_accumulated += treasury_income_day

            treasury_inputs.append(
                DailyTwrInput(
                    reference_date=cursor,
                    market_value=market_value,
                    net_external_flow=treasury_flow,
                    income_day=treasury_income_day,
                    has_coverage=has_coverage,
                )
            )
            treasury_point = build_daily_twr_chain(treasury_inputs)[-1]
            if treasury_point.available:
                unrealized_pnl = market_value - cost_basis
                await _record_snapshot(
                    AssetType.TESOURO_DIRETO,
                    cursor,
                    {
                        "market_value": market_value.quantize(_MONEY),
                        "cost_basis": cost_basis.quantize(_MONEY),
                        "realized_pnl": treasury_realized_pnl.quantize(_MONEY),
                        "unrealized_pnl": unrealized_pnl.quantize(_MONEY),
                        "net_external_flow": treasury_flow.quantize(_MONEY),
                        "dividends_day": treasury_income_day.quantize(
                            _MONEY
                        ),
                        "dividends_accumulated": treasury_state.dividends_accumulated.quantize(
                            _MONEY
                        ),
                        "daily_return_pct": treasury_point.daily_return_pct,
                        "accumulated_return_pct": treasury_point.accumulated_return_pct,
                        "has_partial_prices": False,
                        "return_is_estimated": False,
                        "valuation_status": "complete",
                    },
                )
                count += 1

        if AssetType.RENDA_FIXA in portfolio_types:
            class_state = return_states[AssetType.RENDA_FIXA]
            coverage = await fixed_income_coverage_from_transactions(
                db,
                effective_fixed_income_transactions,
                cursor,
            )
            totals = await get_fixed_income_totals_from_transactions(
                db,
                effective_fixed_income_transactions,
                cursor,
            )
            market_value = _decimal(totals["current_value"])
            cost_basis = _decimal(totals["invested_amount"])
            external_flow = _net_external_flow_for_day(
                effective_fixed_income_transactions,
                cursor,
            ).quantize(_MONEY)
            coverage_complete, return_is_estimated, valuation_status = (
                _fixed_income_snapshot_quality(coverage, class_state)
            )
            daily_return = _ZERO
            if coverage_complete:
                daily_return = calculate_daily_twr_pct(
                    class_state.previous_value,
                    market_value,
                    net_external_flow=external_flow,
                    dividends_day=_ZERO,
                )
                class_state.accumulated_return_pct = append_compounded_return_pct(
                    class_state.accumulated_return_pct,
                    daily_return,
                )
            unrealized_pnl = market_value - cost_basis

            await _record_snapshot(
                AssetType.RENDA_FIXA,
                cursor,
                {
                    "market_value": market_value.quantize(_MONEY),
                    "cost_basis": cost_basis.quantize(_MONEY),
                    "realized_pnl": _ZERO.quantize(_MONEY),
                    "unrealized_pnl": unrealized_pnl.quantize(_MONEY),
                    "net_external_flow": external_flow,
                    "dividends_day": _ZERO.quantize(_MONEY),
                    "dividends_accumulated": _ZERO.quantize(_MONEY),
                    "daily_return_pct": daily_return,
                    "accumulated_return_pct": class_state.accumulated_return_pct,
                    "has_partial_prices": False,
                    "return_is_estimated": return_is_estimated,
                    "valuation_status": valuation_status,
                },
            )
            class_state.previous_value = market_value if coverage_complete else None
            count += 1

        if count and count % 100 == 0:
            if snapshots_buffer:
                await _upsert_class_snapshots_batch(db, snapshots_buffer)
                snapshots_buffer.clear()
            await db.commit()
        cursor += timedelta(days=1)

    if snapshots_buffer:
        await _upsert_class_snapshots_batch(db, snapshots_buffer)
        snapshots_buffer.clear()
    await db.commit()
    logger.info(
        "[class_twr] portfolio=%s snapshots=%s start=%s supported=%s unavailable=%s",
        portfolio_id,
        count,
        start,
        sorted(item.value for item in SUPPORTED_CLASS_TWR_TYPES & portfolio_types),
        sorted(item.value for item in UNSUPPORTED_CLASS_TWR_TYPES & portfolio_types),
    )
    return count
