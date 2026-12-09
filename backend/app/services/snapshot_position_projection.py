"""Adaptação read-only de transações de carteira para projeções históricas."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from datetime import date
from decimal import Decimal

from app.core.asset_types import normalize_b3_equity_ticker
from app.models.transaction import OperationType, Transaction
from app.services.corporate_action_engine import NormalizedCorporateAction
from app.services.corporate_event_fractional_resolution import (
    FractionalResolutionPolicy,
)
from app.services.position_timeline_projection import (
    CanonicalCorporateActionCashFlow,
    PositionMovement,
    PositionMovementKind,
    PositionTimelineProjection,
    project_position_timeline,
)
from app.services.corporate_action_multi_asset_timeline import (
    expand_component_bonus_movements,
    expand_incorporation_movements,
)

_USD_ASSET_TYPES = {"STOCK", "ETF_INTERNACIONAL"}


def _asset_type_value(value: object) -> str:
    return str(getattr(value, "value", value) or "").upper()


def _movement_from_transaction(
    tx: Transaction,
    fx_rates_by_date: Mapping[date, Decimal] | None = None,
) -> PositionMovement:
    asset_type = _asset_type_value(tx.asset_type)
    is_usd = (
        str(getattr(tx, "currency", "BRL") or "BRL").upper() == "USD"
        or asset_type in _USD_ASSET_TYPES
    )
    fx_rate = Decimal(1)
    saved_rate = getattr(tx, "fx_rate", None)
    if is_usd:
        if saved_rate is not None and Decimal(str(saved_rate)) > 0:
            fx_rate = Decimal(str(saved_rate))
        elif fx_rates_by_date is not None and tx.date in fx_rates_by_date:
            resolved = Decimal(str(fx_rates_by_date[tx.date]))
            if resolved > 0:
                fx_rate = resolved

    price = Decimal(str(tx.price or 0))
    fees = Decimal(str(tx.fees or 0))
    kind = (
        PositionMovementKind.BUY
        if tx.operation == OperationType.buy
        else PositionMovementKind.SELL
    )
    return PositionMovement(
        movement_date=tx.date,
        kind=kind,
        quantity=Decimal(str(tx.quantity or 0)),
        unit_price=price * fx_rate,
        fees=fees * fx_rate,
        total_cost_original_currency=(
            Decimal(str(tx.quantity or 0)) * price + fees
            if is_usd and tx.operation == OperationType.buy
            else Decimal(0)
        ),
        transaction_id=getattr(tx, "id", None),
        ticker=str(tx.ticker).strip().upper(),
        asset_type=asset_type,
        currency=str(getattr(tx, "currency", "BRL") or "BRL").upper(),
        unit_price_original_currency=price if is_usd else None,
    )


def project_transaction_timelines(
    *,
    transactions: Iterable[Transaction],
    actions_by_ticker: Mapping[str, Sequence[NormalizedCorporateAction]],
    target_date: date,
    fx_rates_by_date: Mapping[date, Decimal] | None = None,
) -> dict[str, tuple[PositionTimelineProjection, str, bool]]:
    """Projeta todas as linhas temporais, inclusive posições já encerradas."""

    transaction_list = list(transactions)
    movements_by_ticker: dict[str, list[PositionMovement]] = defaultdict(list)
    metadata: dict[str, tuple[str, bool]] = {}

    for tx in transaction_list:
        asset_type = _asset_type_value(tx.asset_type)
        ticker = normalize_b3_equity_ticker(str(tx.ticker).strip().upper(), asset_type)
        is_usd = (
            str(getattr(tx, "currency", "BRL") or "BRL").upper() == "USD"
            or asset_type in _USD_ASSET_TYPES
        )
        movements_by_ticker[ticker].append(
            _movement_from_transaction(tx, fx_rates_by_date=fx_rates_by_date)
        )
        metadata[ticker] = (asset_type, is_usd)

    incorporation_result = expand_incorporation_movements(
        movements_by_ticker=movements_by_ticker,
        metadata_by_ticker=metadata,
        actions_by_ticker=actions_by_ticker,
        target_date=target_date,
    )

    bonus_cash_rights = expand_component_bonus_movements(
        movements_by_ticker=movements_by_ticker,
        metadata_by_ticker=metadata,
        actions_by_ticker=actions_by_ticker,
        target_date=target_date,
    )

    projected: dict[str, tuple[PositionTimelineProjection, str, bool]] = {}
    for ticker, movements in movements_by_ticker.items():
        ticker_actions = tuple(
            action
            for action in actions_by_ticker.get(ticker, ())
            if action.component_bonus is None and action.incorporation_spec is None
        )
        result = project_position_timeline(
            movements=movements,
            actions=ticker_actions,
            through_date=target_date,
        )
        incorp_flows = incorporation_result.cash_flows_by_ticker.get(ticker, ())
        incorp_pending = incorporation_result.pending_fractions_by_ticker.get(ticker, ())
        if incorp_flows or incorp_pending:
            extra_incorp_pnl = sum(
                (flow.realized_pnl_brl for flow in incorp_flows), Decimal(0)
            )
            result = replace(
                result,
                realized_pnl=result.realized_pnl + extra_incorp_pnl,
                corporate_action_cash_flows=result.corporate_action_cash_flows + incorp_flows,
                pending_corporate_action_fractions=(
                    result.pending_corporate_action_fractions + incorp_pending
                ),
            )
        if ticker in bonus_cash_rights:
            ticker_rights = list(bonus_cash_rights[ticker])
            confirmed_flows: list[CanonicalCorporateActionCashFlow] = []
            extra_realized = Decimal(0)
            for comp_action in actions_by_ticker.get(ticker, ()):
                res = comp_action.fractional_resolution
                if (
                    comp_action.component_bonus is None
                    or res is None
                    or res.policy != FractionalResolutionPolicy.CASH_SETTLEMENT
                    or res.settlement_gross_amount_brl is None
                ):
                    continue
                matching = [
                    r for r in ticker_rights if r.source_event_id == comp_action.source_event_id
                ]
                frac_qty = sum((r.quantity for r in matching), Decimal(0))
                if frac_qty <= 0:
                    continue
                effective_cash_date = (
                    res.settlement_date or matching[0].settlement_date or comp_action.event_date
                )
                if effective_cash_date > target_date:
                    continue
                frac_cost = sum((r.attributed_cost_brl for r in matching), Decimal(0))
                gross = Decimal(str(res.settlement_gross_amount_brl))
                realized = gross - frac_cost
                extra_realized += realized
                confirmed_flows.append(
                    CanonicalCorporateActionCashFlow(
                        source_event_id=comp_action.source_event_id,
                        event_date=effective_cash_date,
                        fractional_quantity=frac_qty,
                        unit_settlement_price_brl=gross / frac_qty,
                        gross_amount_brl=gross,
                        cash_treatment=str(res.cash_treatment or "PORTFOLIO_USER_CONFIRMED_AUCTION"),
                        cost_basis_brl=frac_cost,
                        realized_pnl_brl=realized,
                    )
                )
                ticker_rights = [
                    replace(r, status="CONFIRMED")
                    if r.source_event_id == comp_action.source_event_id
                    else r
                    for r in ticker_rights
                ]
            result = replace(
                result,
                realized_pnl=result.realized_pnl + extra_realized,
                corporate_action_cash_flows=result.corporate_action_cash_flows + tuple(confirmed_flows),
                component_bonus_cash_rights=tuple(ticker_rights),
            )
        asset_type, is_usd = metadata[ticker]
        projected[ticker] = (result, asset_type, is_usd)

    return projected


def project_snapshot_positions(
    *,
    transactions: Iterable[Transaction],
    actions_by_ticker: Mapping[str, Sequence[NormalizedCorporateAction]],
    target_date: date,
    include_pending_fractions: bool = False,
    include_corporate_action_cash_flows: bool = False,
    fx_rates_by_date: Mapping[date, Decimal] | None = None,
) -> dict[str, tuple[PositionTimelineProjection, str, bool]]:
    """Projeta posições abertas e, opcionalmente, pendências ou fluxos liquidados."""

    projected = project_transaction_timelines(
        transactions=transactions,
        actions_by_ticker=actions_by_ticker,
        target_date=target_date,
        fx_rates_by_date=fx_rates_by_date,
    )
    return {
        ticker: item
        for ticker, item in projected.items()
        if item[0].quantity > 0
        or (
            include_pending_fractions
            and item[0].pending_corporate_action_fractions
        )
        or (
            include_corporate_action_cash_flows
            and (
                item[0].corporate_action_cash_flows
                or item[0].realized_pnl != 0
            )
        )
    }
