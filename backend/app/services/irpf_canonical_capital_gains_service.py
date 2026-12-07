"""Motor canônico unificado de Ganhos de Capital e regimes fiscais separados.

Substitui a leitura legada de ``calc_ganhos_capital`` nos endpoints canônicos e
exportações, garantindo 100% de coerência com ``assess_annual_integrated_operations``:
  - Renda Variável Brasil (ACAO, ETF, BDR, FII, FIAGRO) → DARF Cód. 6015
  - Exterior (STOCK, ETF_INTERNACIONAL) → Lei 14.754/2023 (DAA anual 15%, sem DARF mensal)
  - Criptoativos (CRIPTO) → Regra própria (R$ 35.000/mês exchanges BR / Lei 14.754 exterior)
  - Renda Fixa & Tesouro Direto → NUNCA entram em DARF; vão para Rendimentos
    (Tributação Exclusiva Cód. 06 ou Rendimentos Isentos Cód. 12).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction
from app.schemas.irpf import (
    CriptoMensalResumo,
    ExteriorVendaItem,
    ExteriorVendaResumo,
    GanhoCapitalMensal,
    RendimentoRendaFixaItem,
    VendaMensal,
)
from app.services.fixed_income_valuation_service import (
    _is_buy,
    _is_sell,
    _load_contracts_map,
    _resolve_tx_product_key,
)
from app.services.irpf_annual_assessment_contract_mapper import (
    build_irpf_annual_assessment_contract,
    compute_darf_due_date,
)
from app.services.irpf_annual_integrated_assessment_service import (
    FiscalAnnualIntegratedAssessment,
    _has_supported_tax_policy,
    assess_annual_integrated_operations,
)
from app.services.irpf_day_trade_monthly_projection import project_day_trades_by_month
from app.services.irpf_day_trade_transaction_adapter import adapt_ordered_transactions
from app.services.irpf_realized_disposal_tax_adapter import (
    adapt_realized_disposals,
    group_common_entries_by_month,
)
from app.services.irpf_swing_remainder_projection import project_swing_remainder_disposals
from app.services.irpf_tax_policy import TaxAssessmentGroup
from app.services.portfolio_service import normalize_type
from app.services.realized_pnl_projection_reader import load_realized_disposals
from app.services.treasury_catalog_query_service import (
    get_persisted_treasury_commercial_names,
)

_CENT = Decimal("0.01")
_EXTERIOR_TYPES = frozenset({"STOCK", "ETF_INTERNACIONAL"})
_CRIPTO_TYPE = "CRIPTO"
_TREASURY_TYPE = "TESOURO_DIRETO"
_RENDA_FIXA_TYPE = "RENDA_FIXA"
_CRYPTO_EXEMPTION_LIMIT_BRL = Decimal("35000.00")
_EXTERIOR_ANNUAL_RATE = Decimal("0.15")
_EXEMPT_FI_PRODUCTS = frozenset(
    {"LCI", "LCA", "CRI", "CRA", "LIG", "DEBENTURE_INCENTIVADA"}
)
_EXEMPT_FI_PREFIXES = ("LCI", "LCA", "CRI", "CRA", "LIG")


def _money_dec(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def _money_float(value: Decimal) -> float:
    return float(_money_dec(value))


def is_fixed_income_tax_exempt(
    *,
    ticker: str,
    product_type: str | None = None,
    tax_exempt_flag: bool | None = None,
) -> bool:
    """Determina se um título de Renda Fixa é isento de IR para pessoa física."""
    if tax_exempt_flag is not None:
        return bool(tax_exempt_flag)
    normalized_product = (product_type or "").strip().upper()
    if normalized_product in _EXEMPT_FI_PRODUCTS:
        return True
    upper_ticker = (ticker or "").strip().upper()
    if any(upper_ticker.startswith(prefix) for prefix in _EXEMPT_FI_PREFIXES):
        return True
    if "DEBENTURE INCENTIVADA" in upper_ticker or "INCENTIVADA" in upper_ticker:
        return True
    return False


@dataclass(frozen=True)
class CanonicalCapitalGainsBundle:
    """Visão completa e coerente de alienações do ano-base."""

    months: list[GanhoCapitalMensal]
    total_sales_brl: Decimal
    total_gross_profit_brl: Decimal
    total_tax_due_brl: Decimal
    total_exempt_stock_profit_brl: Decimal
    exterior: ExteriorVendaResumo
    cripto_mensal: list[CriptoMensalResumo]


async def load_fixed_income_and_treasury_redemptions(
    db: AsyncSession,
    portfolio_id: int,
    year: int,
) -> tuple[list[RendimentoRendaFixaItem], list[RendimentoRendaFixaItem]]:
    """Separa resgates de Renda Fixa e Tesouro Direto em Isentos (Cód. 12) e
    Tributação Exclusiva na Fonte (Cód. 06). Nenhum deles gera DARF.
    """
    start_date = date(year, 1, 1)
    end_date = date(year, 12, 31)
    isenta: list[RendimentoRendaFixaItem] = []
    exclusiva: list[RendimentoRendaFixaItem] = []

    # 1. Tesouro Direto — baixas canônicas do ano (IR retido exclusivamente na fonte)
    disposals = await load_realized_disposals(
        db,
        portfolio_id,
        start_date=start_date,
        end_date=end_date,
    )
    treasury_disposals = [
        d for d in disposals if normalize_type(d.asset_type) == _TREASURY_TYPE
    ]
    if treasury_disposals:
        treasury_names = await get_persisted_treasury_commercial_names(
            db,
            [d.ticker for d in treasury_disposals],
        )
        for d in treasury_disposals:
            display_name = treasury_names.get(d.ticker.strip().lower(), d.ticker)
            exclusiva.append(
                RendimentoRendaFixaItem(
                    ticker=d.ticker,
                    nome=display_name,
                    asset_type=_TREASURY_TYPE,
                    product_type="TESOURO_DIRETO",
                    emissor="Tesouro Nacional",
                    data_resgate=d.disposal_date.isoformat(),
                    valor_resgate_brl=_money_float(d.gross_proceeds_brl),
                    custo_principal_brl=_money_float(d.cost_basis_brl),
                    rendimento_brl=_money_float(d.realized_pnl_brl),
                    is_isento=False,
                    codigo_ficha_irpf="06",
                    ficha_irpf="Rendimentos Sujeitos a Tributacao Exclusiva/Definitiva",
                    precisa_darf=False,
                    observacao=(
                        "IR regressivo (22,5% a 15%) já descontado na fonte pela "
                        "corretora/Tesouro no resgate. NÃO emitir DARF. "
                        "Informar o rendimento líquido do Informe de Rendimentos no Código 06."
                    ),
                )
            )

    # 2. Renda Fixa — controle FIFO de principal com metadados do contrato
    tx_result = await db.execute(
        select(Transaction)
        .where(
            Transaction.portfolio_id == portfolio_id,
            Transaction.date <= end_date,
        )
        .order_by(Transaction.date.asc(), Transaction.id.asc())
    )
    rf_txs = [
        tx
        for tx in tx_result.scalars().all()
        if normalize_type(tx.asset_type) == _RENDA_FIXA_TYPE
    ]
    if rf_txs:
        contracts_map = await _load_contracts_map(db, rf_txs)
        open_lots: list[dict] = []

        for tx in rf_txs:
            contract = (
                contracts_map.get(tx.fixed_income_contract_id)
                if getattr(tx, "fixed_income_contract_id", None) is not None
                else None
            )
            key, has_explicit = _resolve_tx_product_key(
                tx, contract=contract, default_name="RENDA_FIXA"
            )
            qty = Decimal(str(tx.quantity or 0))
            price = Decimal(str(tx.price or 0))
            fees = Decimal(str(getattr(tx, "fees", 0) or 0))

            if _is_buy(tx.operation):
                principal = qty * price + fees
                if principal > 0:
                    open_lots.append(
                        {
                            "key": key,
                            "remaining_qty": qty if qty > 0 else Decimal(0),
                            "remaining_principal": principal,
                        }
                    )
            elif _is_sell(tx.operation):
                proceeds = qty * price - fees
                consumed_principal = Decimal(0)

                candidate_lots = [
                    lot
                    for lot in open_lots
                    if lot["remaining_principal"] > 0 and lot["key"] == key
                ]
                if not candidate_lots and not has_explicit:
                    candidate_lots = [
                        lot
                        for lot in open_lots
                        if lot["remaining_principal"] > 0
                        and lot["key"].name == key.name
                    ]

                if qty > 0 and any(lot["remaining_qty"] > 0 for lot in candidate_lots):
                    remaining_qty_to_match = qty
                    for lot in candidate_lots:
                        if remaining_qty_to_match <= 0:
                            break
                        if lot["remaining_qty"] <= 0 or lot["remaining_principal"] <= 0:
                            continue
                        take_qty = min(lot["remaining_qty"], remaining_qty_to_match)
                        unit_cost = lot["remaining_principal"] / lot["remaining_qty"]
                        take_principal = unit_cost * take_qty
                        lot["remaining_qty"] -= take_qty
                        lot["remaining_principal"] = max(
                            Decimal(0), lot["remaining_principal"] - take_principal
                        )
                        consumed_principal += take_principal
                        remaining_qty_to_match -= take_qty
                else:
                    remaining_to_match = qty * price
                    for lot in candidate_lots:
                        if remaining_to_match <= 0:
                            break
                        if lot["remaining_principal"] <= 0:
                            continue
                        take = min(lot["remaining_principal"], remaining_to_match)
                        lot["remaining_principal"] -= take
                        consumed_principal += take
                        remaining_to_match -= take

                if not (start_date <= tx.date <= end_date):
                    continue

                # Quando o valor resgatado supera o principal remanescente (resgate total com juros),
                # o principal é o que foi consumido; se não havia principal suficiente registrado,
                # evita lucro artificialmente inflado quando zero.
                gain = proceeds - consumed_principal if consumed_principal > 0 else Decimal(0)
                product_type = (
                    getattr(contract, "product_type", None) or ""
                ).upper()
                display_name = (
                    getattr(contract, "display_name", None) or tx.ticker
                )
                issuer = getattr(contract, "issuer", None)
                exempt = is_fixed_income_tax_exempt(
                    ticker=display_name or tx.ticker,
                    product_type=product_type,
                    tax_exempt_flag=getattr(contract, "tax_exempt", None),
                )
                item = RendimentoRendaFixaItem(
                    ticker=tx.ticker,
                    nome=display_name,
                    asset_type=_RENDA_FIXA_TYPE,
                    product_type=product_type or ("ISENTO" if exempt else "RENDA_FIXA"),
                    emissor=issuer,
                    data_resgate=tx.date.isoformat(),
                    valor_resgate_brl=_money_float(proceeds),
                    custo_principal_brl=_money_float(consumed_principal),
                    rendimento_brl=_money_float(gain),
                    is_isento=exempt,
                    codigo_ficha_irpf="12" if exempt else "06",
                    ficha_irpf=(
                        "Rendimentos Isentos e Nao Tributaveis"
                        if exempt
                        else "Rendimentos Sujeitos a Tributacao Exclusiva/Definitiva"
                    ),
                    precisa_darf=False,
                    observacao=(
                        "Título isento de IR para pessoa física (LCI/LCA/CRI/CRA/LIG/Debênture "
                        "Incentivada). NÃO gera DARF — declarar no Código 12."
                        if exempt
                        else "IR regressivo (22,5% a 15%) já descontado na fonte pela "
                        "instituição financeira no resgate. NÃO emitir DARF — "
                        "confirmar valor líquido no Informe de Rendimentos (Código 06)."
                    ),
                )
                if exempt:
                    isenta.append(item)
                else:
                    exclusiva.append(item)

    isenta.sort(key=lambda item: (item.data_resgate, item.nome))
    exclusiva.sort(key=lambda item: (item.data_resgate, item.nome))
    return isenta, exclusiva


async def build_canonical_capital_gains(
    db: AsyncSession,
    portfolio_id: int,
    year: int,
    *,
    integrated_assessment: FiscalAnnualIntegratedAssessment | None = None,
) -> CanonicalCapitalGainsBundle:
    """Constrói a visão mensal de ganhos de capital 100% alinhada ao motor canônico."""

    start_date = date(year, 1, 1)
    end_date = date(year, 12, 31)

    assessment = (
        integrated_assessment
        if integrated_assessment is not None
        else await assess_annual_integrated_operations(db, portfolio_id, year)
    )
    contract = build_irpf_annual_assessment_contract(assessment)

    # Carrega transações do ano (B3) e baixas canônicas do ano (todas as classes)
    tx_result = await db.execute(
        select(Transaction)
        .where(
            Transaction.portfolio_id == portfolio_id,
            Transaction.date >= start_date,
            Transaction.date <= end_date,
        )
        .order_by(Transaction.date.asc(), Transaction.id.asc())
    )
    b3_transactions = [
        tx
        for tx in tx_result.scalars().all()
        if _has_supported_tax_policy(tx.asset_type)
    ]
    operations = adapt_ordered_transactions(b3_transactions)
    day_trade_projection = project_day_trades_by_month(operations)
    day_trade_matches = tuple(
        match for month in day_trade_projection for match in month.matches
    )
    tx_asset_type_by_id = {
        tx.id: normalize_type(tx.asset_type) for tx in b3_transactions
    }

    all_disposals = await load_realized_disposals(
        db,
        portfolio_id,
        start_date=start_date,
        end_date=end_date,
    )

    # 1. Renda Variável BR (suportadas pela política B3)
    b3_disposals = tuple(
        d for d in all_disposals if _has_supported_tax_policy(d.asset_type)
    )
    swing_disposals = project_swing_remainder_disposals(
        b3_disposals, day_trade_matches
    )
    swing_entries = adapt_realized_disposals(swing_disposals)
    swing_groups = group_common_entries_by_month(swing_entries)

    # Índices mensais do motor canônico
    contract_by_month = {m.competence_month: m for m in contract.monthly}
    swing_monthly_by_month: dict[str, list] = defaultdict(list)
    for item in assessment.swing.monthly:
        swing_monthly_by_month[item.competence_month].append(item)

    dt_monthly_by_month = {
        item.competence_month: item for item in assessment.day_trade_monthly
    }
    swing_groups_by_month: dict[str, list] = defaultdict(list)
    for group in swing_groups:
        swing_groups_by_month[group.competence_month].append(group)
    dt_matches_by_month: dict[str, list] = defaultdict(list)
    for projection in day_trade_projection:
        if projection.matches:
            dt_matches_by_month[projection.competence_month].extend(
                projection.matches
            )

    active_months = sorted(
        set(swing_groups_by_month)
        | set(dt_matches_by_month)
        | set(contract_by_month)
    )

    months_out: list[GanhoCapitalMensal] = []
    for month in active_months:
        groups = swing_groups_by_month.get(month, [])
        dt_matches = dt_matches_by_month.get(month, [])
        swing_assessments = swing_monthly_by_month.get(month, [])
        dt_assessment = dt_monthly_by_month.get(month)
        month_contract = contract_by_month.get(month)

        if not groups and not dt_matches:
            continue

        # Mapa de isenção por grupo no mês (somente STOCKS com vendas <= R$ 20k)
        exempt_groups = {
            item.group for item in swing_assessments if item.exemption_applied
        }

        sales_out: list[VendaMensal] = []
        total_sales_dec = Decimal(0)
        total_cost_dec = Decimal(0)
        total_swing_profit_dec = Decimal(0)
        total_stock_swing_sales_dec = Decimal(0)

        for group in groups:
            is_group_exempt = group.group in exempt_groups
            if group.group is TaxAssessmentGroup.STOCKS:
                total_stock_swing_sales_dec += group.gross_proceeds_brl
            for entry in group.entries:
                qty = entry.quantity_disposed
                unit_sell = (
                    entry.gross_proceeds_brl / qty if qty > 0 else Decimal(0)
                )
                unit_cost = entry.cost_basis_brl / qty if qty > 0 else Decimal(0)
                est_withholding = _money_dec(
                    entry.gross_proceeds_brl * Decimal("0.00005")
                )
                total_sales_dec += entry.gross_proceeds_brl
                total_cost_dec += entry.cost_basis_brl
                total_swing_profit_dec += entry.realized_pnl_brl
                sales_out.append(
                    VendaMensal(
                        ticker=entry.ticker,
                        asset_type=entry.asset_type,
                        data=entry.disposal_date.isoformat(),
                        quantidade=float(qty),
                        preco_venda=_money_float(unit_sell),
                        custo_aquisicao=_money_float(unit_cost),
                        lucro_bruto=_money_float(entry.realized_pnl_brl),
                        is_day_trade=False,
                        is_isento=is_group_exempt,
                        ir_retido=_money_float(est_withholding),
                        aliquota=float(entry.policy.common_rate),
                        grupo_fiscal=entry.common_group.value,
                    )
                )

        total_dt_profit_dec = Decimal(0)
        for match in dt_matches:
            sell_gross = match.sell_unit_price_brl * match.quantity
            buy_cost = (
                match.buy_unit_price_brl * match.quantity
                + match.allocated_buy_fees_brl
            )
            dt_result = match.gross_result_brl
            total_sales_dec += sell_gross
            total_cost_dec += buy_cost
            total_dt_profit_dec += dt_result
            est_dt_irrf = (
                _money_dec(dt_result * Decimal("0.01"))
                if dt_result > 0
                else Decimal("0.00")
            )
            sales_out.append(
                VendaMensal(
                    ticker=match.ticker,
                    asset_type=tx_asset_type_by_id.get(
                        match.sell_transaction_id, "ACAO"
                    ),
                    data=match.trade_date.isoformat(),
                    quantidade=float(match.quantity),
                    preco_venda=_money_float(match.sell_unit_price_brl),
                    custo_aquisicao=_money_float(match.buy_unit_price_brl),
                    lucro_bruto=_money_float(dt_result),
                    is_day_trade=True,
                    is_isento=False,
                    ir_retido=_money_float(est_dt_irrf),
                    aliquota=0.20,
                    grupo_fiscal="day_trade",
                )
            )

        sales_out.sort(key=lambda s: (s.data, s.ticker, s.is_day_trade))

        swing_taxable_base = sum(
            (item.taxable_base_brl for item in swing_assessments),
            start=Decimal(0),
        )
        dt_taxable_base = (
            dt_assessment.taxable_base_brl if dt_assessment else Decimal(0)
        )
        swing_loss_used = sum(
            (item.loss_used_brl for item in swing_assessments),
            start=Decimal(0),
        )
        dt_loss_used = (
            dt_assessment.loss_used_brl if dt_assessment else Decimal(0)
        )
        exempt_stock_profit = sum(
            (
                item.realized_pnl_brl
                for item in swing_assessments
                if item.exemption_applied and item.realized_pnl_brl > 0
            ),
            start=Decimal(0),
        )

        # Alíquota efetiva predominante de swing (0.20 se só FII tributável, senão 0.15)
        taxable_groups = [
            item.group for item in swing_assessments if item.taxable_base_brl > 0
        ]
        swing_rate = (
            0.20
            if taxable_groups
            and all(g is TaxAssessmentGroup.REAL_ESTATE_FUNDS for g in taxable_groups)
            else 0.15
        )

        swing_gross_tax = (
            month_contract.swing_gross_tax_due_brl
            if month_contract
            else Decimal(0)
        )
        dt_gross_tax = (
            month_contract.day_trade_gross_tax_due_brl
            if month_contract
            else Decimal(0)
        )
        withholding_used = (
            month_contract.swing_withholding_brl
            + month_contract.day_trade_withholding_brl
            if month_contract
            else Decimal(0)
        )
        net_tax_month = (
            month_contract.total_net_tax_due_brl
            if month_contract
            else Decimal(0)
        )
        payment_due = (
            month_contract.payment_due_brl if month_contract else Decimal(0)
        )
        closing_acc = (
            month_contract.closing_accumulated_tax_brl
            if month_contract
            else Decimal(0)
        )
        status_darf = (
            month_contract.status if month_contract else "sem_imposto"
        )
        due_date = (
            month_contract.due_date
            if month_contract
            else (compute_darf_due_date(month) if payment_due > 0 else None)
        )

        months_out.append(
            GanhoCapitalMensal(
                mes=month,
                total_vendas=_money_float(total_sales_dec),
                total_custo=_money_float(total_cost_dec),
                lucro_bruto=_money_float(
                    total_swing_profit_dec + total_dt_profit_dec
                ),
                lucro_day_trade=_money_float(total_dt_profit_dec),
                lucro_swing_trade=_money_float(total_swing_profit_dec),
                isencao_aplicada=_money_float(exempt_stock_profit),
                base_calculo=_money_float(swing_taxable_base + dt_taxable_base),
                aliquota_swing=swing_rate,
                aliquota_day_trade=0.20,
                ir_devido_swing=_money_float(swing_gross_tax),
                ir_devido_day_trade=_money_float(dt_gross_tax),
                ir_retido_fonte=_money_float(withholding_used),
                ir_a_recolher=_money_float(payment_due),
                vendas=sales_out,
                total_vendas_acoes_swing=_money_float(total_stock_swing_sales_dec),
                prejuizo_compensado_swing=_money_float(swing_loss_used),
                prejuizo_compensado_day_trade=_money_float(dt_loss_used),
                ir_liquido_mes=_money_float(net_tax_month),
                saldo_acumulado_final=_money_float(closing_acc),
                status_darf=status_darf,
                codigo_darf="6015",
                vencimento_darf=due_date,
            )
        )

    # 2. Exterior (STOCK / ETF_INTERNACIONAL — Lei 14.754/2023, DAA anual 15%)
    exterior_ops: list[ExteriorVendaItem] = []
    ext_sales = Decimal(0)
    ext_cost = Decimal(0)
    ext_pnl = Decimal(0)
    for d in all_disposals:
        norm = normalize_type(d.asset_type)
        if norm not in _EXTERIOR_TYPES:
            continue
        ext_sales += d.gross_proceeds_brl
        ext_cost += d.cost_basis_brl
        ext_pnl += d.realized_pnl_brl
        exterior_ops.append(
            ExteriorVendaItem(
                ticker=d.ticker,
                asset_type=norm,
                data=d.disposal_date.isoformat(),
                quantidade=float(d.quantity_disposed),
                valor_venda_brl=_money_float(d.gross_proceeds_brl),
                custo_brl=_money_float(d.cost_basis_brl),
                lucro_bruto_brl=_money_float(d.realized_pnl_brl),
            )
        )
    if year >= 2024:
        exterior_summary = ExteriorVendaResumo(
            total_vendas_brl=_money_float(ext_sales),
            total_custo_brl=_money_float(ext_cost),
            resultado_liquido_brl=_money_float(ext_pnl),
            imposto_estimado_daa=_money_float(
                max(Decimal(0), ext_pnl) * _EXTERIOR_ANNUAL_RATE
            ),
            precisa_darf_mensal=False,
            operacoes=exterior_ops,
        )
    else:
        exterior_summary = ExteriorVendaResumo(
            total_vendas_brl=_money_float(ext_sales),
            total_custo_brl=_money_float(ext_cost),
            resultado_liquido_brl=_money_float(ext_pnl),
            imposto_estimado_daa=0.0,
            precisa_darf_mensal=bool(exterior_ops and ext_pnl > 0),
            regime="Regime anterior à Lei 14.754/2023 (GCAP mensal)",
            observacao=(
                "Para anos-base anteriores a 2024, alienações no exterior seguiam "
                "a apuração mensal via GCAP (com isenção para vendas mensais até R$ 35.000). "
                "A Lei 14.754/2023 (apuração anual de 15% na DAA) passou a vigorar somente a partir de 2024."
            ),
            operacoes=exterior_ops,
        )

    # 3. Criptoativos (CRIPTO — regra mensal R$ 35.000 exchanges BR / Lei 14.754 exterior)
    cripto_by_month: dict[str, list] = defaultdict(list)
    for d in all_disposals:
        if normalize_type(d.asset_type) == _CRIPTO_TYPE:
            cripto_by_month[d.disposal_date.strftime("%Y-%m")].append(d)

    cripto_mensal: list[CriptoMensalResumo] = []
    for month, items in sorted(cripto_by_month.items()):
        c_sales = sum((d.gross_proceeds_brl for d in items), start=Decimal(0))
        c_cost = sum((d.cost_basis_brl for d in items), start=Decimal(0))
        c_pnl = sum((d.realized_pnl_brl for d in items), start=Decimal(0))
        cripto_mensal.append(
            CriptoMensalResumo(
                mes=month,
                total_vendas_brl=_money_float(c_sales),
                total_custo_brl=_money_float(c_cost),
                lucro_bruto_brl=_money_float(c_pnl),
                isento_limite_35k=c_sales <= _CRYPTO_EXEMPTION_LIMIT_BRL,
                operacoes=[
                    ExteriorVendaItem(
                        ticker=d.ticker,
                        asset_type=_CRIPTO_TYPE,
                        data=d.disposal_date.isoformat(),
                        quantidade=float(d.quantity_disposed),
                        valor_venda_brl=_money_float(d.gross_proceeds_brl),
                        custo_brl=_money_float(d.cost_basis_brl),
                        lucro_bruto_brl=_money_float(d.realized_pnl_brl),
                    )
                    for d in items
                ],
            )
        )

    return CanonicalCapitalGainsBundle(
        months=months_out,
        total_sales_brl=sum(
            (Decimal(str(m.total_vendas)) for m in months_out),
            start=Decimal("0.00"),
        ),
        total_gross_profit_brl=sum(
            (Decimal(str(m.lucro_bruto)) for m in months_out),
            start=Decimal("0.00"),
        ),
        total_tax_due_brl=contract.total_payment_due_brl,
        total_exempt_stock_profit_brl=contract.total_exempt_stock_profit_brl,
        exterior=exterior_summary,
        cripto_mensal=cripto_mensal,
    )
