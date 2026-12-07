"""Serviço canônico de classificação de Rendimentos do IRPF conforme fichas da Receita Federal.

Separa rigorosamente:
  - Rendimentos Isentos e Não Tributáveis:
      * Cód. 09: Dividendos de Ações BR
      * Cód. 26: Rendimentos de FIIs / FIAGROs
      * Cód. 20: Ganhos líquidos isentos em vendas de ações <= R$ 20.000/mês
      * Cód. 12: Rendimentos de Renda Fixa Isenta (LCI, LCA, CRI, CRA, LIG, Debênture Incentivada)
  - Rendimentos Sujeitos à Tributação Exclusiva/Definitiva (IR já retido na fonte — SEM DARF):
      * Cód. 10: JCP (informar valor líquido)
      * Cód. 06: Aplicações de Renda Fixa Tributada e Tesouro Direto (resgates)
  - Rendimentos no Exterior / BDRs (Lei 14.754/2023 — NÃO entram em Dividendos Isentos BR)
  - Amortizações de FII (devolução de capital — abatem custo médio em Bens e Direitos)
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset import Asset
from app.schemas.irpf import (
    JCPItem,
    RendimentoExteriorItem,
    RendimentoIsento,
    RendimentoRendaFixaItem,
)
from app.services.canonical_dividend_entitlement import EntitlementReason
from app.services.canonical_dividend_entitlement_reader import (
    load_portfolio_dividend_entitlements,
)
from app.services.irpf_annual_assessment_contract_mapper import (
    build_irpf_annual_assessment_contract,
)
from app.services.irpf_annual_integrated_assessment_service import (
    FiscalAnnualIntegratedAssessment,
    assess_annual_integrated_operations,
)
from app.services.irpf_canonical_capital_gains_service import (
    load_fixed_income_and_treasury_redemptions,
)
from app.services.persisted_fx_query_service import (
    get_persisted_usd_brl_rate_for_date,
)
from app.services.portfolio_service import normalize_type

_CENT = Decimal("0.01")
_FII_TYPES = frozenset({"FII", "FIAGRO"})
_EXTERIOR_DIVIDEND_TYPES = frozenset({"STOCK", "ETF_INTERNACIONAL", "BDR"})


def _money_dec(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def _money_float(value: Decimal) -> float:
    return float(_money_dec(value))


@dataclass(frozen=True)
class CanonicalIncomeBundle:
    """Visão completa de rendimentos por ficha do Programa IRPF."""

    dividends: list[RendimentoIsento]
    jcp: list[JCPItem]
    dividendos_acoes_br: list[RendimentoIsento]
    rendimentos_fii: list[RendimentoIsento]
    amortizacoes_fii: list[RendimentoIsento]
    lucro_isento_acoes_20k_brl: Decimal
    renda_fixa_isenta: list[RendimentoRendaFixaItem]
    renda_fixa_exclusiva: list[RendimentoRendaFixaItem]
    dividendos_exterior: list[RendimentoExteriorItem]
    total_dividends_brl: Decimal
    total_jcp_gross_brl: Decimal
    total_jcp_withholding_brl: Decimal
    total_jcp_net_brl: Decimal
    total_renda_fixa_isenta_brl: Decimal
    total_renda_fixa_exclusiva_brl: Decimal
    total_dividendos_exterior_brl: Decimal


async def _load_asset_names(
    db: AsyncSession,
    tickers: list[str],
) -> dict[str, str]:
    normalized = sorted({t.strip().upper() for t in tickers if t and t.strip()})
    if not normalized:
        return {}
    try:
        result = await db.execute(
            select(Asset.ticker, Asset.name).where(
                func.upper(Asset.ticker).in_(normalized)
            )
        )
        names: dict[str, str] = {}
        for row in result.all():
            if not isinstance(row, tuple) and not hasattr(row, "_mapping"):
                continue
            if row[0] and row[1]:
                names[str(row[0]).strip().upper()] = str(row[1]).strip()
        return names
    except Exception:
        return {}


async def build_canonical_income(
    db: AsyncSession,
    portfolio_id: int,
    year: int,
    *,
    integrated_assessment: FiscalAnnualIntegratedAssessment | None = None,
) -> CanonicalIncomeBundle:
    """Consolida todos os rendimentos do ano separados pelas fichas oficiais do IRPF."""

    start = date(year, 1, 1)
    end = date(year, 12, 31)

    entitlements = await load_portfolio_dividend_entitlements(db, portfolio_id)
    fx_cache: dict[date, Decimal] = {}

    acoes_div_map: dict[str, dict] = {}
    fii_rend_map: dict[str, dict] = {}
    fii_amort_map: dict[str, dict] = {}
    jcp_map: dict[str, dict] = {}
    exterior_div_map: dict[str, dict] = {}

    for item in entitlements:
        payment_date = item.event.payment_date
        if (
            item.entitlement.reason is not EntitlementReason.ELIGIBLE
            or payment_date is None
            or not (start <= payment_date <= end)
        ):
            continue

        ticker = item.ticker
        norm_type = normalize_type(item.asset_type)
        event_type = (item.event.event_type or "").strip().upper()
        currency = (item.entitlement.currency or "BRL").strip().upper()

        # Conversão para BRL se moeda estrangeira (somente FX persistida em DB)
        if currency == "BRL":
            fx_rate = Decimal("1")
        elif currency == "USD":
            if payment_date not in fx_cache:
                rate_val = await get_persisted_usd_brl_rate_for_date(db, payment_date)
                fx_cache[payment_date] = Decimal(str(rate_val or 0))
            fx_rate = fx_cache[payment_date]
            if fx_rate <= 0:
                continue
        else:
            continue

        gross_brl = item.entitlement.gross_amount * fx_rate
        withholding_brl = item.entitlement.withholding_tax * fx_rate
        net_brl = item.entitlement.net_amount * fx_rate

        # 1. JCP → Tributação Exclusiva na Fonte — Código 10
        if event_type == "JCP" and currency == "BRL":
            bucket = jcp_map.setdefault(
                ticker,
                {"bruto": Decimal(0), "retido": Decimal(0), "liquido": Decimal(0)},
            )
            bucket["bruto"] += gross_brl
            bucket["retido"] += withholding_brl
            bucket["liquido"] += net_brl
            continue

        # 2. Exterior & BDRs → NÃO entram em dividendos isentos do Brasil!
        if norm_type in _EXTERIOR_DIVIDEND_TYPES or currency != "BRL":
            bucket = exterior_div_map.setdefault(
                ticker,
                {
                    "asset_type": norm_type,
                    "moeda": currency,
                    "bruto": Decimal(0),
                    "retido": Decimal(0),
                    "liquido": Decimal(0),
                    "count": 0,
                },
            )
            bucket["bruto"] += gross_brl
            bucket["retido"] += withholding_brl
            bucket["liquido"] += net_brl
            bucket["count"] += 1
            continue

        # 3. Amortização de FII → Devolução de capital (reduz custo médio, não é rendimento isento!)
        if event_type == "AMORTIZACAO":
            bucket = fii_amort_map.setdefault(
                ticker,
                {"total": Decimal(0), "count": 0, "asset_type": norm_type},
            )
            bucket["total"] += net_brl
            bucket["count"] += 1
            continue

        # 4. Rendimentos de FIIs / FIAGROs → Isentos Código 26
        if norm_type in _FII_TYPES:
            bucket = fii_rend_map.setdefault(
                ticker,
                {"total": Decimal(0), "count": 0, "asset_type": norm_type},
            )
            bucket["total"] += net_brl
            bucket["count"] += 1
            continue

        # 5. Dividendos de Ações BR (e demais isentos BR) → Isentos Código 09
        bucket = acoes_div_map.setdefault(
            ticker,
            {"total": Decimal(0), "count": 0, "asset_type": norm_type},
        )
        bucket["total"] += net_brl
        bucket["count"] += 1

    all_tickers = sorted(
        set(acoes_div_map)
        | set(fii_rend_map)
        | set(fii_amort_map)
        | set(jcp_map)
        | set(exterior_div_map)
    )
    asset_names = await _load_asset_names(db, all_tickers)

    dividendos_acoes_br = [
        RendimentoIsento(
            ticker=ticker,
            nome=asset_names.get(ticker.upper(), ticker),
            asset_type=values["asset_type"],
            total_recebido=_money_float(values["total"]),
            quantidade_pgtos=values["count"],
            codigo_ficha_irpf="09",
            ficha_irpf="Rendimentos Isentos e Não Tributáveis",
            descricao_codigo="09 - Lucros e dividendos recebidos",
        )
        for ticker, values in sorted(acoes_div_map.items())
    ]

    rendimentos_fii = [
        RendimentoIsento(
            ticker=ticker,
            nome=asset_names.get(ticker.upper(), ticker),
            asset_type=values["asset_type"],
            total_recebido=_money_float(values["total"]),
            quantidade_pgtos=values["count"],
            codigo_ficha_irpf="26",
            ficha_irpf="Rendimentos Isentos e Não Tributáveis",
            descricao_codigo="26 - Outros (Rendimentos de Fundos Imobiliários)",
        )
        for ticker, values in sorted(fii_rend_map.items())
    ]

    amortizacoes_fii = [
        RendimentoIsento(
            ticker=ticker,
            nome=asset_names.get(ticker.upper(), ticker),
            asset_type=values["asset_type"],
            total_recebido=_money_float(values["total"]),
            quantidade_pgtos=values["count"],
            codigo_ficha_irpf="AMORT",
            ficha_irpf="Bens e Direitos (Redução de Custo Médio)",
            descricao_codigo="Amortização de cotas — reduz o custo de aquisição em Bens e Direitos",
        )
        for ticker, values in sorted(fii_amort_map.items())
    ]

    jcp_items = [
        JCPItem(
            ticker=ticker,
            nome=asset_names.get(ticker.upper(), ticker),
            total_bruto=_money_float(values["bruto"]),
            ir_retido=_money_float(values["retido"]),
            total_liquido=_money_float(values["liquido"]),
            codigo_ficha_irpf="10",
            precisa_darf=False,
        )
        for ticker, values in sorted(jcp_map.items())
    ]

    dividendos_exterior = [
        RendimentoExteriorItem(
            ticker=ticker,
            nome=asset_names.get(ticker.upper(), ticker),
            asset_type=values["asset_type"],
            moeda_origem=values["moeda"],
            total_bruto_brl=_money_float(values["bruto"]),
            imposto_retido_brl=_money_float(values["retido"]),
            total_liquido_brl=_money_float(values["liquido"]),
            quantidade_pgtos=values["count"],
            regime=(
                "Dividendos de BDR — Tributáveis (conferir Informe de Rendimentos / Carnê-Leão)"
                if values["asset_type"] == "BDR"
                else "Lei 14.754/2023 — Aplicações Financeiras no Exterior (DAA anual 15%)"
            ),
            precisa_darf_mensal=False,
            observacao=(
                "Dividendos de BDRs não possuem isenção no Brasil; confirme o imposto retido no exterior e o valor no Informe do escriturador."
                if values["asset_type"] == "BDR"
                else "Informar na ficha Bens e Direitos (Aplicações no Exterior) na DAA anual. O imposto já retido nos EUA (geralmente 30%) pode ser compensado com os 15% devidos no Brasil."
            ),
        )
        for ticker, values in sorted(exterior_div_map.items())
    ]

    # Renda Fixa & Tesouro Direto (Cód. 12 Isenta vs Cód. 06 Exclusiva na Fonte — SEM DARF)
    renda_fixa_isenta, renda_fixa_exclusiva = (
        await load_fixed_income_and_treasury_redemptions(db, portfolio_id, year)
    )

    # Lucro isento em vendas de ações <= R$ 20.000/mês (Cód. 20)
    assessment = (
        integrated_assessment
        if integrated_assessment is not None
        else await assess_annual_integrated_operations(db, portfolio_id, year)
    )
    contract = build_irpf_annual_assessment_contract(assessment)
    lucro_isento_20k = _money_dec(contract.total_exempt_stock_profit_brl)

    # Lista unificada retrocompatível de dividendos verdadeiramente isentos BR (Cód. 09 + Cód. 26)
    dividends_exempt_all = sorted(
        [*dividendos_acoes_br, *rendimentos_fii],
        key=lambda item: (item.codigo_ficha_irpf, item.ticker),
    )

    total_dividends = sum(
        (Decimal(str(item.total_recebido)) for item in dividends_exempt_all),
        start=Decimal("0.00"),
    )
    total_jcp_gross = sum(
        (Decimal(str(item.total_bruto)) for item in jcp_items),
        start=Decimal("0.00"),
    )
    total_jcp_withholding = sum(
        (Decimal(str(item.ir_retido)) for item in jcp_items),
        start=Decimal("0.00"),
    )
    total_jcp_net = sum(
        (Decimal(str(item.total_liquido)) for item in jcp_items),
        start=Decimal("0.00"),
    )
    total_rf_isenta = sum(
        (Decimal(str(item.rendimento_brl)) for item in renda_fixa_isenta),
        start=Decimal("0.00"),
    )
    total_rf_exclusiva = sum(
        (Decimal(str(item.rendimento_brl)) for item in renda_fixa_exclusiva),
        start=Decimal("0.00"),
    )
    total_div_ext = sum(
        (Decimal(str(item.total_liquido_brl)) for item in dividendos_exterior),
        start=Decimal("0.00"),
    )

    return CanonicalIncomeBundle(
        dividends=dividends_exempt_all,
        jcp=jcp_items,
        dividendos_acoes_br=dividendos_acoes_br,
        rendimentos_fii=rendimentos_fii,
        amortizacoes_fii=amortizacoes_fii,
        lucro_isento_acoes_20k_brl=lucro_isento_20k,
        renda_fixa_isenta=renda_fixa_isenta,
        renda_fixa_exclusiva=renda_fixa_exclusiva,
        dividendos_exterior=dividendos_exterior,
        total_dividends_brl=_money_dec(total_dividends),
        total_jcp_gross_brl=_money_dec(total_jcp_gross),
        total_jcp_withholding_brl=_money_dec(total_jcp_withholding),
        total_jcp_net_brl=_money_dec(total_jcp_net),
        total_renda_fixa_isenta_brl=_money_dec(total_rf_isenta),
        total_renda_fixa_exclusiva_brl=_money_dec(total_rf_exclusiva),
        total_dividendos_exterior_brl=_money_dec(total_div_ext),
    )
