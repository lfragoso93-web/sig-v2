"""Testes unitarios do Calendario de Proventos e Previsao de Renda Passiva 12m."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.access_context import PortfolioAccessContext
from app.core.clock import FrozenClock
from app.models.dividend_enums import DividendStatus, DividendType
from app.services.canonical_dividend_entitlement import (
    DividendEntitlement,
    DividendEvent,
    EntitlementReason,
)
from app.services.canonical_dividend_entitlement_reader import (
    PortfolioDividendEntitlement,
)
from app.services.proventos_forecast_service import get_calendar_and_forecast
from app.services.proventos_service import READ_PORTFOLIO_PROVENTOS


def _make_entitlement(
    *,
    event_id: int,
    ticker: str,
    asset_type: str,
    event_type: str,
    record_date: date | None,
    ex_date: date,
    payment_date: date | None,
    quantity: Decimal,
    value_per_unit: Decimal,
    gross_amount: Decimal,
    net_amount: Decimal,
) -> PortfolioDividendEntitlement:
    return PortfolioDividendEntitlement(
        ticker=ticker,
        asset_type=asset_type,
        event=DividendEvent(
            event_id=event_id,
            event_type=event_type,
            ex_date=ex_date,
            record_date=record_date,
            payment_date=payment_date,
            value_per_unit=value_per_unit,
            currency="BRL",
        ),
        entitlement=DividendEntitlement(
            event_id=event_id,
            reason=EntitlementReason.ELIGIBLE,
            entitlement_date=record_date or ex_date,
            eligible_quantity=quantity,
            gross_amount=gross_amount,
            withholding_tax=gross_amount - net_amount,
            net_amount=net_amount,
            currency="BRL",
        ),
        approved_on=None,
        gross_value_per_unit=value_per_unit,
        factor=None,
        complete_factor=None,
        isin_code=None,
        asset_issued=None,
        related_to=None,
        remarks=None,
    )


@pytest.mark.asyncio
async def test_calendar_and_forecast_combines_confirmed_and_projected_without_double_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = FrozenClock(datetime(2026, 6, 10, 12, 0, tzinfo=timezone.utc))

    portfolio = SimpleNamespace(id=10, user_id=1)
    access_mock = AsyncMock(return_value=portfolio)
    monkeypatch.setattr(
        "app.services.proventos_forecast_service.get_accessible_portfolio",
        access_mock,
    )

    # Um evento ja pago (nao deve entrar no calendario) e um confirmado em Jun/2026
    entitlements = [
        _make_entitlement(
            event_id=1,
            ticker="MXRF11",
            asset_type="FII",
            event_type="RENDIMENTO",
            record_date=date(2026, 5, 29),
            ex_date=date(2026, 6, 1),
            payment_date=date(2026, 6, 5),  # ja pago (<= today)
            quantity=Decimal("100"),
            value_per_unit=Decimal("0.10"),
            gross_amount=Decimal("10.00"),
            net_amount=Decimal("10.00"),
        ),
        _make_entitlement(
            event_id=2,
            ticker="MXRF11",
            asset_type="FII",
            event_type="RENDIMENTO",
            record_date=date(2026, 6, 12),
            ex_date=date(2026, 6, 15),
            payment_date=date(2026, 6, 20),  # futuro confirmado em Jun/2026
            quantity=Decimal("100"),
            value_per_unit=Decimal("0.12"),
            gross_amount=Decimal("12.00"),
            net_amount=Decimal("12.00"),
        ),
    ]
    monkeypatch.setattr(
        "app.services.proventos_forecast_service.load_portfolio_dividend_entitlements",
        AsyncMock(return_value=entitlements),
    )

    # Posicoes abertas: MXRF11 (100 cotas) e BBAS3 (50 acoes)
    open_positions = {
        "MXRF11": (SimpleNamespace(quantity=Decimal("100")), "FII", None),
        "BBAS3": (SimpleNamespace(quantity=Decimal("50")), "ACAO", None),
    }
    monkeypatch.setattr(
        "app.services.proventos_forecast_service.load_open_positions_as_of",
        AsyncMock(return_value=open_positions),
    )
    monkeypatch.setattr(
        "app.services.proventos_forecast_service.load_global_corporate_actions_by_ticker",
        AsyncMock(return_value={}),
    )

    # Historico 12m em asset_dividends:
    # - MXRF11 pagou R$ 0.10 em Jun e R$ 0.10 em Jul
    # - BBAS3 pagou R$ 1.00 de JCP em Jun (liquido R$ 0.85/acao * 50 = R$ 42.50)
    db_rows = [
        SimpleNamespace(
            ticker="MXRF11",
            asset_type="FII",
            currency="BRL",
            dividend_type=DividendType.RENDIMENTO,
            ex_date=date(2025, 6, 15),
            payment_date=date(2025, 6, 25),
            value_per_unit=Decimal("0.10"),
        ),
        SimpleNamespace(
            ticker="MXRF11",
            asset_type="FII",
            currency="BRL",
            dividend_type=DividendType.RENDIMENTO,
            ex_date=date(2025, 7, 15),
            payment_date=date(2025, 7, 25),
            value_per_unit=Decimal("0.10"),
        ),
        SimpleNamespace(
            ticker="BBAS3",
            asset_type="ACAO",
            currency="BRL",
            dividend_type=DividendType.JCP,
            ex_date=date(2025, 6, 12),
            payment_date=date(2025, 6, 28),
            value_per_unit=Decimal("1.00"),
        ),
    ]
    db = AsyncMock()
    db_result = MagicMock()
    db_result.all.return_value = db_rows
    db.execute.return_value = db_result

    access = PortfolioAccessContext.for_user(
        user_id=1,
        portfolio_id=10,
        permissions=frozenset({READ_PORTFOLIO_PROVENTOS}),
    )

    data = await get_calendar_and_forecast(
        db, access, months_ahead=12, clock=clock
    )
    assert (
        access_mock.await_args.kwargs["required_permission"]
        == READ_PORTFOLIO_PROVENTOS
    )

    # Calendario: apenas o evento futuro confirmado de MXRF11
    assert len(data["upcoming_events"]) == 1
    assert data["upcoming_events"][0]["ticker"] == "MXRF11"
    assert data["upcoming_events"][0]["status"] == DividendStatus.A_RECEBER
    assert data["confirmed_upcoming_total"] == 12.0
    assert data["next_payment_date"] == date(2026, 6, 20)
    assert data["next_payment_total"] == 12.0

    # Grade mensal: 12 meses a partir de Jun/2026
    assert len(data["forecast_months"]) == 12
    jun = data["forecast_months"][0]
    assert jun["year"] == 2026 and jun["month"] == 6
    # MXRF11 ja esta confirmado em Jun (12.00) -> NAO soma projecao de 10.00!
    # BBAS3 nao tem confirmado em Jun -> projeta 50 * 0.85 = 42.50
    assert jun["confirmed_net"] == 12.0
    assert jun["projected_net"] == 42.5
    assert jun["total_estimated_net"] == 54.5
    assert jun["confirmed_events_count"] == 1

    jul = data["forecast_months"][1]
    assert jul["year"] == 2026 and jul["month"] == 7
    assert jul["confirmed_net"] == 0.0
    assert jul["projected_net"] == 10.0  # MXRF11 100 * 0.10
    assert jul["total_estimated_net"] == 10.0

    # Total 12m = 54.5 (Jun) + 10.0 (Jul) = 64.5
    assert data["projected_12m_total"] == 64.5
    assert data["covered_positions_count"] == 2
    assert data["total_eligible_positions_count"] == 2
    assert data["by_asset"][0]["ticker"] == "BBAS3"
    assert data["by_asset"][0]["projected_annual_net"] == 42.5
    assert data["by_asset"][1]["ticker"] == "MXRF11"
    # MXRF11 reconciliado: 12.0 confirmado em Jun + 10.0 projetado em Jul = 22.0
    assert data["by_asset"][1]["projected_annual_net"] == 22.0


@pytest.mark.asyncio
async def test_forecast_normalizes_pre_split_dividend_per_unit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services.corporate_action_engine import (
        CorporateActionKind,
        NormalizedCorporateAction,
    )

    clock = FrozenClock(datetime(2026, 6, 10, 12, 0, tzinfo=timezone.utc))
    monkeypatch.setattr(
        "app.services.proventos_forecast_service.get_accessible_portfolio",
        AsyncMock(return_value=SimpleNamespace(id=10, user_id=1)),
    )
    monkeypatch.setattr(
        "app.services.proventos_forecast_service.load_portfolio_dividend_entitlements",
        AsyncMock(return_value=[]),
    )
    # Posicao atual ja ajustada apos desdobramento 10:1 -> 1.000 cotas
    monkeypatch.setattr(
        "app.services.proventos_forecast_service.load_open_positions_as_of",
        AsyncMock(
            return_value={
                "HGLG11": (SimpleNamespace(quantity=Decimal("1000")), "FII", None),
            }
        ),
    )
    split_action = NormalizedCorporateAction(
        source="canonical",
        source_event_id="split-1",
        ticker="HGLG11",
        event_date=date(2026, 1, 10),
        kind=CorporateActionKind.SPLIT,
        quantity_factor=Decimal("10"),
        raw_payload={},
    )
    monkeypatch.setattr(
        "app.services.proventos_forecast_service.load_global_corporate_actions_by_ticker",
        AsyncMock(return_value={"HGLG11": [split_action]}),
    )

    # Provento pre-split (2025-07): R$ 1,00/cota antiga -> R$ 0,10/cota atual * 1000 = R$ 100
    db_rows = [
        SimpleNamespace(
            ticker="HGLG11",
            asset_type="FII",
            currency="BRL",
            dividend_type=DividendType.RENDIMENTO,
            ex_date=date(2025, 7, 1),
            payment_date=date(2025, 7, 15),
            value_per_unit=Decimal("1.00"),
        )
    ]
    db = AsyncMock()
    db_result = MagicMock()
    db_result.all.return_value = db_rows
    db.execute.return_value = db_result

    access = PortfolioAccessContext.for_user(
        user_id=1,
        portfolio_id=10,
        permissions=frozenset({READ_PORTFOLIO_PROVENTOS}),
    )
    data = await get_calendar_and_forecast(db, access, months_ahead=12, clock=clock)
    assert data["projected_12m_total"] == 100.0
    assert data["by_asset"][0]["trailing_12m_net_per_unit"] == 0.1
    assert data["by_asset"][0]["projected_annual_net"] == 100.0
