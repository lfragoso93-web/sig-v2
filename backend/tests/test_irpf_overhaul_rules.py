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
