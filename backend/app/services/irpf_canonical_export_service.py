"""Composição read-only das exportações canônicas de IRPF (mesmo motor da tela)."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access_context import PortfolioAccessContext
from app.schemas.irpf import (
    BemDireito,
    CriptoMensalResumo,
    ExteriorVendaResumo,
    GanhoCapitalMensal,
    JCPItem,
    RendimentoExteriorItem,
    RendimentoIsento,
    RendimentoRendaFixaItem,
)
from app.services.irpf_annual_assessment_service import build_irpf_annual_assessment
from app.services.irpf_bens_direitos_service import calc_bens_direitos
from app.services.irpf_canonical_capital_gains_service import (
    build_canonical_capital_gains,
)
from app.services.irpf_canonical_income_service import build_canonical_income


@dataclass(frozen=True)
class IrpfCanonicalExport:
    portfolio_id: int
    year: int
    bens_direitos: list[BemDireito]
    ganhos_mensais: list[GanhoCapitalMensal]
    dividendos: list[RendimentoIsento]
    jcp: list[JCPItem]
    total_bens_direitos_brl: Decimal
    total_vendas_ano_brl: Decimal
    total_gross_tax_due_brl: Decimal
    total_withholding_brl: Decimal
    total_payment_due_brl: Decimal
    total_dividendos_brl: Decimal
    total_jcp_bruto_brl: Decimal
    total_jcp_ir_retido_brl: Decimal
    closing_day_trade_loss_carryforward_brl: Decimal
    closing_common_loss_carryforward_total_brl: Decimal = Decimal("0.00")
    closing_accumulated_tax_brl: Decimal = Decimal("0.00")
    lucro_isento_acoes_20k_brl: Decimal = Decimal("0.00")
    total_bens_direitos_anterior_brl: Decimal = Decimal("0.00")
    dividendos_acoes_br: list[RendimentoIsento] = field(default_factory=list)
    rendimentos_fii: list[RendimentoIsento] = field(default_factory=list)
    amortizacoes_fii: list[RendimentoIsento] = field(default_factory=list)
    renda_fixa_isenta: list[RendimentoRendaFixaItem] = field(default_factory=list)
    renda_fixa_exclusiva: list[RendimentoRendaFixaItem] = field(default_factory=list)
    dividendos_exterior: list[RendimentoExteriorItem] = field(default_factory=list)
    exterior: ExteriorVendaResumo = field(default_factory=ExteriorVendaResumo)
    cripto_mensal: list[CriptoMensalResumo] = field(default_factory=list)


async def build_irpf_canonical_export(
    db: AsyncSession,
    access: PortfolioAccessContext,
    year: int,
) -> IrpfCanonicalExport:
    portfolio_id = access.portfolio_id
    annual = await build_irpf_annual_assessment(db, access, year)
    bens_direitos = await calc_bens_direitos(db, portfolio_id, year)
    gains = await build_canonical_capital_gains(db, portfolio_id, year)
    income = await build_canonical_income(db, portfolio_id, year)

    return IrpfCanonicalExport(
        portfolio_id=portfolio_id,
        year=year,
        bens_direitos=bens_direitos,
        ganhos_mensais=gains.months,
        dividendos=income.dividends,
        jcp=income.jcp,
        total_bens_direitos_brl=sum(
            (Decimal(str(item.custo_total)) for item in bens_direitos),
            start=Decimal("0.00"),
        ),
        total_bens_direitos_anterior_brl=sum(
            (Decimal(str(item.situacao_anterior_brl)) for item in bens_direitos),
            start=Decimal("0.00"),
        ),
        total_vendas_ano_brl=gains.total_sales_brl,
        total_gross_tax_due_brl=annual.total_gross_tax_due_brl,
        total_withholding_brl=annual.total_withholding_brl,
        total_payment_due_brl=annual.total_payment_due_brl,
        total_dividendos_brl=income.total_dividends_brl,
        total_jcp_bruto_brl=income.total_jcp_gross_brl,
        total_jcp_ir_retido_brl=income.total_jcp_withholding_brl,
        closing_day_trade_loss_carryforward_brl=(
            annual.closing_day_trade_loss_carryforward_brl
        ),
        closing_common_loss_carryforward_total_brl=getattr(
            annual, "closing_common_loss_carryforward_total_brl", Decimal("0.00")
        ),
        closing_accumulated_tax_brl=annual.closing_accumulated_tax_brl,
        lucro_isento_acoes_20k_brl=income.lucro_isento_acoes_20k_brl,
        dividendos_acoes_br=income.dividendos_acoes_br,
        rendimentos_fii=income.rendimentos_fii,
        amortizacoes_fii=income.amortizacoes_fii,
        renda_fixa_isenta=income.renda_fixa_isenta,
        renda_fixa_exclusiva=income.renda_fixa_exclusiva,
        dividendos_exterior=income.dividendos_exterior,
        exterior=gains.exterior,
        cripto_mensal=gains.cripto_mensal,
    )
