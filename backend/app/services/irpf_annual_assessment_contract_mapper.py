"""Mapper puro da apuração anual integrada para o contrato versionado v1."""

from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from app.services.irpf_annual_assessment_contract import (
    IRPF_ANNUAL_ASSESSMENT_SCHEMA_VERSION,
    IrpfAnnualAssessmentContract,
    IrpfMonthlyAssessmentContract,
)
from app.services.irpf_annual_integrated_assessment_service import (
    FiscalAnnualIntegratedAssessment,
)

# Feriados nacionais fixos no Brasil (MM-DD) para estimativa do último dia útil
# do mês seguinte ao da apuração (vencimento padrão do DARF 6015).
_FIXED_BR_HOLIDAYS = frozenset(
    {
        (1, 1),    # Confraternização Universal
        (4, 21),   # Tiradentes
        (5, 1),    # Dia do Trabalho
        (9, 7),    # Independência do Brasil
        (10, 12),  # Nossa Senhora Aparecida
        (11, 2),   # Finados
        (11, 15),  # Proclamação da República
        (11, 20),  # Consciência Negra
        (12, 25),  # Natal
    }
)


def compute_darf_due_date(competence_month: str) -> str | None:
    """Retorna o último dia útil (seg-sex, exceto feriados fixos) do mês seguinte."""
    try:
        year_str, month_str = competence_month.split("-")
        year = int(year_str)
        month = int(month_str)
        next_year = year + 1 if month == 12 else year
        next_month = 1 if month == 12 else month + 1
        last_day = calendar.monthrange(next_year, next_month)[1]
        candidate = date(next_year, next_month, last_day)
        while candidate.weekday() >= 5 or (candidate.month, candidate.day) in _FIXED_BR_HOLIDAYS:
            candidate -= timedelta(days=1)
        return candidate.isoformat()
    except (ValueError, TypeError):
        return None


def _resolve_month_status(
    *,
    payment_due: Decimal,
    closing_accumulated: Decimal,
    exempt_profit: Decimal,
    loss_used: Decimal,
    has_loss: bool,
    total_net_tax: Decimal,
) -> str:
    if payment_due > 0:
        return "darf_devida"
    if closing_accumulated > 0 and total_net_tax > 0:
        return "acumulado_minimo"
    if closing_accumulated > 0:
        return "acumulado_minimo"
    if exempt_profit > 0:
        return "isento"
    if loss_used > 0:
        return "compensado"
    if has_loss:
        return "prejuizo"
    return "sem_imposto"


def build_irpf_annual_assessment_contract(
    assessment: FiscalAnnualIntegratedAssessment,
) -> IrpfAnnualAssessmentContract:
    """Projeta a apuração operacional no contrato interno estável v1."""

    swing_gross: dict[str, Decimal] = defaultdict(Decimal)
    swing_withholding: dict[str, Decimal] = defaultdict(Decimal)
    swing_net: dict[str, Decimal] = defaultdict(Decimal)
    swing_exempt_profit: dict[str, Decimal] = defaultdict(Decimal)
    swing_loss_used: dict[str, Decimal] = defaultdict(Decimal)
    swing_has_loss: dict[str, bool] = defaultdict(bool)
    day_trade_gross: dict[str, Decimal] = defaultdict(Decimal)
    day_trade_withholding: dict[str, Decimal] = defaultdict(Decimal)
    day_trade_net: dict[str, Decimal] = defaultdict(Decimal)
    day_trade_loss_used: dict[str, Decimal] = defaultdict(Decimal)
    day_trade_has_loss: dict[str, bool] = defaultdict(bool)
    payment_due: dict[str, Decimal] = defaultdict(Decimal)
    closing_accumulated: dict[str, Decimal] = defaultdict(Decimal)

    for item in assessment.swing.monthly:
        month = item.competence_month
        swing_gross[month] += item.tax_due_brl
        realized = getattr(item, "realized_pnl_brl", Decimal(0))
        if getattr(item, "exemption_applied", False) and realized > 0:
            swing_exempt_profit[month] += realized
        swing_loss_used[month] += getattr(item, "loss_used_brl", Decimal(0))
        if realized < 0:
            swing_has_loss[month] = True
    for item in assessment.common_withholding_monthly:
        swing_withholding[item.competence_month] += item.withholding_used_brl
        swing_net[item.competence_month] += item.net_tax_due_brl
    for item in assessment.day_trade_monthly:
        month = item.competence_month
        day_trade_gross[month] += item.tax_due_brl
        day_trade_loss_used[month] += getattr(item, "loss_used_brl", Decimal(0))
        if getattr(item, "realized_pnl_brl", Decimal(0)) < 0:
            day_trade_has_loss[month] = True
    for item in assessment.day_trade_withholding_monthly:
        day_trade_withholding[item.competence_month] += item.withholding_used_brl
        day_trade_net[item.competence_month] += item.net_tax_due_brl
    for item in assessment.minimum_payment_monthly:
        payment_due[item.competence_month] += item.payment_due_brl
        closing_accumulated[item.competence_month] = item.closing_accumulated_tax_brl

    months = sorted(
        set(swing_gross)
        | set(swing_net)
        | set(day_trade_gross)
        | set(day_trade_net)
        | set(payment_due)
    )
    monthly = tuple(
        IrpfMonthlyAssessmentContract(
            competence_month=month,
            swing_gross_tax_due_brl=swing_gross[month],
            swing_withholding_brl=swing_withholding[month],
            swing_net_tax_due_brl=swing_net[month],
            day_trade_gross_tax_due_brl=day_trade_gross[month],
            day_trade_withholding_brl=day_trade_withholding[month],
            day_trade_net_tax_due_brl=day_trade_net[month],
            total_net_tax_due_brl=swing_net[month] + day_trade_net[month],
            payment_due_brl=payment_due[month],
            closing_accumulated_tax_brl=closing_accumulated[month],
            darf_code="6015",
            due_date=compute_darf_due_date(month) if payment_due[month] > 0 else None,
            exempt_stock_profit_brl=swing_exempt_profit[month],
            swing_loss_used_brl=swing_loss_used[month],
            day_trade_loss_used_brl=day_trade_loss_used[month],
            status=_resolve_month_status(
                payment_due=payment_due[month],
                closing_accumulated=closing_accumulated[month],
                exempt_profit=swing_exempt_profit[month],
                loss_used=swing_loss_used[month] + day_trade_loss_used[month],
                has_loss=swing_has_loss[month] or day_trade_has_loss[month],
                total_net_tax=swing_net[month] + day_trade_net[month],
            ),
        )
        for month in months
    )
    total_withholding = sum(
        (
            item.withholding_used_brl
            for item in (
                *assessment.common_withholding_monthly,
                *assessment.day_trade_withholding_monthly,
            )
        ),
        start=Decimal(0),
    )
    total_exempt_stock_profit = sum(
        swing_exempt_profit.values(),
        start=Decimal("0.00"),
    )
    raw_common_closing = getattr(
        assessment.swing,
        "closing_loss_carryforward_by_group",
        {},
    ) or {}
    closing_common_by_group = {
        (group.value if hasattr(group, "value") else str(group)): value
        for group, value in raw_common_closing.items()
        if value > 0
    }
    closing_common_total = sum(
        closing_common_by_group.values(),
        start=Decimal("0.00"),
    )

    return IrpfAnnualAssessmentContract(
        schema_version=IRPF_ANNUAL_ASSESSMENT_SCHEMA_VERSION,
        portfolio_id=assessment.portfolio_id,
        year=assessment.year,
        monthly=monthly,
        total_gross_tax_due_brl=assessment.total_tax_due_brl,
        total_withholding_brl=total_withholding,
        total_net_tax_due_brl=assessment.total_net_tax_due_brl,
        total_payment_due_brl=assessment.total_payment_due_brl,
        closing_accumulated_tax_brl=assessment.closing_accumulated_tax_brl,
        closing_common_withholding_balance_brl=(
            assessment.closing_common_withholding_balance_brl
        ),
        closing_day_trade_withholding_balance_brl=(
            assessment.closing_day_trade_withholding_balance_brl
        ),
        closing_day_trade_loss_carryforward_brl=(
            assessment.closing_day_trade_loss_carryforward_brl
        ),
        total_exempt_stock_profit_brl=total_exempt_stock_profit,
        closing_common_loss_carryforward_by_group=closing_common_by_group,
        closing_common_loss_carryforward_total_brl=closing_common_total,
    )
