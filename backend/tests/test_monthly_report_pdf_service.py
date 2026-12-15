"""Testes unitarios do Relatorio Mensal Consolidado em PDF (Extrato Executivo)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.access_context import PortfolioAccessContext
from app.core.clock import FrozenClock
from app.services.canonical_dividend_entitlement import (
    DividendEntitlement,
    DividendEvent,
    EntitlementReason,
)
from app.services.canonical_dividend_entitlement_reader import (
    PortfolioDividendEntitlement,
)
from app.services.monthly_report_pdf_service import (
    READ_PORTFOLIO_MONTHLY_REPORT,
    build_monthly_report_data,
    render_monthly_report_pdf,
)


def _mock_scalar_list(items: list) -> MagicMock:
    res = MagicMock()
    res.scalars.return_value.all.return_value = items
    return res


def _mock_scalar_one(item) -> MagicMock:
    res = MagicMock()
    res.scalar_one_or_none.return_value = item
    return res


@pytest.mark.asyncio
async def test_build_and_render_monthly_report_pdf(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = FrozenClock(datetime(2026, 6, 30, 18, 0, tzinfo=timezone.utc))
    portfolio = SimpleNamespace(id=5, user_id=1, name="Carteira Principal")
    access_mock = AsyncMock(return_value=portfolio)
    monkeypatch.setattr(
        "app.services.monthly_report_pdf_service.get_accessible_portfolio",
        access_mock,
    )

    snap_jun = SimpleNamespace(
        snapshot_date=date(2026, 6, 30),
        market_value=Decimal("110000.00"),
        cost_basis=Decimal("100000.00"),
        unrealized_pnl=Decimal("10000.00"),
        realized_pnl=Decimal("2500.00"),
        net_external_flow=Decimal("1000.00"),
        daily_return_pct=Decimal("2.50"),
        has_partial_prices=False,
    )
    snap_may = SimpleNamespace(
        snapshot_date=date(2026, 5, 29),
        market_value=Decimal("100000.00"),
    )
    class_snap = SimpleNamespace(
        asset_type="ACAO",
        market_value=Decimal("110000.00"),
        cost_basis=Decimal("100000.00"),
        unrealized_pnl=Decimal("10000.00"),
    )

    db = AsyncMock()
    db.execute.side_effect = [
        _mock_scalar_list([snap_jun]),
        _mock_scalar_one(snap_may),
        _mock_scalar_list([class_snap]),
    ]

    monkeypatch.setattr(
        "app.services.monthly_report_pdf_service._macro_monthly",
        AsyncMock(side_effect=[{"2026-06": 0.92}, {"2026-06": 0.35}]),
    )
    monkeypatch.setattr(
        "app.services.monthly_report_pdf_service._ibov_monthly",
        AsyncMock(return_value={}),  # IBOV indisponivel -> deve ficar None
    )

    entitlement = PortfolioDividendEntitlement(
        ticker="ITUB4",
        asset_type="ACAO",
        event=DividendEvent(
            event_id=11,
            event_type="JCP",
            ex_date=date(2026, 6, 2),
            record_date=date(2026, 6, 1),
            payment_date=date(2026, 6, 15),
            value_per_unit=Decimal("1.00"),
            currency="BRL",
        ),
        entitlement=DividendEntitlement(
            event_id=11,
            reason=EntitlementReason.ELIGIBLE,
            entitlement_date=date(2026, 6, 1),
            eligible_quantity=Decimal("100"),
            gross_amount=Decimal("100.00"),
            withholding_tax=Decimal("15.00"),
            net_amount=Decimal("85.00"),
            currency="BRL",
        ),
        approved_on=None,
        gross_value_per_unit=Decimal("1.00"),
        factor=None,
        complete_factor=None,
        isin_code=None,
        asset_issued=None,
        related_to=None,
        remarks=None,
    )
    monkeypatch.setattr(
        "app.services.monthly_report_pdf_service.load_portfolio_dividend_entitlements",
        AsyncMock(return_value=[entitlement]),
    )

    fiscal_month = SimpleNamespace(
        mes="2026-06",
        total_vendas=Decimal("15000.00"),
        lucro_swing_trade=Decimal("1200.00"),
        lucro_day_trade=Decimal("0.00"),
        ir_devido_swing=Decimal("0.00"),
        ir_devido_day_trade=Decimal("0.00"),
        ir_retido_fonte=Decimal("0.75"),
        ir_a_recolher=Decimal("0.00"),
    )
    monkeypatch.setattr(
        "app.services.monthly_report_pdf_service.build_canonical_capital_gains",
        AsyncMock(return_value=SimpleNamespace(months=[fiscal_month])),
    )

    access = PortfolioAccessContext.for_user(
        user_id=1,
        portfolio_id=5,
        permissions=frozenset({READ_PORTFOLIO_MONTHLY_REPORT}),
    )
    data = await build_monthly_report_data(
        db, access, year=2026, month=6, clock=clock
    )

    assert (
        access_mock.await_args.kwargs["required_permission"]
        == READ_PORTFOLIO_MONTHLY_REPORT
    )
    assert data["patrimony"]["market_value"] == 110000.0
    assert data["patrimony"]["delta_brl"] == 10000.0
    assert data["patrimony"]["delta_pct"] == 10.0
    assert data["patrimony"]["twr_month_pct"] == 2.5
    assert data["benchmarks"]["cdi_pct"] == 0.92
    assert data["benchmarks"]["ibov_pct"] is None
    assert data["dividends"]["total_net"] == 85.0
    assert data["dividends"]["total_tax"] == 15.0
    assert data["fiscal"]["total_vendas"] == 15000.0

    pdf_bytes = render_monthly_report_pdf(data)
    assert pdf_bytes.startswith(b"%PDF-1.")
    assert len(pdf_bytes) > 1500
