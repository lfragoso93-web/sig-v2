"""Regras fiscais da reestruturação IRPF (códigos RFB, isenções e regimes)."""

from decimal import Decimal

from app.services.irpf_annual_assessment_contract_mapper import compute_darf_due_date
from app.services.irpf_bens_direitos_service import resolve_rfb_classification
from app.services.irpf_canonical_capital_gains_service import (
    is_fixed_income_tax_exempt,
)
from app.services.irpf_common_loss_carryforward import compensate_common_losses
from app.services.irpf_monthly_common_assessment import FiscalMonthlyAssessment
from app.services.irpf_tax_policy import TaxAssessmentGroup


def _stocks(month: str, pnl: str, exempt: bool) -> FiscalMonthlyAssessment:
    value = Decimal(pnl)
    return FiscalMonthlyAssessment(
        competence_month=month,
        group=TaxAssessmentGroup.STOCKS,
        gross_proceeds_brl=Decimal(10000),
        realized_pnl_brl=value,
        exemption_limit_brl=Decimal(20000),
        exemption_applied=exempt,
        taxable_base_brl=Decimal(0),
        tax_rate=Decimal("0.15"),
        tax_due_brl=Decimal(0),
    )


def test_loss_in_exempt_month_still_accumulates() -> None:
    results = compensate_common_losses(
        [_stocks("2024-01", "-500", True), _stocks("2024-02", "2000", False)]
    )
    assert results[0].closing_loss_carryforward_brl == Decimal(500)
    assert results[1].loss_used_brl == Decimal(500)
    assert results[1].taxable_base_brl == Decimal(1500)


def test_rfb_codes_follow_current_table() -> None:
    assert resolve_rfb_classification("ACAO")[0:3:2] == ("03", "01")
    assert resolve_rfb_classification("BDR")[0:3:2] == ("04", "04")
    assert resolve_rfb_classification("FII")[0:3:2] == ("07", "03")
    assert resolve_rfb_classification("ETF_NACIONAL")[0:3:2] == ("07", "09")
    assert resolve_rfb_classification("TESOURO_DIRETO")[0:3:2] == ("04", "02")
    assert resolve_rfb_classification("RENDA_FIXA", is_tax_exempt_rf=True)[0:3:2] == ("04", "03")
    assert resolve_rfb_classification("CRIPTO", ticker="BTC")[0:3:2] == ("08", "01")
    assert resolve_rfb_classification("CRIPTO", ticker="USDT")[0:3:2] == ("08", "03")
    assert resolve_rfb_classification("CRIPTO", ticker="ETH")[0:3:2] == ("08", "02")


def test_fixed_income_exemption_detection() -> None:
    assert is_fixed_income_tax_exempt(ticker="X", product_type="LCI")
    assert is_fixed_income_tax_exempt(ticker="LCA BANCO X 2027")
    assert not is_fixed_income_tax_exempt(ticker="CDB BANCO X", product_type="CDB")
    assert not is_fixed_income_tax_exempt(ticker="LCI", tax_exempt_flag=False)


def test_darf_due_date_is_last_business_day_of_next_month() -> None:
    assert compute_darf_due_date("2024-01") == "2024-02-29"
    assert compute_darf_due_date("2024-08") == "2024-09-30"
    assert compute_darf_due_date("2024-11") == "2024-12-31"
    assert compute_darf_due_date("2025-04") == "2025-05-30"


def test_fixed_income_partial_redemption_and_metadata_fallback() -> None:
    import asyncio
    from datetime import date
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock, patch

    from app.services.irpf_canonical_capital_gains_service import (
        load_fixed_income_and_treasury_redemptions,
    )

    tx_buy = SimpleNamespace(
        id=1,
        ticker="CDB INTER",
        asset_type="RENDA_FIXA",
        operation="buy",
        quantity=Decimal("2"),
        price=Decimal("1000"),
        fees=Decimal("0"),
        date=date(2024, 1, 10),
        notes="CDI 110% VENCIMENTO 2027-01-10",
        fixed_income_contract_id=None,
    )
    tx_sell = SimpleNamespace(
        id=2,
        ticker="CDB INTER",
        asset_type="RENDA_FIXA",
        operation="sell",
        quantity=Decimal("1"),
        price=Decimal("1100"),
        fees=Decimal("0"),
        date=date(2024, 6, 15),
        notes=None,  # sem metadados estruturados — deve casar pelo nome
        fixed_income_contract_id=None,
    )

    db = AsyncMock()
    tx_result = MagicMock()
    tx_result.scalars.return_value.all.return_value = [tx_buy, tx_sell]
    db.execute.return_value = tx_result

    with (
        patch(
            "app.services.irpf_canonical_capital_gains_service.load_realized_disposals",
            new=AsyncMock(return_value=()),
        ),
        patch(
            "app.services.irpf_canonical_capital_gains_service._load_contracts_map",
            new=AsyncMock(return_value={}),
        ),
    ):
        isenta, exclusiva = asyncio.run(
            load_fixed_income_and_treasury_redemptions(db, portfolio_id=1, year=2024)
        )

    assert isenta == []
    assert len(exclusiva) == 1
    assert exclusiva[0].custo_principal_brl == 1000.0
    assert exclusiva[0].rendimento_brl == 100.0
    assert exclusiva[0].precisa_darf is False
    assert exclusiva[0].codigo_ficha_irpf == "06"


def test_foreign_disposal_regime_gated_by_year() -> None:
    import asyncio
    from datetime import date
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock, patch

    from app.services.irpf_canonical_capital_gains_service import (
        build_canonical_capital_gains,
    )
    from app.services.position_timeline_projection import CanonicalRealizedDisposal

    disposal_2023 = CanonicalRealizedDisposal(
        transaction_id=10,
        ticker="AAPL",
        asset_type="STOCK",
        disposal_date=date(2023, 5, 10),
        quantity_requested=Decimal("10"),
        quantity_disposed=Decimal("10"),
        unit_proceeds_brl=Decimal("500"),
        gross_proceeds_brl=Decimal("5000"),
        cost_basis_brl=Decimal("4000"),
        fees_brl=Decimal("0"),
        realized_pnl_brl=Decimal("1000"),
        currency="USD",
        gross_proceeds_original_currency=Decimal("1000"),
        applied_event_ids=(),
    )

    empty_assessment = SimpleNamespace(
        portfolio_id=1,
        year=2023,
        swing=SimpleNamespace(monthly=(), closing_loss_carryforward_by_group={}),
        common_withholding_monthly=(),
        day_trade_monthly=(),
        day_trade_withholding_monthly=(),
        minimum_payment_monthly=(),
        total_tax_due_brl=Decimal("0.00"),
        total_net_tax_due_brl=Decimal("0.00"),
        total_payment_due_brl=Decimal("0.00"),
        closing_accumulated_tax_brl=Decimal("0.00"),
        closing_common_withholding_balance_brl=Decimal("0.00"),
        closing_day_trade_withholding_balance_brl=Decimal("0.00"),
        closing_day_trade_loss_carryforward_brl=Decimal("0.00"),
    )

    db = AsyncMock()
    tx_result = MagicMock()
    tx_result.scalars.return_value.all.return_value = []
    db.execute.return_value = tx_result

    with patch(
        "app.services.irpf_canonical_capital_gains_service.load_realized_disposals",
        new=AsyncMock(return_value=(disposal_2023,)),
    ):
        bundle = asyncio.run(
            build_canonical_capital_gains(
                db, 1, 2023, integrated_assessment=empty_assessment
            )
        )

    assert bundle.exterior.imposto_estimado_daa == 0.0
    assert bundle.exterior.precisa_darf_mensal is True
    assert "anterior à Lei 14.754/2023" in bundle.exterior.regime
