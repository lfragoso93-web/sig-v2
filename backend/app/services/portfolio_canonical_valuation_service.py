"""Composição canônica do valuation diário da carteira.

Ativos de mercado usam o histórico genérico. Renda Fixa e Tesouro não são enviados
para o lookup legado: entram pelo custo apenas como base intermediária e são
substituídos pelos respectivos motores dedicados antes do retorno.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.asset_types import DEDICATED_PRICE_TYPES, NO_QUOTE_TYPES
from app.models.asset import Asset, AssetType
from app.models.asset_price import AssetPrice
from app.models.transaction import OperationType, Transaction
from app.services.fixed_income_valuation_service import (
    RENDA_FIXA_TYPE,
    _aggregate_applications,
    _apply_redemption,
    _application_from_buy,
    _is_buy,
    _is_sell,
)
from app.services.fx_rate_reader import (
    is_usd_transaction,
    load_transaction_usd_fx_rates,
    load_usd_brl_rate_at_or_before,
)
from app.services.lifecycle_aware_price_service import get_prices_at_date_with_lifecycle
from app.services.portfolio_position_state_service import build_positions_at
from app.services.treasury_catalog_service import resolve_treasury_symbol

_ZERO = Decimal("0")
_MONEY = Decimal("0.01")
_PCT = Decimal("0.0001")
_CLASS_TOTAL_ROUNDING_TOLERANCE = Decimal("0.02")
_TREASURY_TYPE = AssetType.TESOURO_DIRETO.value
_SYNTHETIC_CERTIFICATION_PROVIDER = "synthetic-certification"
_NON_MARKET_TYPES = NO_QUOTE_TYPES | DEDICATED_PRICE_TYPES


def _asset_type(value: object) -> AssetType:
    raw = getattr(value, "value", value)
    try:
        return AssetType(str(raw))
    except (TypeError, ValueError):
        return AssetType.ACAO


def _average_price_from_state(state: object) -> Decimal:
    """Deriva o custo médio da projeção canônica sem depender de campo legado."""
    qty = Decimal(str(getattr(state, "qty", 0) or 0))
    cost = Decimal(str(getattr(state, "cost", 0) or 0))
    return cost / qty if qty else _ZERO


def _corporate_action_cash_flow_total(positions: dict) -> Decimal:
    """Soma fluxos economicos derivados sem mistura-los a valor de mercado/PnL."""
    total = _ZERO
    for state in positions.values():
        for cash_flow in getattr(state, "corporate_action_cash_flows", ()) or ():
            total += Decimal(str(getattr(cash_flow, "gross_amount_brl", 0) or 0))
    return total.quantize(_MONEY)


def _pending_fraction_value(positions: dict) -> Decimal:
    """Soma custo pendente de fracoes em liquidacao futura para preservar base de TWR."""
    total = _ZERO
    for state in positions.values():
        total += Decimal(str(getattr(state, "pending_fraction_cost_basis", 0) or 0))
    return total.quantize(_MONEY)


async def _persisted_treasury_ticker(db: AsyncSession, canonical: str) -> str:
    result = await db.execute(
        select(Asset.ticker).where(
            Asset.asset_type == _TREASURY_TYPE,
            func.lower(Asset.ticker) == canonical.lower(),
        )
    )
    found = result.scalars().first()
    return str(found) if found else canonical


async def _synthetic_certification_treasury_ticker(
    db: AsyncSession,
    ticker: str,
) -> str | None:
    result = await db.execute(
        select(Asset.ticker).where(
            Asset.ticker == ticker,
            Asset.asset_type == _TREASURY_TYPE,
            Asset.provider == _SYNTHETIC_CERTIFICATION_PROVIDER,
        )
    )
    found = result.scalars().first()
    return str(found) if found else None


async def _treasury_price_at_or_before(
    db: AsyncSession,
    ticker: str,
    target_date: date,
) -> Decimal | None:
    prices = await _treasury_prices_at_or_before_batch(db, [ticker], target_date)
    return prices.get(ticker.lower())


async def _treasury_prices_at_or_before_batch(
    db: AsyncSession,
    tickers: Iterable[str],
    target_date: date,
) -> dict[str, Decimal]:
    normalized = sorted({str(ticker).lower() for ticker in tickers if ticker})
    if not normalized:
        return {}

    upper_ts = datetime.combine(target_date, datetime.max.time(), tzinfo=timezone.utc)
    result = await db.execute(
        select(func.lower(Asset.ticker), AssetPrice.close)
        .join(AssetPrice, AssetPrice.asset_id == Asset.id)
        .where(
            Asset.asset_type == _TREASURY_TYPE,
            func.lower(Asset.ticker).in_(normalized),
            AssetPrice.timestamp <= upper_ts,
        )
        .distinct(func.lower(Asset.ticker))
        .order_by(func.lower(Asset.ticker).asc(), AssetPrice.timestamp.desc())
    )
    return {
        str(ticker).lower(): Decimal(str(close))
        for ticker, close in result.all()
        if close is not None
    }


async def _base_totals_without_dedicated_lookup(
    db: AsyncSession,
    portfolio_id: int,
    target_date: date,
    positions: dict | None = None,
    transactions: list[Transaction] | None = None,
    fx_rates_by_date: Mapping[date, Decimal] | None = None,
) -> dict:
    """Replica a base patrimonial sem consultar preços para classes dedicadas."""
    if positions is None:
        positions = await build_positions_at(
            db,
            portfolio_id,
            target_date,
            transactions=transactions,
            fx_rates_by_date=fx_rates_by_date,
        )
    if not positions:
        return {
            "market_value": _ZERO,
            "cost_basis": _ZERO,
            "invested_total": _ZERO,
            "realized_pnl": _ZERO,
            "unrealized_pnl": _ZERO,
            "total_pnl": _ZERO,
            "return_pct": _ZERO,
            "corporate_action_cash_flow_total": _ZERO,
            "pending_fraction_value": _ZERO,
            "pre_listing_assets": 0,
            "real_price_gaps": 0,
            "market_value_by_class": {},
            "fixed_income_base_realized_pnl": _ZERO,
        }

    tickers = list(positions)
    rows = await db.execute(
        select(Asset.ticker, Asset.asset_type).where(Asset.ticker.in_(tickers))
    )
    persisted_types_by_ticker: dict[str, set[AssetType]] = defaultdict(set)
    for row in rows.all():
        persisted_types_by_ticker[str(row.ticker)].add(_asset_type(row.asset_type))

    requirements: list[tuple[str, AssetType]] = []
    effective_types: dict[str, AssetType] = {}
    for ticker, state in positions.items():
        state_type = _asset_type(state.asset_type)
        matching_types = persisted_types_by_ticker.get(ticker, set())
        if state_type in matching_types or not matching_types:
            current_type = state_type
        else:
            current_type = next(iter(matching_types))
        effective_types[ticker] = current_type
        if state.qty > 0 and current_type not in _NON_MARKET_TYPES:
            requirements.append((ticker, current_type))

    if requirements:
        prices, pre_listing, real_gaps = await get_prices_at_date_with_lifecycle(
            db,
            requirements,
            target_date,
        )
    else:
        prices, pre_listing, real_gaps = {}, set(), set()

    if real_gaps:
        raise RuntimeError(
            "cobertura persistida de preço indisponível para: "
            + ", ".join(sorted(real_gaps))
        )

    fx_snapshot = Decimal("1")
    if any(state.is_usd for state in positions.values()):
        persisted_fx = await load_usd_brl_rate_at_or_before(db, target_date)
        if persisted_fx is None:
            raise RuntimeError(
                f"cobertura USD-BRL persistida indisponível em ou antes de {target_date.isoformat()}"
            )
        fx_snapshot = persisted_fx.rate

    market_value = _ZERO
    market_value_by_class: dict[str, Decimal] = defaultdict(lambda: _ZERO)
    cost_basis = _ZERO
    realized_pnl = _ZERO
    fixed_income_base_realized_pnl = _ZERO
    for ticker, state in positions.items():
        current_type = effective_types[ticker]
        average_price = _average_price_from_state(state)
        if state.qty <= 0:
            close_brl = _ZERO
        elif current_type in _NON_MARKET_TYPES or ticker.upper() in pre_listing:
            # average_price já está em BRL (state.cost / state.qty); não multiplicar novamente por fx_snapshot.
            close_brl = average_price
        else:
            close = Decimal(str(prices[ticker.upper()]))
            close_brl = close * fx_snapshot if state.is_usd else close
        position_value = state.qty * close_brl
        market_value += position_value
        market_value_by_class[current_type.value] += position_value
        cost_basis += state.cost
        realized_pnl += state.realized_pnl
        if current_type == AssetType.RENDA_FIXA:
            fixed_income_base_realized_pnl += state.realized_pnl

    if transactions is not None:
        resolved_fx = (
            fx_rates_by_date
            if fx_rates_by_date is not None
            else await load_transaction_usd_fx_rates(db, transactions)
        )
        invested_total = _ZERO
        for tx in transactions:
            if tx.date > target_date:
                continue
            tx_fx = Decimal("1")
            if is_usd_transaction(tx):
                saved = getattr(tx, "fx_rate", None)
                if saved is not None and Decimal(str(saved)) > 0:
                    tx_fx = Decimal(str(saved))
                elif tx.date in resolved_fx and resolved_fx[tx.date] > 0:
                    tx_fx = resolved_fx[tx.date]
            qty = Decimal(str(tx.quantity or 0))
            price = Decimal(str(tx.price or 0))
            fees = Decimal(str(tx.fees or 0))
            if tx.operation == OperationType.buy:
                invested_total += (qty * price + fees) * tx_fx
            else:
                invested_total -= (qty * price - fees) * tx_fx
    else:
        tx_rows_result = await db.execute(
            select(Transaction).where(
                Transaction.portfolio_id == portfolio_id,
                Transaction.date <= target_date,
            )
        )
        if not hasattr(tx_rows_result, "scalars"):
            invested_total = Decimal(str(tx_rows_result.scalar_one() or 0))
        else:
            loaded_txs = list(tx_rows_result.scalars().all())
            resolved_fx = (
                fx_rates_by_date
                if fx_rates_by_date is not None
                else await load_transaction_usd_fx_rates(db, loaded_txs)
            )
            invested_total = _ZERO
            for tx in loaded_txs:
                tx_fx = Decimal("1")
                if is_usd_transaction(tx):
                    saved = getattr(tx, "fx_rate", None)
                    if saved is not None and Decimal(str(saved)) > 0:
                        tx_fx = Decimal(str(saved))
                    elif tx.date in resolved_fx and resolved_fx[tx.date] > 0:
                        tx_fx = resolved_fx[tx.date]
                qty = Decimal(str(tx.quantity or 0))
                price = Decimal(str(tx.price or 0))
                fees = Decimal(str(tx.fees or 0))
                if tx.operation == OperationType.buy:
                    invested_total += (qty * price + fees) * tx_fx
                else:
                    invested_total -= (qty * price - fees) * tx_fx
    unrealized_pnl = market_value - cost_basis
    total_pnl = realized_pnl + unrealized_pnl
    return_base = cost_basis + max(realized_pnl, _ZERO)
    if return_base > 0:
        return_pct = total_pnl / return_base * Decimal("100")
    elif invested_total > 0:
        return_pct = total_pnl / invested_total * Decimal("100")
    else:
        return_pct = _ZERO

    return {
        "market_value": market_value.quantize(_MONEY),
        "cost_basis": cost_basis.quantize(_MONEY),
        "invested_total": invested_total.quantize(_MONEY),
        "realized_pnl": realized_pnl.quantize(_MONEY),
        "unrealized_pnl": unrealized_pnl.quantize(_MONEY),
        "total_pnl": total_pnl.quantize(_MONEY),
        "return_pct": return_pct.quantize(_PCT),
        "corporate_action_cash_flow_total": _corporate_action_cash_flow_total(
            positions,
        ),
        "pending_fraction_value": _pending_fraction_value(positions),
        "pre_listing_assets": len(pre_listing),
        "real_price_gaps": len(real_gaps),
        "market_value_by_class": {
            key: value.quantize(_MONEY) for key, value in market_value_by_class.items()
        },
        "fixed_income_base_realized_pnl": fixed_income_base_realized_pnl.quantize(_MONEY),
    }


async def _fixed_income_totals_at_date(
    db: AsyncSession,
    portfolio_id: int,
    target_date: date,
    transactions: list[Transaction] | None = None,
) -> dict[str, Decimal]:
    """Calcula Renda Fixa usando somente lançamentos existentes até a data-alvo."""
    if transactions is None:
        result = await db.execute(
            select(Transaction)
            .where(
                Transaction.portfolio_id == portfolio_id,
                Transaction.asset_type == RENDA_FIXA_TYPE,
                Transaction.date <= target_date,
            )
            .order_by(Transaction.date.asc(), Transaction.id.asc())
        )
        fixed_income_transactions = list(result.scalars().all())
    else:
        fixed_income_transactions = [
            tx
            for tx in transactions
            if tx.date <= target_date
            and str(getattr(tx, "asset_type", "") or "").upper() == RENDA_FIXA_TYPE
        ]

    applications = []
    rf_total_bought = _ZERO
    rf_total_sold = _ZERO
    for tx in fixed_income_transactions:
        qty = Decimal(str(getattr(tx, "quantity", 0) or 0))
        price = Decimal(str(getattr(tx, "price", 0) or 0))
        fees = Decimal(str(getattr(tx, "fees", 0) or 0))
        if _is_buy(tx.operation):
            rf_total_bought += qty * price + fees
            application = _application_from_buy(tx)
            if application.invested_amount > 0:
                applications.append(application)
        elif _is_sell(tx.operation):
            rf_total_sold += qty * price - fees
            _apply_redemption(applications, tx)

    valuations = await _aggregate_applications(db, applications, target_date)
    invested = sum((item.invested_amount for item in valuations), _ZERO).quantize(_MONEY)
    current = sum((item.current_value for item in valuations), _ZERO).quantize(_MONEY)
    redeemed_principal = rf_total_bought - invested
    realized = (rf_total_sold - redeemed_principal).quantize(_MONEY)
    return {
        "invested_amount": invested,
        "current_value": current,
        "income_amount": (current - invested).quantize(_MONEY),
        "realized_pnl": realized,
    }


async def _treasury_correction_at_date(
    db: AsyncSession,
    portfolio_id: int,
    target_date: date,
    positions: dict | None = None,
    treasury_symbol_cache: dict[str, str | None] | None = None,
    treasury_ticker_cache: dict[str, str] | None = None,
) -> dict[str, Decimal | int]:
    """Substitui o proxy por custo médio pelo preço do ativo oficial do Tesouro."""
    if positions is None:
        positions = await build_positions_at(db, portfolio_id, target_date)
    correction = _ZERO
    matched = 0
    unresolved = 0
    treasury_positions: list[tuple[object, str]] = []

    for ticker, state in positions.items():
        raw_type = state.asset_type.value if hasattr(state.asset_type, "value") else str(state.asset_type or "")
        if raw_type.upper() != _TREASURY_TYPE:
            continue

        synthetic_ticker = await _synthetic_certification_treasury_ticker(db, ticker)
        if synthetic_ticker:
            treasury_positions.append((state, synthetic_ticker))
            continue

        canonical = None
        if treasury_symbol_cache is not None and ticker in treasury_symbol_cache:
            canonical = treasury_symbol_cache[ticker]
        else:
            canonical = await resolve_treasury_symbol(db, ticker)
            if treasury_symbol_cache is not None:
                treasury_symbol_cache[ticker] = canonical
        if not canonical:
            unresolved += 1
            continue

        if treasury_ticker_cache is not None and canonical in treasury_ticker_cache:
            price_ticker = treasury_ticker_cache[canonical]
        else:
            price_ticker = await _persisted_treasury_ticker(db, canonical)
            if treasury_ticker_cache is not None:
                treasury_ticker_cache[canonical] = price_ticker
        treasury_positions.append((state, price_ticker))

    prices = await _treasury_prices_at_or_before_batch(
        db,
        [price_ticker for _, price_ticker in treasury_positions],
        target_date,
    )
    for state, price_ticker in treasury_positions:
        price = prices.get(price_ticker.lower())
        if price is None:
            unresolved += 1
            continue

        canonical_value = state.qty * price
        proxy_value = state.cost
        correction += canonical_value - proxy_value
        matched += 1

    return {
        "correction": correction.quantize(_MONEY),
        "matched": matched,
        "unresolved": unresolved,
    }


async def calculate_canonical_portfolio_totals(
    db: AsyncSession,
    portfolio_id: int,
    target_date: date,
    transactions: list[Transaction] | None = None,
    treasury_symbol_cache: dict[str, str | None] | None = None,
    treasury_ticker_cache: dict[str, str] | None = None,
    fx_rates_by_date: Mapping[date, Decimal] | None = None,
) -> dict:
    """Retorna totais de mercado corrigidos por Renda Fixa e Tesouro."""
    positions = await build_positions_at(
        db,
        portfolio_id,
        target_date,
        transactions=transactions,
        fx_rates_by_date=fx_rates_by_date,
    )
    totals = await _base_totals_without_dedicated_lookup(
        db,
        portfolio_id,
        target_date,
        positions=positions,
        transactions=transactions,
        fx_rates_by_date=fx_rates_by_date,
    )
    fixed_income = await _fixed_income_totals_at_date(
        db,
        portfolio_id,
        target_date,
        transactions=transactions,
    )
    treasury = await _treasury_correction_at_date(
        db,
        portfolio_id,
        target_date,
        positions=positions,
        treasury_symbol_cache=treasury_symbol_cache,
        treasury_ticker_cache=treasury_ticker_cache,
    )

    fixed_income_base = Decimal(
        str(totals["market_value_by_class"].get(AssetType.RENDA_FIXA.value, _ZERO))
    )
    fixed_income_cost_correction = fixed_income["invested_amount"] - fixed_income_base
    fixed_income_market_correction = fixed_income["current_value"] - fixed_income_base
    treasury_correction = Decimal(str(treasury["correction"]))
    market_value = (
        Decimal(str(totals["market_value"]))
        + fixed_income_market_correction
        + treasury_correction
    )
    cost_basis = Decimal(str(totals["cost_basis"])) + fixed_income_cost_correction
    unrealized_pnl = market_value - cost_basis
    fixed_income_base_realized = Decimal(
        str(totals.get("fixed_income_base_realized_pnl", _ZERO))
    )
    fixed_income_dedicated_realized = Decimal(
        str(fixed_income.get("realized_pnl", _ZERO))
    )
    realized_pnl = (
        Decimal(str(totals["realized_pnl"]))
        - fixed_income_base_realized
        + fixed_income_dedicated_realized
    )
    total_pnl = realized_pnl + unrealized_pnl
    invested_total = Decimal(str(totals["invested_total"]))

    market_value_by_class = dict(totals["market_value_by_class"])
    if (
        fixed_income_base
        or fixed_income["invested_amount"]
        or fixed_income["current_value"]
    ):
        market_value_by_class[AssetType.RENDA_FIXA.value] = fixed_income[
            "current_value"
        ].quantize(_MONEY)
    if treasury_correction:
        market_value_by_class[AssetType.TESOURO_DIRETO.value] = (
            Decimal(str(market_value_by_class.get(AssetType.TESOURO_DIRETO.value, _ZERO)))
            + treasury_correction
        ).quantize(_MONEY)

    class_total = sum(market_value_by_class.values(), _ZERO).quantize(_MONEY)
    rounded_market_value = market_value.quantize(_MONEY)
    class_delta = rounded_market_value - class_total
    if class_delta and abs(class_delta) <= _CLASS_TOTAL_ROUNDING_TOLERANCE:
        adjustment_key = max(
            market_value_by_class,
            key=lambda item: abs(market_value_by_class[item]),
        )
        market_value_by_class[adjustment_key] = (
            market_value_by_class[adjustment_key] + class_delta
        ).quantize(_MONEY)
        class_total = sum(market_value_by_class.values(), _ZERO).quantize(_MONEY)

    if class_total != rounded_market_value:
        raise RuntimeError(
            "distribuição canônica por classe divergiu do patrimônio: "
            f"classes={class_total} total={rounded_market_value}"
        )

    return_base = cost_basis + max(realized_pnl, _ZERO)
    if return_base > 0:
        return_pct = total_pnl / return_base * Decimal("100")
    elif invested_total > 0:
        return_pct = total_pnl / invested_total * Decimal("100")
    else:
        return_pct = _ZERO

    return {
        **totals,
        "market_value": market_value.quantize(_MONEY),
        "cost_basis": cost_basis.quantize(_MONEY),
        "realized_pnl": realized_pnl.quantize(_MONEY),
        "unrealized_pnl": unrealized_pnl.quantize(_MONEY),
        "total_pnl": total_pnl.quantize(_MONEY),
        "return_pct": return_pct.quantize(_PCT),
        "market_value_by_class": market_value_by_class,
        "fixed_income_invested": fixed_income["invested_amount"],
        "fixed_income_current": fixed_income["current_value"],
        "fixed_income_income": fixed_income["income_amount"],
        "treasury_correction": treasury["correction"],
        "treasury_matched": treasury["matched"],
        "treasury_unresolved": treasury["unresolved"],
    }
