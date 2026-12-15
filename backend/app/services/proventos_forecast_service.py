"""Calendario de proximos proventos e previsao de renda passiva (12 meses).

Projecao 100% DB-first baseada em:
1. Direitos canonicos ja declarados (``load_portfolio_dividend_entitlements``)
   para eventos confirmados ``A_RECEBER`` (Data Com / Data Ex / Pagamento).
2. Posicoes abertas atuais (``load_open_positions_as_of``) multiplicadas pelo
   historico liquido por cota dos ultimos 12 meses persistido em ``asset_dividends``
   (sem chamadas a provedores externos e sem duplicar eventos ja confirmados).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from dateutil.relativedelta import relativedelta
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access_context import PortfolioAccessContext
from app.core.clock import SYSTEM_CLOCK, Clock
from app.models.asset import Asset
from app.models.asset_dividend import AssetDividend
from app.models.dividend_enums import DividendStatus, DividendType
from app.repositories.portfolio_access_repository import get_accessible_portfolio
from app.services.canonical_dividend_entitlement import (
    CASH_EVENT_TYPES,
    JCP_NET_FACTOR,
    EntitlementReason,
)
from app.services.canonical_dividend_entitlement_reader import (
    load_portfolio_dividend_entitlements,
    normalize_asset_type,
)
from app.services.corporate_action_engine import NormalizedCorporateAction
from app.services.corporate_action_position_reader import (
    load_global_corporate_actions_by_ticker,
)
from app.services.historical_position_projection_reader import load_open_positions_as_of
from app.services.proventos_service import READ_PORTFOLIO_PROVENTOS

_MONEY_STEP = Decimal("0.01")
_BRL_ELIGIBLE_TYPES = frozenset(
    {"ACAO", "FII", "ETF_NACIONAL", "BDR", "FIAGRO", "FI_INFRA"}
)
_MONTH_ABBR_PT = (
    "",
    "Jan",
    "Fev",
    "Mar",
    "Abr",
    "Mai",
    "Jun",
    "Jul",
    "Ago",
    "Set",
    "Out",
    "Nov",
    "Dez",
)


def _round_money(value: Decimal) -> float:
    return float(value.quantize(_MONEY_STEP, rounding=ROUND_HALF_UP))


def _enum_text(value: object) -> str:
    return str(getattr(value, "value", value)).upper()


def _net_unit_value(value_per_unit: Decimal, dividend_type_str: str) -> Decimal:
    if dividend_type_str == DividendType.JCP.value:
        return value_per_unit * JCP_NET_FACTOR
    return value_per_unit


def _cumulative_quantity_factor_after(
    actions: list[NormalizedCorporateAction],
    reference_ex_date: date,
    through_date: date,
) -> Decimal:
    """Retorna o fator acumulado de eventos corporativos apos ``reference_ex_date``."""
    factor = Decimal(1)
    for action in actions:
        if (
            action.automatically_affects_quantity
            and action.quantity_factor > 0
            and reference_ex_date < action.event_date <= through_date
        ):
            factor *= action.quantity_factor
    return factor


async def get_calendar_and_forecast(
    db: AsyncSession,
    access: PortfolioAccessContext,
    *,
    months_ahead: int = 12,
    asset_type: str | None = None,
    clock: Clock = SYSTEM_CLOCK,
) -> dict:
    """Retorna calendario de proximos proventos confirmados e previsao mensal."""
    portfolio = await get_accessible_portfolio(
        db,
        access,
        required_permission=READ_PORTFOLIO_PROVENTOS,
    )
    today = clock.today()
    normalized_filter = normalize_asset_type(asset_type) if asset_type else None

    # 1. Eventos confirmados (A_RECEBER) derivados do motor canonico de proventos
    entitlements = await load_portfolio_dividend_entitlements(db, portfolio.id)
    upcoming_events: list[dict] = []
    confirmed_by_ym: dict[tuple[int, int], Decimal] = defaultdict(lambda: Decimal(0))
    confirmed_by_ym_ticker: dict[tuple[int, int], dict[str, Decimal]] = defaultdict(
        lambda: defaultdict(lambda: Decimal(0))
    )
    confirmed_count_by_ym: dict[tuple[int, int], int] = defaultdict(int)
    confirmed_tickers_by_ym: dict[tuple[int, int], set[str]] = defaultdict(set)
    paid_current_month_tickers: set[str] = set()
    confirmed_by_ticker: dict[str, Decimal] = defaultdict(lambda: Decimal(0))

    for item in entitlements:
        if (
            normalized_filter is not None
            and normalize_asset_type(item.asset_type) != normalized_filter
        ):
            continue

        payment_date = item.event.payment_date
        if (
            item.entitlement.reason is EntitlementReason.NO_POSITION
            and payment_date is not None
            and payment_date > today
            and _enum_text(item.event.event_type) in CASH_EVENT_TYPES
        ):
            confirmed_tickers_by_ym[(payment_date.year, payment_date.month)].add(
                item.ticker.upper()
            )
            continue

        if item.entitlement.reason is not EntitlementReason.ELIGIBLE:
            continue
        if item.entitlement.currency != "BRL" or item.entitlement.net_amount <= 0:
            continue

        if (
            payment_date is not None
            and payment_date <= today
            and payment_date.year == today.year
            and payment_date.month == today.month
        ):
            paid_current_month_tickers.add(item.ticker.upper())
            continue

        is_upcoming = payment_date is None or payment_date > today
        if not is_upcoming:
            continue

        ticker_up = item.ticker.upper()
        net_amount = Decimal(item.entitlement.net_amount)
        gross_amount = Decimal(item.entitlement.gross_amount)
        upcoming_events.append(
            {
                "id": item.event.event_id,
                "ticker": ticker_up,
                "asset_type": item.asset_type,
                "dividend_type": _enum_text(item.event.event_type),
                "status": DividendStatus.A_RECEBER,
                "record_date": item.event.record_date,
                "ex_date": item.event.ex_date,
                "payment_date": payment_date,
                "quantity": float(item.entitlement.eligible_quantity),
                "value_per_unit": float(item.event.value_per_unit),
                "gross_value": _round_money(gross_amount),
                "net_value": _round_money(net_amount),
            }
        )
        confirmed_by_ticker[ticker_up] += net_amount

        if payment_date is not None:
            ym = (payment_date.year, payment_date.month)
            confirmed_by_ym[ym] += net_amount
            confirmed_by_ym_ticker[ym][ticker_up] += net_amount
            confirmed_count_by_ym[ym] += 1
            confirmed_tickers_by_ym[ym].add(ticker_up)

    upcoming_events.sort(
        key=lambda ev: (
            ev["payment_date"] or ev["ex_date"],
            ev["ex_date"],
            ev["ticker"],
        )
    )

    confirmed_upcoming_total = sum(
        (Decimal(str(ev["net_value"])) for ev in upcoming_events), Decimal(0)
    )
    dated_upcoming = [ev for ev in upcoming_events if ev["payment_date"] is not None]
    next_payment_date: date | None = (
        dated_upcoming[0]["payment_date"] if dated_upcoming else None
    )
    next_payment_total = (
        sum(
            (
                Decimal(str(ev["net_value"]))
                for ev in dated_upcoming
                if ev["payment_date"] == next_payment_date
            ),
            Decimal(0),
        )
        if next_payment_date is not None
        else Decimal(0)
    )

    # 2. Posicoes abertas atuais e historico de proventos dos ultimos 12 meses
    open_positions = await load_open_positions_as_of(db, portfolio.id, today)
    eligible_tickers: dict[str, tuple[Decimal, str]] = {}
    for ticker, (projection, tx_asset_type, _last_tx) in open_positions.items():
        norm_type = normalize_asset_type(tx_asset_type)
        if norm_type not in _BRL_ELIGIBLE_TYPES:
            continue
        if normalized_filter is not None and norm_type != normalized_filter:
            continue
        if projection.quantity > 0:
            eligible_tickers[ticker.upper()] = (Decimal(projection.quantity), norm_type)

    trailing_start = today - relativedelta(months=12)
    # ticker -> calendar_month (1..12) -> net value per unit paid in trailing 12m
    per_unit_by_ticker_month: dict[str, dict[int, Decimal]] = defaultdict(
        lambda: defaultdict(lambda: Decimal(0))
    )
    asset_type_by_ticker: dict[str, str] = {}

    if eligible_tickers:
        ticker_keys = list(eligible_tickers.keys())
        actions_by_ticker = await load_global_corporate_actions_by_ticker(
            db, ticker_keys
        )
        stmt = (
            select(
                Asset.ticker,
                Asset.asset_type,
                Asset.currency,
                AssetDividend.dividend_type,
                AssetDividend.ex_date,
                AssetDividend.payment_date,
                AssetDividend.value_per_unit,
            )
            .join(Asset, Asset.id == AssetDividend.asset_id)
            .where(Asset.ticker.in_(ticker_keys))
            .where(AssetDividend.payment_date.is_not(None))
            .where(AssetDividend.payment_date >= trailing_start)
            .where(AssetDividend.payment_date <= today)
        )
        rows = (await db.execute(stmt)).all()
        for row in rows:
            currency = (row.currency or "BRL").upper()
            if currency != "BRL":
                continue
            div_type_str = _enum_text(row.dividend_type)
            if div_type_str not in CASH_EVENT_TYPES:
                continue
            val = Decimal(row.value_per_unit or 0)
            if val <= 0 or row.payment_date is None or row.payment_date > today:
                continue
            ticker_up = row.ticker.upper()
            net_unit = _net_unit_value(val, div_type_str)
            corp_factor = _cumulative_quantity_factor_after(
                actions_by_ticker.get(ticker_up, []),
                row.ex_date,
                today,
            )
            adjusted_net_unit = net_unit / corp_factor
            per_unit_by_ticker_month[ticker_up][row.payment_date.month] += (
                adjusted_net_unit
            )
            if row.asset_type:
                asset_type_by_ticker[ticker_up] = _enum_text(row.asset_type)

    # 3. Grade mensal para os proximos `months_ahead` meses (mes atual inclusive)
    month_cursor = date(today.year, today.month, 1)
    forecast_months: list[dict] = []
    total_estimated_sum = Decimal(0)
    reconciled_by_ticker: dict[str, Decimal] = defaultdict(lambda: Decimal(0))

    for offset in range(months_ahead):
        target_month_date = month_cursor + relativedelta(months=offset)
        ym = (target_month_date.year, target_month_date.month)
        confirmed_net = confirmed_by_ym.get(ym, Decimal(0))
        confirmed_tickers = confirmed_tickers_by_ym.get(ym, set())
        for ticker_up, amt in confirmed_by_ym_ticker.get(ym, {}).items():
            reconciled_by_ticker[ticker_up] += amt

        projected_net = Decimal(0)
        is_current_month = offset == 0
        for ticker_up, (qty, _norm_type) in eligible_tickers.items():
            if ticker_up in confirmed_tickers:
                continue
            if is_current_month and ticker_up in paid_current_month_tickers:
                continue
            unit_in_month = per_unit_by_ticker_month.get(ticker_up, {}).get(
                target_month_date.month, Decimal(0)
            )
            if unit_in_month > 0:
                ticker_projected = qty * unit_in_month
                projected_net += ticker_projected
                reconciled_by_ticker[ticker_up] += ticker_projected

        month_total = confirmed_net + projected_net
        total_estimated_sum += month_total
        forecast_months.append(
            {
                "year": target_month_date.year,
                "month": target_month_date.month,
                "label": f"{_MONTH_ABBR_PT[target_month_date.month]}/{str(target_month_date.year)[-2:]}",
                "confirmed_net": _round_money(confirmed_net),
                "projected_net": _round_money(projected_net),
                "total_estimated_net": _round_money(month_total),
                "confirmed_events_count": confirmed_count_by_ym.get(ym, 0),
            }
        )

    # 4. Ranking de ativos pagadores projetados reconciliado com a grade mensal
    by_asset: list[dict] = []
    covered_positions_count = 0
    months_divisor = Decimal(months_ahead) if months_ahead > 0 else Decimal(12)
    for ticker_up, (qty, norm_type) in eligible_tickers.items():
        month_map = per_unit_by_ticker_month.get(ticker_up, {})
        trailing_per_unit = sum(month_map.values(), Decimal(0))
        confirmed_ticker_net = confirmed_by_ticker.get(ticker_up, Decimal(0))
        if trailing_per_unit > 0:
            covered_positions_count += 1

        reconciled_total = reconciled_by_ticker.get(ticker_up, Decimal(0))
        if reconciled_total <= 0 and confirmed_ticker_net <= 0:
            continue

        projected_annual = (
            reconciled_total if reconciled_total > 0 else confirmed_ticker_net
        )
        by_asset.append(
            {
                "ticker": ticker_up,
                "asset_type": asset_type_by_ticker.get(ticker_up, norm_type),
                "current_quantity": float(qty),
                "trailing_12m_net_per_unit": round(float(trailing_per_unit), 4),
                "projected_annual_net": _round_money(projected_annual),
                "projected_monthly_avg": _round_money(projected_annual / months_divisor),
                "confirmed_upcoming_net": _round_money(confirmed_ticker_net),
                "payment_months": sorted(month_map.keys()),
            }
        )

    by_asset.sort(key=lambda item: item["projected_annual_net"], reverse=True)

    projected_12m_total = _round_money(total_estimated_sum)
    projected_monthly_avg = (
        _round_money(total_estimated_sum / Decimal(months_ahead))
        if months_ahead > 0
        else 0.0
    )

    return {
        "reference_date": today,
        "months_ahead": months_ahead,
        "confirmed_upcoming_total": _round_money(confirmed_upcoming_total),
        "next_payment_date": next_payment_date,
        "next_payment_total": _round_money(next_payment_total),
        "projected_12m_total": projected_12m_total,
        "projected_monthly_avg": projected_monthly_avg,
        "covered_positions_count": covered_positions_count,
        "total_eligible_positions_count": len(eligible_tickers),
        "methodology_note": (
            "Projeção baseada nas posições abertas atuais multiplicadas pelo "
            "histórico líquido por cota dos últimos 12 meses (JCP com 15% de IR), "
            "combinada com eventos já confirmados sem dupla contagem."
        ),
        "upcoming_events": upcoming_events,
        "forecast_months": forecast_months,
        "by_asset": by_asset,
    }
