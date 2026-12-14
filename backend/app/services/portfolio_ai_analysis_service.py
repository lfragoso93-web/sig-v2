from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, Protocol

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.log_safety import sanitize_log_value
from app.models.asset import Asset
from app.models.asset_dividend import AssetDividend
from app.models.asset_price import AssetPrice
from app.models.goal import Goal
from app.schemas.portfolio_ai_analysis import (
    AiExplanationMetadata,
    AiQuestionResponse,
    AssetContributionAllocation,
    ClassContributionAllocation,
    ContributionScenarioDto,
    ContributionSimulationResponse,
    PortfolioAiAnalysisResponse,
    PortfolioAssetAiAnalysisResponse,
    PortfolioAssetPositionSummary,
    PortfolioClassAiAnalysisResponse,
    PortfolioClassAssetSnapshot,
    PortfolioIrpfAiBriefResponse,
)
from app.schemas.portfolio_analysis import (
    ClassAnalysisDetail,
    PortfolioConsolidatedAnalysisResponse,
    RebalanceAction,
)
from app.services.asset_ai_analysis_service import asset_ai_analysis_service
from app.services.asset_enrichment_service import asset_enrichment_service
from app.services.asset_reports_and_news_service import asset_reports_and_news_service
from app.services.canonical_positions_service import get_canonical_portfolio_positions
from app.services.fx_rate_reader import load_latest_usd_brl_rate
from app.services.llm_synthesis_client import llm_synthesis_client
from app.services.portfolio_analysis_service import (
    PortfolioAnalysisService,
    _asset_type_from_group,
)
from app.services.treasury_catalog_service import resolve_treasury_symbol

logger = logging.getLogger(__name__)

_USD_ASSET_TYPES = {"STOCK", "ETF_INTERNACIONAL"}


def _normalize_asset_type(t: str) -> str:
    norm = str(t or "").upper().replace("-", "_").replace(" ", "_")
    if "ACAO" in norm or "AÇÕES" in norm or "ACOES" in norm:
        return "ACAO"
    if "FII" in norm:
        return "FII"
    if "TESOURO" in norm:
        return "TESOURO_DIRETO"
    if "RENDA_FIXA" in norm or norm == "RF":
        return "RENDA_FIXA"
    if "CRIPTO" in norm or "CRYPTO" in norm:
        return "CRIPTO"
    if "STOCK" in norm:
        return "STOCK"
    if "BDR" in norm:
        return "BDR"
    if "ETF_INT" in norm:
        return "ETF_INTERNACIONAL"
    if "ETF" in norm:
        return "ETF_NACIONAL"
    return norm


def _get_field(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _group_asset_type(group: Any) -> str:
    direct = _get_field(group, "asset_type")
    if isinstance(direct, str) and direct.strip():
        return _normalize_asset_type(direct)
    positions = _get_field(group, "positions", []) or []
    for pos in positions:
        pt = _get_field(pos, "asset_type")
        if isinstance(pt, str) and pt.strip():
            return _normalize_asset_type(pt)
    if not isinstance(group, dict):
        return _normalize_asset_type(_asset_type_from_group(group))
    label = _get_field(group, "label", "")
    return _normalize_asset_type(str(label))


def _fmt_brl(val: float) -> str:
    return f"R$ {val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _extract_fundamentals_highlights(enrichment: dict[str, Any] | None) -> list[str]:
    if not isinstance(enrichment, dict):
        return []
    highlights: list[str] = []
    fii = enrichment.get("fii_indicators")
    if isinstance(fii, dict) and fii:
        if fii.get("pvp") is not None:
            highlights.append(f"P/VP: {float(fii['pvp']):.2f}x".replace(".", ","))
        if fii.get("dividend_yield") is not None:
            highlights.append(f"DY: {float(fii['dividend_yield']):.2f}%".replace(".", ","))
        if fii.get("physical_vacancy") is not None:
            highlights.append(
                f"Vacância física: {float(fii['physical_vacancy']):.1f}%".replace(".", ",")
            )
        if fii.get("segment"):
            highlights.append(f"Segmento: {fii['segment']}")
        return highlights

    stock = (
        enrichment.get("stock_fundamentals")
        or enrichment.get("bdr_indicators")
        or enrichment.get("fundamentals")
    )
    if isinstance(stock, dict) and stock:
        if stock.get("pe") is not None:
            highlights.append(f"P/L: {float(stock['pe']):.2f}x".replace(".", ","))
        if stock.get("pb") is not None:
            highlights.append(f"P/VP: {float(stock['pb']):.2f}x".replace(".", ","))
        if stock.get("roe") is not None:
            highlights.append(f"ROE: {float(stock['roe']):.1f}%".replace(".", ","))
        if stock.get("dividend_yield") is not None:
            highlights.append(f"DY: {float(stock['dividend_yield']):.2f}%".replace(".", ","))
        if stock.get("net_margin") is not None:
            highlights.append(f"Margem líq.: {float(stock['net_margin']):.1f}%".replace(".", ","))
        return highlights

    etf = enrichment.get("etf_indicators")
    if isinstance(etf, dict) and etf:
        if etf.get("benchmark"):
            highlights.append(f"Índice: {etf['benchmark']}")
        if etf.get("expense_ratio") is not None:
            highlights.append(
                f"Taxa adm.: {float(etf['expense_ratio']):.2f}%".replace(".", ",")
            )
        return highlights

    treasury = enrichment.get("treasury_indicators")
    if isinstance(treasury, dict) and treasury:
        if treasury.get("indexer"):
            highlights.append(f"Indexador: {treasury['indexer']}")
        if treasury.get("buy_rate") is not None:
            highlights.append(
                f"Taxa compra: {float(treasury['buy_rate']):.2f}%".replace(".", ",")
            )
        return highlights

    return highlights


# Tickers de referência por classe/estratégia — SEM preços hardcoded!
# Qualquer cotação exibida DEVE vir do banco de dados (`assets.last_price` / `asset_prices`),
# convertida para BRL via `fx_rates` quando em USD; na ausência de preço no banco,
# retorna `price_source="unavailable"` em vez de inventar um valor.
REFERENCE_ASSETS: dict[str, dict[str, list[tuple[str, str, str]]]] = {
    "ACAO": {
        "patrimonio": [("ITUB4", "Itaú Unibanco PN", "Acúmulo de Patrimônio: ativo defensivo de alta liquidez e histórico consolidado.")],
        "proventos": [("BBAS3", "Banco do Brasil ON", "Foco em Proventos: histórico consistente de proventos e dividend yield atrativo.")],
        "performance": [("WEGE3", "WEG ON", "Foco em Performance: líder em bens de capital com histórico de crescimento.")],
    },
    "FII": {
        "patrimonio": [("HGLG11", "CSHG Logística FII", "Acúmulo de Patrimônio: portfólio maduro de galpões logísticos.")],
        "proventos": [("MXRF11", "Maxi Renda FII", "Foco em Proventos: rendimentos mensais consistentes e ampla liquidez.")],
        "performance": [("XPML11", "XP Malls FII", "Foco em Performance: shoppings de alta renda com potencial de valorização.")],
    },
    "TESOURO_DIRETO": {
        "patrimonio": [("TESOURO-SELIC-2029", "Tesouro Selic 2029", "Acúmulo de Patrimônio: preservação do principal com liquidez diária.")],
        "proventos": [("TESOURO-RENDA-MAIS-2030", "Tesouro Renda+ 2030", "Foco em Proventos: fluxo mensal previsível para aposentadoria.")],
        "performance": [("TESOURO-IPCA-2035", "Tesouro IPCA+ 2035", "Foco em Performance: proteção contra inflação com marcação a mercado.")],
    },
    "RENDA_FIXA": {
        "patrimonio": [("CDB-DI-LIQUIDEZ", "CDB 100% CDI Liquidez Diária", "Acúmulo de Patrimônio: segurança e liquidez para reserva de oportunidade.")],
        "proventos": [("LCI-LCA-DI", "LCI/LCA DI", "Foco em Proventos: isenção de imposto de renda para pessoa física.")],
        "performance": [("CDB-PREFIXADO", "CDB Prefixado / IPCA+", "Foco em Performance: taxa travada para ganho real de capital.")],
    },
    "CRIPTO": {
        "patrimonio": [("BTC", "Bitcoin", "Acúmulo de Patrimônio: maior ativo digital descentralizado.")],
        "proventos": [("ETH", "Ethereum", "Foco em Proventos: principal rede de smart contracts.")],
        "performance": [("BTC", "Bitcoin", "Foco em Performance: maior criptoativo por capitalização.")],
    },
    "STOCK": {
        "patrimonio": [("AAPL", "Apple Inc", "Acúmulo de Patrimônio: liderança tecnológica e forte geração de caixa.")],
        "proventos": [("KO", "Coca-Cola Co", "Foco em Proventos: histórico secular de dividendos globais.")],
        "performance": [("NVDA", "NVIDIA Corporation", "Foco em Performance: líder em computação acelerada e IA.")],
    },
    "BDR": {
        "patrimonio": [("IVVB11", "iShares S&P 500", "Acúmulo de Patrimônio: diversificação nas 500 maiores empresas dos EUA.")],
        "proventos": [("COCA34", "Coca-Cola BDR", "Foco em Proventos: exposição internacional a fluxo de dividendos.")],
        "performance": [("NVDC34", "Nvidia BDR", "Foco em Performance: exposição direta à expansão de IA.")],
    },
    "ETF_NACIONAL": {
        "patrimonio": [("BOVA11", "iShares Ibovespa", "Acúmulo de Patrimônio: exposição ampla às maiores companhias da B3.")],
        "proventos": [("DIVO11", "It Now IDIV", "Foco em Proventos: carteira diversificada de pagadoras de dividendos.")],
        "performance": [("SMAL11", "iShares Small Caps", "Foco em Performance: empresas de menor capitalização com potencial de crescimento.")],
    },
    "ETF_INTERNACIONAL": {
        "patrimonio": [("IVVB11", "iShares S&P 500", "Acúmulo de Patrimônio: diversificação cambial e geográfica no S&P 500.")],
        "proventos": [("VYM", "Vanguard High Dividend Yield", "Foco em Proventos: carteira americana de alto dividend yield.")],
        "performance": [("QQQ", "Invesco QQQ (Nasdaq 100)", "Foco em Performance: tecnologia e crescimento no mercado americano.")],
    },
}


class AiExplainerProvider(Protocol):
    async def explain_analysis(
        self, analysis: PortfolioConsolidatedAnalysisResponse
    ) -> PortfolioAiAnalysisResponse: ...

    async def explain_simulation(
        self,
        analysis: PortfolioConsolidatedAnalysisResponse,
        amount: float,
        allocations: list[ClassContributionAllocation],
        strategy: str = "patrimonio",
        suggested_assets: list[AssetContributionAllocation] | None = None,
    ) -> str: ...

    async def answer_question(
        self, analysis: PortfolioConsolidatedAnalysisResponse, question: str
    ) -> tuple[str, list[str]]: ...


class DeterministicAuditExplainer:
    """Provedor determinístico e auditável de explicações e insights de IA.

    Garante conformidade com o princípio de não-alucinação: todo texto é
    ancorado estritamente nos números consolidados do DTO estruturado.
    """

    provider_name = "sgi-audit-explainer-v1"
    model_name = "deterministic-rule-engine"

    def _determine_posture(self, classes: list[ClassAnalysisDetail]) -> tuple[str, str]:
        weights: dict[str, float] = {}
        for c in classes:
            norm = _normalize_asset_type(c.asset_type)
            weights[norm] = weights.get(norm, 0.0) + float(c.allocation.current_weight_pct or 0.0)

        rf_weight = weights.get("RENDA_FIXA", 0.0) + weights.get("TESOURO_DIRETO", 0.0)
        rv_weight = (
            weights.get("ACAO", 0.0)
            + weights.get("STOCK", 0.0)
            + weights.get("BDR", 0.0)
            + weights.get("ETF_NACIONAL", 0.0)
            + weights.get("ETF_INTERNACIONAL", 0.0)
            + weights.get("CRIPTO", 0.0)
        )
        fii_weight = weights.get("FII", 0.0)

        if rf_weight >= 60.0:
            return (
                "Conservadora e Focada em Preservação",
                f"A carteira apresenta um perfil predominantemente defensivo, com {rf_weight:.1f}% alocado "
                "em Renda Fixa e Títulos Públicos, priorizando segurança e liquidez.",
            )
        if rv_weight >= 50.0:
            return (
                "Arrojada com Foco em Crescimento",
                f"A carteira adota uma postura arrojada orientada ao longo prazo, com {rv_weight:.1f}% em "
                "Renda Variável (Ações, Stocks, ETFs, BDRs e Cripto), buscando valorização de capital.",
            )
        if fii_weight >= 40.0:
            return (
                "Orientada à Renda Passiva",
                f"A estratégia é centrada na geração constante de fluxo de caixa, com {fii_weight:.1f}% "
                "distribuído em Fundos Imobiliários e ativos geradores de proventos.",
            )
        return (
            "Equilibrada e Multiclasse",
            "A alocação distribui o capital harmoniosamente entre Renda Fixa, Renda Variável e FIIs, "
            "balanceando preservação de patrimônio, dividendos e potencial de valorização.",
        )

    def _generate_strengths(self, analysis: PortfolioConsolidatedAnalysisResponse) -> list[str]:
        strengths: list[str] = []

        if analysis.overall_health_score >= 80:
            strengths.append(
                f"Score de saúde alto ({analysis.overall_health_score}/100), indicando excelente aderência às metas estratégicas."
            )
        elif analysis.overall_health_score >= 60:
            strengths.append(
                f"Score de saúde moderado ({analysis.overall_health_score}/100), mantendo a carteira dentro de faixas operacionais seguras."
            )

        if analysis.classes_analyzed_count >= 3:
            strengths.append(
                f"Diversificação ampla entre {analysis.classes_analyzed_count} classes patrimoniais ativas."
            )

        balanced_classes = [
            c.label for c in analysis.classes
            if c.concentration.risk_level.value in ("low", "balanced")
        ]
        if balanced_classes:
            strengths.append(
                f"Nível de concentração saudável e controlado nas classes: {', '.join(balanced_classes)}."
            )

        income_classes = [
            c.label for c in analysis.classes
            if c.income.is_applicable and c.income.total_proventos > 0
        ]
        if income_classes:
            strengths.append(
                f"Fluxo recorrente de proventos ativo gerado por: {', '.join(income_classes)}."
            )

        return strengths or ["Carteira estruturada com classes ativas registradas."]

    def _generate_attention_points(self, analysis: PortfolioConsolidatedAnalysisResponse) -> list[str]:
        points: list[str] = []

        for c in analysis.classes:
            if c.concentration.risk_level.value in ("warning", "critical"):
                top_asset_text = (
                    f" (maior ativo {c.concentration.top_asset.ticker} com {c.concentration.top_asset.weight_in_class_pct:.1f}% da classe)"
                    if c.concentration.top_asset
                    else ""
                )
                points.append(
                    f"Concentração elevada em {c.label}: risco classificado como '{c.concentration.risk_label}'{top_asset_text}."
                )

            if c.allocation.rebalance_action == RebalanceAction.BUY and c.allocation.gap_weight_pct:
                points.append(
                    f"Subalocação em {c.label}: está {abs(c.allocation.gap_weight_pct):.1f}% abaixo da meta estratégica planejada."
                )
            elif c.allocation.rebalance_action == RebalanceAction.REDUCE and c.allocation.gap_weight_pct:
                points.append(
                    f"Sobrealocação em {c.label}: ultrapassa a meta em {c.allocation.gap_weight_pct:.1f}% devido à valorização recente."
                )

            if c.fixed_income.is_applicable and c.fixed_income.maturing_next_12m_pct:
                if c.fixed_income.maturing_next_12m_pct >= 25.0:
                    points.append(
                        f"Liquidez em {c.label}: {c.fixed_income.maturing_next_12m_pct:.1f}% do valor total vence nos próximos 12 meses."
                    )

        if not points:
            points.append("Nenhum desvio crítico detectado. Todas as classes operam próximas às metas definidas.")

        return points

    def _generate_rebalancing_strategy(self, analysis: PortfolioConsolidatedAnalysisResponse) -> str:
        priority_classes = analysis.rebalance_priority_classes
        if not priority_classes:
            return (
                "A carteira está alinhada com as metas estipuladas. "
                "Para novos aportes, recomenda-se distribuir proporcionalmente conforme as metas percentuais estabelecidas."
            )

        buy_classes = [
            c.label for c in analysis.classes if c.allocation.rebalance_action == RebalanceAction.BUY
        ]
        reduce_classes = [
            c.label for c in analysis.classes if c.allocation.rebalance_action == RebalanceAction.REDUCE
        ]

        strategy_parts = []
        if buy_classes:
            strategy_parts.append(
                f"Direcionar novos aportes e proventos reinvestidos para as classes subalocadas: {', '.join(buy_classes)}."
            )
        if reduce_classes:
            strategy_parts.append(
                f"Evitar novos aportes imediatos em {', '.join(reduce_classes)}, permitindo que o crescimento das demais classes reequilibre a fatia sem necessidade de alienação forçada com tributação de IRPF."
            )

        return " ".join(strategy_parts) or (
            f"Priorizar aportes graduais em {', '.join(priority_classes)} para reduzir divergências."
        )

    def _generate_scenarios(self, analysis: PortfolioConsolidatedAnalysisResponse) -> list[ContributionScenarioDto]:
        scenarios: list[ContributionScenarioDto] = []
        priority_class = analysis.max_divergence_class or (
            analysis.rebalance_priority_classes[0] if analysis.rebalance_priority_classes else "Aporte Geral"
        )

        for amt in [1000.0, 5000.0, 10000.0]:
            scenarios.append(
                ContributionScenarioDto(
                    amount=amt,
                    description=f"Aporte estratégico de {_fmt_brl(amt)}",
                    priority_class=priority_class,
                    estimated_gap_reduction=f"Reduz a divergência em {priority_class} e eleva o score de saúde da carteira.",
                )
            )
        return scenarios

    async def explain_analysis(
        self, analysis: PortfolioConsolidatedAnalysisResponse
    ) -> PortfolioAiAnalysisResponse:
        start_time = time.perf_counter()

        posture_label, posture_summary = self._determine_posture(analysis.classes)
        strengths = self._generate_strengths(analysis)
        attention_points = self._generate_attention_points(analysis)
        rebalance_strategy = self._generate_rebalancing_strategy(analysis)
        scenarios = self._generate_scenarios(analysis)

        exec_summary = (
            f"A carteira '{analysis.portfolio_name}' possui patrimônio consolidado de "
            f"{_fmt_brl(analysis.total_value)} com Score de Alocação de {analysis.overall_health_score}/100. "
            f"Classificada com postura {posture_label.lower()}, sua prioridade imediata "
            f"é {('rebalancear ' + ', '.join(analysis.rebalance_priority_classes)) if analysis.rebalance_priority_classes else 'manter a disciplina de aportes regulares'}."
        )

        elapsed = (time.perf_counter() - start_time) * 1000

        return PortfolioAiAnalysisResponse(
            portfolio_id=analysis.portfolio_id,
            portfolio_name=analysis.portfolio_name,
            reference_date=analysis.reference_date,
            overall_health_score=analysis.overall_health_score,
            posture_label=posture_label,
            posture_summary=posture_summary,
            executive_summary=exec_summary,
            key_strengths=strengths,
            attention_points=attention_points,
            rebalancing_strategy=rebalance_strategy,
            contribution_scenarios=scenarios,
            metadata=AiExplanationMetadata(
                provider=self.provider_name,
                model=self.model_name,
                is_mock_or_deterministic=True,
                execution_time_ms=round(elapsed, 2),
            ),
        )

    async def explain_simulation(
        self,
        analysis: PortfolioConsolidatedAnalysisResponse,
        amount: float,
        allocations: list[ClassContributionAllocation],
        strategy: str = "patrimonio",
        suggested_assets: list[AssetContributionAllocation] | None = None,
    ) -> str:
        strategy_labels = {
            "patrimonio": "Acúmulo de Patrimônio",
            "proventos": "Renda Passiva & Proventos",
            "performance": "Performance & Crescimento",
        }
        strat_name = strategy_labels.get(strategy, "Acúmulo de Patrimônio")
        allocated_classes = [a.label for a in allocations if a.allocated_amount > 0]
        if not allocated_classes:
            return (
                f"Para a estratégia '{strat_name}', o aporte de {_fmt_brl(amount)} pode ser distribuído proporcionalmente "
                "entre as metas existentes, pois não há classes com desvio negativo expressivo."
            )

        top_alloc = max(allocations, key=lambda a: a.allocated_amount)
        asset_note = ""
        if suggested_assets:
            top_asset = max(suggested_assets, key=lambda a: a.suggested_amount)
            price_note = (
                f" (cotação atual {_fmt_brl(top_asset.current_price)})"
                if top_asset.current_price > 0 and top_asset.price_source != "unavailable"
                else ""
            )
            origin = "já presente na carteira" if top_asset.is_held_in_portfolio else "sugerido do catálogo"
            asset_note = (
                f" No nível de ativos, o destaque é {top_asset.ticker} ({top_asset.name}, {origin})"
                f"{price_note} com aporte sugerido de {_fmt_brl(top_asset.suggested_amount)}."
            )

        return (
            f"Estratégia: {strat_name}. Para o aporte simulado de {_fmt_brl(amount)}, "
            f"o algoritmo recomenda direcionar a maior fatia para {top_alloc.label} "
            f"({_fmt_brl(top_alloc.allocated_amount)}), elevando sua participação para {top_alloc.projected_weight_pct:.1f}% e "
            f"recompondo a distância para a meta estratégica.{asset_note}"
        )

    async def answer_question(
        self, analysis: PortfolioConsolidatedAnalysisResponse, question: str
    ) -> tuple[str, list[str]]:
        q_lower = question.lower()
        referenced_metrics: list[str] = []

        if any(w in q_lower for w in ["score", "saúde", "saude", "nota", "classificação", "classificacao"]):
            referenced_metrics.extend(["overall_health_score", "classes_analyzed_count"])
            ans = (
                f"O Score de Alocação da sua carteira é {analysis.overall_health_score}/100. "
                "Ele reflete a proximidade atual das suas posições em relação às metas percentuais definidas. "
                "Para elevar seu score, concentre os próximos aportes nas classes identificadas com desvio negativo "
                f"({', '.join(analysis.rebalance_priority_classes) if analysis.rebalance_priority_classes else 'nenhuma classe prioritária pendente'})."
            )
        elif any(w in q_lower for w in ["concentração", "concentracao", "risco", "ativo", "top"]):
            referenced_metrics.extend(["concentration.risk_level", "top_asset"])
            critical = [
                f"{c.label} ({c.concentration.top_asset.ticker if c.concentration.top_asset else 'ativo'} com {c.concentration.top_asset.weight_in_class_pct:.1f}% da classe)"
                for c in analysis.classes
                if c.concentration.top_asset and c.concentration.risk_level.value in ("warning", "critical")
            ]
            if critical:
                ans = (
                    "Identificamos pontos de atenção de concentração nas seguintes classes: "
                    + "; ".join(critical)
                    + ". Recomenda-se diversificar essas classes adicionando novos ativos qualificados antes de aumentar posição no líder."
                )
            else:
                ans = "A carteira apresenta um perfil de concentração saudável em todas as classes ativas, sem dependência excessiva de um único ativo."
        elif any(w in q_lower for w in ["aporte", "rebalancear", "rebalanceamento", "comprar", "prioridade"]):
            referenced_metrics.extend(["rebalance_priority_classes", "gap_weight_pct", "allocation.rebalance_action"])
            if analysis.rebalance_priority_classes:
                ans = (
                    f"A prioridade máxima para novos aportes é a classe {analysis.max_divergence_class or analysis.rebalance_priority_classes[0]}. "
                    "Ao alocar novos recursos nela, você reduz o gap de alocação de forma gradual, sem precisar vender ativos valorizados nem pagar IR."
                )
            else:
                ans = "Todas as classes estão equilibradas dentro das faixas aceitáveis. Você pode distribuir seus novos aportes proporcionalmente às metas cadastradas."
        elif any(w in q_lower for w in ["provento", "dividendo", "renda", "dy"]):
            referenced_metrics.extend(["income.total_proventos", "income.weighted_dy_pct"])
            income_classes = [c for c in analysis.classes if c.income.is_applicable and c.income.total_proventos > 0]
            if income_classes:
                details = [f"{c.label} (total de {_fmt_brl(c.income.total_proventos)})" for c in income_classes]
                ans = (
                    "Sua carteira possui geração de proventos ativa em: "
                    + ", ".join(details)
                    + ". O reinvestimento automático desses dividendos é uma ferramenta poderosa para acelerar o rebalanceamento natural."
                )
            else:
                ans = "Ainda não foram registrados proventos expressivos no período analisado para esta carteira."
        else:
            referenced_metrics.append("total_value")
            referenced_metrics.append("overall_health_score")
            ans = (
                f"Sua carteira consolida um patrimônio de {_fmt_brl(analysis.total_value)} "
                f"distribuído em {analysis.classes_analyzed_count} classes com score {analysis.overall_health_score}/100. "
                "Você também pode usar as abas 'Análise por Classe' e 'Análise por Ativo' para inspecionar fundamentos, preços atuais e relatórios gerenciais de cada posição."
            )

        return ans, referenced_metrics


class PortfolioAiAnalysisService:
    """Serviço da Camada de IA explicável e governada para análise da carteira ativa."""

    def __init__(
        self,
        db: AsyncSession,
        explainer: AiExplainerProvider | None = None,
    ) -> None:
        self.db = db
        self.analysis_service = PortfolioAnalysisService(db)
        self.explainer = explainer or DeterministicAuditExplainer()

    async def _load_positions_groups(
        self, portfolio_id: int, user_id: int
    ) -> list[Any]:
        try:
            canonical_positions = await get_canonical_portfolio_positions(
                self.db, portfolio_id, user_id
            )
            if isinstance(canonical_positions, list):
                return canonical_positions
            groups = getattr(canonical_positions, "groups", None)
            if isinstance(groups, list):
                return groups
        except Exception as exc:
            logger.debug("[portfolio_ai] Falha ao carregar posições canônicas: %s", exc)
        return []

    async def _load_portfolio_goals_context(self, portfolio_id: int) -> list[dict[str, Any]]:
        if not isinstance(self.db, AsyncSession):
            return []
        try:
            res = await self.db.execute(
                select(Goal).where(Goal.portfolio_id == portfolio_id, Goal.is_active.is_(True))
            )
            return [
                {
                    "name": g.name,
                    "type": str(getattr(g.goal_type, "value", g.goal_type)),
                    "target_value": float(g.target_value or 0),
                    "monthly_contribution": float(g.monthly_contribution) if g.monthly_contribution else None,
                    "target_date": g.target_date.isoformat() if g.target_date else None,
                }
                for g in res.scalars().all()
            ]
        except Exception:
            return []

    async def _resolve_catalog_price_brl(
        self, ticker: str, asset_type: str
    ) -> tuple[float | None, str | None, str]:
        """Resolve o preço atual REAL persistido no banco (convertido p/ BRL se USD).

        Retorna ``(price_brl, updated_at_iso, price_source)``.
        Nunca fabrica um valor estático quando o banco não tem cotação.
        """
        if not isinstance(self.db, AsyncSession):
            return None, None, "unavailable"

        clean_t = ticker.strip().upper()
        norm_type = _normalize_asset_type(asset_type)
        lookup_t = clean_t
        if norm_type == "TESOURO_DIRETO":
            try:
                resolved = await resolve_treasury_symbol(self.db, clean_t)
                if resolved:
                    lookup_t = resolved.strip().upper()
            except Exception:
                pass

        try:
            res = await self.db.execute(
                select(Asset).where(func.upper(Asset.ticker) == lookup_t)
            )
            candidates = list(res.scalars().all())
            db_asset = next(
                (a for a in candidates if _normalize_asset_type(a.asset_type) == norm_type),
                candidates[0] if candidates else None,
            )
            if db_asset is None:
                return None, None, "unavailable"

            raw_price: float | None = None
            updated_at_iso: str | None = None
            if db_asset.last_price is not None and float(db_asset.last_price) > 0:
                raw_price = float(db_asset.last_price)
                if db_asset.last_price_updated_at is not None:
                    updated_at_iso = db_asset.last_price_updated_at.isoformat()
            else:
                p_res = await self.db.execute(
                    select(AssetPrice)
                    .where(AssetPrice.asset_id == db_asset.id)
                    .order_by(desc(AssetPrice.timestamp))
                    .limit(1)
                )
                latest_p = p_res.scalar_one_or_none()
                if latest_p is not None and latest_p.close is not None and float(latest_p.close) > 0:
                    raw_price = float(latest_p.close)
                    if latest_p.timestamp is not None:
                        updated_at_iso = latest_p.timestamp.isoformat()

            if raw_price is None or raw_price <= 0:
                return None, None, "unavailable"

            resolved_type = _normalize_asset_type(getattr(db_asset, "asset_type", None))
            resolved_currency = getattr(db_asset, "currency", None)
            if resolved_currency:
                is_usd = str(resolved_currency).upper() == "USD"
            else:
                is_usd = resolved_type in _USD_ASSET_TYPES
            if is_usd:
                fx = await load_latest_usd_brl_rate(self.db)
                if fx is None or fx.rate <= 0:
                    return None, None, "unavailable"
                return round(raw_price * float(fx.rate), 2), updated_at_iso, "database_catalog"

            return round(raw_price, 2), updated_at_iso, "database_catalog"
        except Exception as exc:
            logger.debug("[portfolio_ai] Falha ao buscar cotação no banco para %s: %s", clean_t, exc)
            return None, None, "unavailable"

    async def get_ai_analysis(
        self, portfolio_id: int, user_id: int
    ) -> PortfolioAiAnalysisResponse:
        start_time = time.perf_counter()
        analysis = await self.analysis_service.get_portfolio_analysis(portfolio_id, user_id)
        base = await self.explainer.explain_analysis(analysis)

        if not await llm_synthesis_client.is_configured_for_db(self.db):
            return base

        groups = await self._load_positions_groups(portfolio_id, user_id)
        goals = await self._load_portfolio_goals_context(portfolio_id)
        holdings_summary: list[dict[str, Any]] = []
        for g in groups:
            for pos in _get_field(g, "positions", []) or []:
                ticker = str(_get_field(pos, "ticker", "")).upper()
                at = _normalize_asset_type(_get_field(pos, "asset_type", ""))
                cached_enr = await asset_enrichment_service.get_cached_asset_enrichment(ticker, at)
                holdings_summary.append({
                    "ticker": ticker,
                    "asset_type": at,
                    "current_price_brl": _get_field(pos, "current_price_brl") or _get_field(pos, "current_price"),
                    "average_price_brl": _get_field(pos, "average_price_brl") or _get_field(pos, "average_price"),
                    "current_value_brl": _get_field(pos, "current_value"),
                    "allocation_pct": _get_field(pos, "allocation_pct"),
                    "variation_pct": _get_field(pos, "variation_percent"),
                    "proventos_brl": _get_field(pos, "proventos"),
                    "fundamentals": _extract_fundamentals_highlights(cached_enr),
                })

        system_prompt = (
            "Você é o Analista Quantitativo e Fundamentalista de IA do SGI v2. "
            "Responda SEMPRE em JSON válido com as chaves: executive_summary (string), "
            "key_strengths (list[str], 3-5 itens), attention_points (list[str], 2-5 itens), "
            "rebalancing_strategy (string). "
            "REGRAS INVIOLÁVEIS: Use EXCLUSIVAMENTE os ativos, preços atuais, métricas, metas e "
            "fundamentos fornecidos no JSON abaixo. Nunca invente preços, nunca sugira ativos com "
            "preços não fornecidos, nunca dê recomendação direta de compra/venda."
        )
        user_prompt = json.dumps(
            {
                "portfolio": {
                    "name": analysis.portfolio_name,
                    "total_value_brl": analysis.total_value,
                    "health_score": analysis.overall_health_score,
                    "posture": base.posture_label,
                    "rebalance_priority_classes": analysis.rebalance_priority_classes,
                },
                "classes": [
                    {
                        "label": c.label,
                        "asset_type": c.asset_type,
                        "current_value_brl": c.allocation.current_value,
                        "current_weight_pct": c.allocation.current_weight_pct,
                        "target_weight_pct": c.allocation.target_weight_pct,
                        "gap_weight_pct": c.allocation.gap_weight_pct,
                        "concentration_risk": c.concentration.risk_label,
                        "top_asset": c.concentration.top_asset.ticker if c.concentration.top_asset else None,
                        "proventos_brl": c.income.total_proventos,
                    }
                    for c in analysis.classes
                ],
                "holdings": holdings_summary[:40],
                "goals": goals[:10],
            },
            ensure_ascii=False,
        )

        llm_res = await llm_synthesis_client.synthesize_text(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            max_tokens=900,
            expect_json=True,
            context_label=f"portfolio:{portfolio_id}",
            db=self.db,
        )
        if llm_res and llm_res.parsed_json:
            pj = llm_res.parsed_json
            elapsed = (time.perf_counter() - start_time) * 1000
            return base.model_copy(
                update={
                    "executive_summary": str(pj.get("executive_summary") or base.executive_summary),
                    "key_strengths": [str(x) for x in pj.get("key_strengths", base.key_strengths) if x] or base.key_strengths,
                    "attention_points": [str(x) for x in pj.get("attention_points", base.attention_points) if x] or base.attention_points,
                    "rebalancing_strategy": str(pj.get("rebalancing_strategy") or base.rebalancing_strategy),
                    "metadata": AiExplanationMetadata(
                        provider=llm_res.provider,
                        model=llm_res.model,
                        is_mock_or_deterministic=False,
                        execution_time_ms=round(elapsed, 2),
                    ),
                }
            )
        return base

    async def get_class_ai_analysis(
        self, portfolio_id: int, user_id: int, asset_type: str
    ) -> PortfolioClassAiAnalysisResponse:
        """Análise detalhada por classe da carteira ativa com dados do banco e relatórios."""
        start_time = time.perf_counter()
        analysis = await self.analysis_service.get_portfolio_analysis(portfolio_id, user_id)
        norm_requested = _normalize_asset_type(asset_type)

        class_detail = next(
            (c for c in analysis.classes if _normalize_asset_type(c.asset_type) == norm_requested),
            None,
        )
        if class_detail is None:
            raise ValueError(f"Classe '{asset_type}' não encontrada na carteira ativa.")

        groups = await self._load_positions_groups(portfolio_id, user_id)
        matching_positions: list[Any] = []
        for g in groups:
            g_type = _group_asset_type(g)
            if g_type == norm_requested:
                matching_positions.extend(_get_field(g, "positions", []) or [])

        class_total_val = float(class_detail.allocation.current_value or 0.0)
        portfolio_total_val = float(analysis.total_value or 0.0)

        asset_snapshots: list[PortfolioClassAssetSnapshot] = []
        reports_available = 0
        for pos in matching_positions:
            ticker = str(_get_field(pos, "ticker", "")).strip().upper()
            pos_type = _normalize_asset_type(_get_field(pos, "asset_type", norm_requested))
            qty = float(_get_field(pos, "quantity", 0.0) or 0.0)
            avg_brl = float(
                _get_field(pos, "average_price_brl")
                if _get_field(pos, "average_price_brl") is not None
                else (_get_field(pos, "average_price") or 0.0)
            )
            cur_brl_raw = _get_field(pos, "current_price_brl")
            cur_native_raw = _get_field(pos, "current_price")
            cur_brl = float(cur_brl_raw) if cur_brl_raw is not None else (
                float(cur_native_raw) if cur_native_raw is not None and not _get_field(pos, "is_usd") else None
            )
            cur_native = float(cur_native_raw) if cur_native_raw is not None else cur_brl
            inv_val = float(_get_field(pos, "invested_value", 0.0) or 0.0)
            cur_val = float(_get_field(pos, "current_value") if _get_field(pos, "current_value") is not None else inv_val)
            var_pct_raw = _get_field(pos, "variation_percent")
            var_pct = float(var_pct_raw) if var_pct_raw is not None else None
            divs = float(_get_field(pos, "proventos", 0.0) or 0.0)
            w_class = (cur_val / class_total_val * 100.0) if class_total_val > 0 else 0.0
            w_port = (cur_val / portfolio_total_val * 100.0) if portfolio_total_val > 0 else 0.0

            enrichment = await asset_enrichment_service.get_cached_asset_enrichment(ticker, pos_type)
            rep_payload = await asset_reports_and_news_service.get_cached_reports_and_news(
                ticker, asset_type=pos_type, enrichment=enrichment
            )
            reports_list = (rep_payload or {}).get("reports") or []
            latest_rep = reports_list[0] if reports_list else None
            has_rep = bool(latest_rep)
            if has_rep:
                reports_available += 1

            asset_snapshots.append(
                PortfolioClassAssetSnapshot(
                    ticker=ticker,
                    name=str(_get_field(pos, "asset_label") or ticker),
                    asset_type=pos_type,
                    currency=str(_get_field(pos, "currency", "BRL") or "BRL").upper(),
                    quantity=round(qty, 8),
                    average_price_brl=round(avg_brl, 2),
                    current_price_brl=round(cur_brl, 2) if cur_brl is not None else None,
                    current_price_native=round(cur_native, 2) if cur_native is not None else None,
                    quote_updated_at=_get_field(pos, "quote_updated_at"),
                    invested_value=round(inv_val, 2),
                    current_value=round(cur_val, 2),
                    variation_pct=round(var_pct, 2) if var_pct is not None else None,
                    weight_in_class_pct=round(w_class, 2),
                    weight_in_portfolio_pct=round(w_port, 2),
                    dividends_received=round(divs, 2),
                    fundamentals_highlights=_extract_fundamentals_highlights(enrichment),
                    has_management_report=has_rep,
                    latest_report_title=latest_rep.get("title") if isinstance(latest_rep, dict) else None,
                    latest_report_date=(
                        latest_rep.get("reference_date") or latest_rep.get("delivery_date")
                        if isinstance(latest_rep, dict)
                        else None
                    ),
                )
            )

        asset_snapshots.sort(key=lambda a: a.current_value, reverse=True)

        # Síntese determinística ancorada na classe e nos ativos reais
        strengths: list[str] = []
        attention: list[str] = []
        if class_detail.concentration.risk_level.value in ("low", "balanced"):
            strengths.append(
                f"Boa diversificação interna em {class_detail.label} ({len(asset_snapshots)} ativo(s) em custódia)."
            )
        else:
            top = class_detail.concentration.top_asset
            if top:
                attention.append(
                    f"Alta concentração em {top.ticker} ({top.weight_in_class_pct:.1f}% da classe)."
                )

        if class_detail.income.is_applicable and class_detail.income.total_proventos > 0:
            strengths.append(
                f"Geração acumulada de {_fmt_brl(class_detail.income.total_proventos)} em proventos nesta classe."
            )

        winners = [a for a in asset_snapshots if (a.variation_pct or 0.0) > 5.0]
        laggards = [a for a in asset_snapshots if (a.variation_pct or 0.0) < -10.0]
        if winners:
            strengths.append(
                "Destaques de valorização na classe: "
                + ", ".join(f"{a.ticker} ({a.variation_pct:+.1f}%)" for a in winners[:3])
                + "."
            )
        if laggards:
            attention.append(
                "Ativos negociando abaixo do preço médio (revisar fundamentos e relatórios): "
                + ", ".join(f"{a.ticker} ({a.variation_pct:+.1f}%)" for a in laggards[:3])
                + "."
            )

        gap = class_detail.allocation.gap_weight_pct
        if class_detail.allocation.rebalance_action == RebalanceAction.BUY and gap:
            action_plan = (
                f"{class_detail.label} está {abs(gap):.1f}% abaixo da meta ({class_detail.allocation.target_weight_pct:.1f}%). "
                "Priorize novos aportes nos ativos com fundamentos sólidos e menor concentração relativa na classe."
            )
        elif class_detail.allocation.rebalance_action == RebalanceAction.REDUCE and gap:
            action_plan = (
                f"{class_detail.label} está {abs(gap):.1f}% acima da meta ({class_detail.allocation.target_weight_pct:.1f}%). "
                "Direcione aportes futuros para outras classes subalocadas antes de aumentar exposição aqui."
            )
        else:
            action_plan = (
                f"{class_detail.label} opera próxima à alocação-alvo; acompanhe os relatórios gerenciais e "
                "mantenha aportes proporcionais nos ativos com melhores múltiplos."
            )

        reports_cov = (
            f"{reports_available} de {len(asset_snapshots)} ativo(s) da classe possuem relatórios regulatórios/gerenciais (CVM/B3) em cache para confronto imediato."
            if asset_snapshots
            else "Nenhum ativo em custódia nesta classe."
        )
        exec_summary = (
            f"A classe {class_detail.label} soma {_fmt_brl(class_total_val)} "
            f"({class_detail.allocation.current_weight_pct:.1f}% da carteira ativa), distribuídos em "
            f"{len(asset_snapshots)} ativo(s), com score de saúde {class_detail.health_score}/100. {reports_cov}"
        )

        provider = "sgi-audit-explainer-v1"
        model = "deterministic-rule-engine"
        is_det = True

        if asset_snapshots and await llm_synthesis_client.is_configured_for_db(self.db):
            llm_res = await llm_synthesis_client.synthesize_text(
                db=self.db,
                system_prompt=(
                    "Você é o Analista de Classe de Ativos do SGI v2. Retorne JSON válido com as chaves: "
                    "executive_summary (string), key_strengths (list[str]), attention_points (list[str]), "
                    "action_plan (string). Use SOMENTE os ativos, preços atuais, fundamentos e relatórios fornecidos. "
                    "Nunca invente preços ou ativos."
                ),
                user_prompt=json.dumps(
                    {
                        "portfolio": analysis.portfolio_name,
                        "class": {
                            "label": class_detail.label,
                            "asset_type": norm_requested,
                            "current_value_brl": class_total_val,
                            "current_weight_pct": class_detail.allocation.current_weight_pct,
                            "target_weight_pct": class_detail.allocation.target_weight_pct,
                            "gap_weight_pct": gap,
                            "health_score": class_detail.health_score,
                        },
                        "assets": [a.model_dump() for a in asset_snapshots[:25]],
                    },
                    ensure_ascii=False,
                ),
                max_tokens=800,
                expect_json=True,
                context_label=f"class:{portfolio_id}:{norm_requested}",
            )
            if llm_res and llm_res.parsed_json:
                pj = llm_res.parsed_json
                exec_summary = str(pj.get("executive_summary") or exec_summary)
                strengths = [str(x) for x in pj.get("key_strengths", strengths) if x] or strengths
                attention = [str(x) for x in pj.get("attention_points", attention) if x] or attention
                action_plan = str(pj.get("action_plan") or action_plan)
                provider = llm_res.provider
                model = llm_res.model
                is_det = False

        elapsed = (time.perf_counter() - start_time) * 1000
        return PortfolioClassAiAnalysisResponse(
            portfolio_id=portfolio_id,
            portfolio_name=analysis.portfolio_name,
            asset_type=norm_requested,
            label=class_detail.label,
            reference_date=analysis.reference_date,
            health_score=class_detail.health_score,
            current_value=round(class_total_val, 2),
            current_weight_pct=class_detail.allocation.current_weight_pct,
            target_weight_pct=class_detail.allocation.target_weight_pct,
            gap_weight_pct=gap,
            rebalance_action=class_detail.allocation.rebalance_action.value,
            executive_summary=exec_summary,
            key_strengths=strengths or [f"Classe {class_detail.label} ativa e monitorada."],
            attention_points=attention or ["Sem alertas críticos detectados nesta classe."],
            action_plan=action_plan,
            reports_coverage_summary=reports_cov,
            assets=asset_snapshots,
            metadata=AiExplanationMetadata(
                provider=provider,
                model=model,
                is_mock_or_deterministic=is_det,
                execution_time_ms=round(elapsed, 2),
            ),
        )

    async def get_asset_ai_analysis(
        self, portfolio_id: int, user_id: int, ticker: str
    ) -> PortfolioAssetAiAnalysisResponse:
        """Análise profunda de um ativo específico da carteira ativa (posição + banco + relatórios gerenciais)."""
        start_time = time.perf_counter()
        clean_ticker = ticker.strip().upper()
        analysis = await self.analysis_service.get_portfolio_analysis(portfolio_id, user_id)
        groups = await self._load_positions_groups(portfolio_id, user_id)

        target_group = None
        target_pos = None
        for g in groups:
            for pos in _get_field(g, "positions", []) or []:
                if str(_get_field(pos, "ticker", "")).strip().upper() == clean_ticker:
                    target_group = g
                    target_pos = pos
                    break
            if target_pos is not None:
                break

        if target_pos is None or target_group is None:
            raise ValueError(f"Ativo '{clean_ticker}' não encontrado nas posições abertas da carteira ativa.")

        pos_type = _normalize_asset_type(_get_field(target_pos, "asset_type", "ACAO"))
        currency = str(_get_field(target_pos, "currency", "BRL") or "BRL").upper()
        qty = float(_get_field(target_pos, "quantity", 0.0) or 0.0)
        avg_brl = float(
            _get_field(target_pos, "average_price_brl")
            if _get_field(target_pos, "average_price_brl") is not None
            else (_get_field(target_pos, "average_price") or 0.0)
        )
        cur_brl_raw = _get_field(target_pos, "current_price_brl")
        cur_native_raw = _get_field(target_pos, "current_price")
        cur_brl = float(cur_brl_raw) if cur_brl_raw is not None else (
            float(cur_native_raw) if cur_native_raw is not None and currency == "BRL" else None
        )
        cur_native = float(cur_native_raw) if cur_native_raw is not None else cur_brl
        inv_val = float(_get_field(target_pos, "invested_value", 0.0) or 0.0)
        cur_val = float(_get_field(target_pos, "current_value") if _get_field(target_pos, "current_value") is not None else inv_val)
        var_val = round(cur_val - inv_val, 2)
        var_pct = round((var_val / inv_val * 100.0), 2) if inv_val > 0 else None
        divs = float(_get_field(target_pos, "proventos", 0.0) or 0.0)

        grp_total = float(_get_field(target_group, "total_value", 0.0) or 0.0)
        port_total = float(analysis.total_value or 0.0)
        w_class = round((cur_val / grp_total * 100.0), 2) if grp_total > 0 else 0.0
        w_port = round((cur_val / port_total * 100.0), 2) if port_total > 0 else 0.0

        class_detail = next(
            (c for c in analysis.classes if _normalize_asset_type(c.asset_type) == pos_type),
            None,
        )
        class_label = class_detail.label if class_detail else str(_get_field(target_group, "label") or pos_type)
        class_cur_w = class_detail.allocation.current_weight_pct if class_detail else 0.0
        class_tgt_w = class_detail.allocation.target_weight_pct if class_detail else None

        # Dados persistidos do ativo no banco (Asset, AssetPrice, AssetDividend)
        asset_name = str(_get_field(target_pos, "asset_label") or clean_ticker)
        price_history: list[dict[str, Any]] = []
        dividends_list: list[dict[str, Any]] = []
        db_last_price = cur_native

        if isinstance(self.db, AsyncSession):
            a_res = await self.db.execute(
                select(Asset).where(func.upper(Asset.ticker) == clean_ticker)
            )
            a_candidates = list(a_res.scalars().all())
            db_asset = next(
                (a for a in a_candidates if _normalize_asset_type(a.asset_type) == pos_type),
                a_candidates[0] if a_candidates else None,
            )
            if db_asset is not None:
                if db_asset.name:
                    asset_name = str(db_asset.name)
                if db_asset.last_price is not None and float(db_asset.last_price) > 0:
                    db_last_price = float(db_asset.last_price)

                p_res = await self.db.execute(
                    select(AssetPrice.timestamp, AssetPrice.close)
                    .where(AssetPrice.asset_id == db_asset.id)
                    .order_by(desc(AssetPrice.timestamp))
                    .limit(400)
                )
                seen_days: dict[str, dict[str, Any]] = {}
                for ts, close in reversed(p_res.all()):
                    if close is None or float(close) <= 0:
                        continue
                    day_key = ts.date().isoformat()
                    seen_days[day_key] = {"date": day_key, "close": float(close)}
                price_history = list(seen_days.values())[-365:]

                d_res = await self.db.execute(
                    select(AssetDividend)
                    .where(AssetDividend.asset_id == db_asset.id)
                    .order_by(desc(AssetDividend.ex_date))
                    .limit(100)
                )
                dividends_list = [
                    {
                        "payment_date": d.payment_date.isoformat() if d.payment_date else None,
                        "ex_date": d.ex_date.isoformat() if d.ex_date else None,
                        "record_date": d.record_date.isoformat() if d.record_date else None,
                        "value_per_unit": float(d.value_per_unit or 0),
                        "dividend_type": str(getattr(d.dividend_type, "value", d.dividend_type) or ""),
                    }
                    for d in d_res.scalars().all()
                ]

        # Enriquecimento (cache-only) e Relatórios Gerenciais / Notícias (cache-only + refresh assíncrono em miss)
        enrichment = await asset_enrichment_service.get_cached_asset_enrichment(clean_ticker, pos_type) or {}
        rep_payload = await asset_reports_and_news_service.get_cached_reports_and_news(
            clean_ticker, asset_type=pos_type, enrichment=enrichment
        )
        if rep_payload is None:
            reports_refresh_pending = True
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(
                    asset_reports_and_news_service.get_reports_and_news(
                        clean_ticker,
                        asset_type=pos_type,
                        enrichment=enrichment,
                    )
                )
            except RuntimeError:
                pass
            rep_payload = {}
        else:
            reports_refresh_pending = bool(rep_payload.get("refresh_pending"))

        reports = list(rep_payload.get("reports") or [])
        latest_report_excerpt = rep_payload.get("latest_report_excerpt")
        news = list(rep_payload.get("news") or [])

        # Reaproveita o motor especializado de confronto de fundamentos + Relatório Gerencial
        asset_eval = await asset_ai_analysis_service.analyze_asset(
            asset={
                "ticker": clean_ticker,
                "name": asset_name,
                "asset_type": pos_type,
                "currency": currency,
                "last_price": db_last_price,
            },
            enrichment=enrichment,
            price_history=price_history,
            dividends=dividends_list,
            reports=reports,
            latest_report_excerpt=latest_report_excerpt,
            news=news,
            db=self.db,
        )

        # Análise de aderência do ativo dentro da carteira ativa
        fit_parts: list[str] = [
            f"{clean_ticker} representa {w_port:.1f}% do patrimônio total ({_fmt_brl(cur_val)}) "
            f"e {w_class:.1f}% da classe {class_label}."
        ]
        if w_class >= 35.0:
            fit_parts.append(
                "A participação dentro da classe está concentrada; novos aportes merecem cautela para evitar dependência excessiva de um único emissor."
            )
        else:
            fit_parts.append("O peso do ativo dentro da classe mantém exposição equilibrada.")
        if var_pct is not None:
            if var_pct < -5.0:
                fit_parts.append(
                    f"Posição acumula recuo de {var_pct:+.1f}% frente ao PM ({_fmt_brl(avg_brl)}); confronte os múltiplos e o relatório gerencial para diferenciar desconto temporário de deterioração."
                )
            elif var_pct > 10.0:
                fit_parts.append(
                    f"Posição acumula valorização de {var_pct:+.1f}% frente ao PM ({_fmt_brl(avg_brl)}), contribuindo positivamente para o resultado patrimonial."
                )
        if class_tgt_w is not None:
            diff_w = class_cur_w - class_tgt_w
            if diff_w < -1.0:
                fit_parts.append(
                    f"A classe {class_label} está {abs(diff_w):.1f}% abaixo da meta ({class_tgt_w:.1f}%), favorecendo aportes graduais se a tese permanecer íntegra."
                )
            elif diff_w > 1.0:
                fit_parts.append(
                    f"A classe {class_label} já supera a meta em {diff_w:.1f}%, sugerindo segurar novos aportes neste ativo por ora."
                )
        portfolio_fit = " ".join(fit_parts)

        exec_summary = str(asset_eval["executive_summary"])
        strengths = list(asset_eval["strengths"])
        attention_points = list(asset_eval["attention_points"])
        report_confrontation = list(asset_eval["report_confrontation"])
        fundamentals_highlights = _extract_fundamentals_highlights(enrichment)

        provider = "sgi-audit-explainer-v1"
        model = "deterministic-rule-engine"
        is_det = True

        if await llm_synthesis_client.is_configured_for_db(self.db):
            llm_res = await llm_synthesis_client.synthesize_text(
                db=self.db,
                system_prompt=(
                    "Você é o Analista Fundamentalista e de Relatórios Gerenciais de IA do SGI v2. "
                    "Retorne JSON válido com as chaves: executive_summary (string densa de 1-2 parágrafos), "
                    "portfolio_fit_analysis (string), strengths (list[str]), attention_points (list[str]), "
                    "report_confrontation (list[str]). "
                    "Confronte a posição real na carteira, os indicadores do banco, a tendência de preço, "
                    "os proventos e o trecho do último Relatório Gerencial / ITR / DFP (quando disponível). "
                    "Nunca invente números, preços ou trechos de relatório ausentes; nunca dê recomendação direta de compra/venda."
                ),
                user_prompt=json.dumps(
                    {
                        "asset": {
                            "ticker": clean_ticker,
                            "name": asset_name,
                            "asset_type": pos_type,
                            "currency": currency,
                            "current_price_brl": cur_brl,
                            "current_price_native": cur_native,
                            "quote_updated_at": _get_field(target_pos, "quote_updated_at"),
                        },
                        "portfolio_position": {
                            "quantity": qty,
                            "average_price_brl": avg_brl,
                            "invested_value_brl": inv_val,
                            "current_value_brl": cur_val,
                            "variation_pct": var_pct,
                            "dividends_received_brl": divs,
                            "weight_in_class_pct": w_class,
                            "weight_in_portfolio_pct": w_port,
                            "class_label": class_label,
                            "class_current_weight_pct": class_cur_w,
                            "class_target_weight_pct": class_tgt_w,
                        },
                        "fundamentals_highlights": fundamentals_highlights,
                        "price_trend": asset_eval["price_trend"],
                        "dividend_outlook": asset_eval["dividend_outlook"],
                        "preliminary_confrontation": report_confrontation,
                        "latest_management_report": {
                            "title": (latest_report_excerpt or {}).get("title") or (reports[0].get("title") if reports else None),
                            "reference_date": (latest_report_excerpt or {}).get("reference_date") or (reports[0].get("reference_date") if reports else None),
                            "excerpt": str((latest_report_excerpt or {}).get("excerpt") or "")[:2400] or None,
                        },
                        "recent_news": [n.get("title") for n in news[:5] if isinstance(n, dict) and n.get("title")],
                    },
                    ensure_ascii=False,
                ),
                max_tokens=950,
                expect_json=True,
                context_label=f"asset:{portfolio_id}:{clean_ticker}",
            )
            if llm_res and llm_res.parsed_json:
                pj = llm_res.parsed_json
                exec_summary = str(pj.get("executive_summary") or exec_summary)
                portfolio_fit = str(pj.get("portfolio_fit_analysis") or portfolio_fit)
                strengths = [str(x) for x in pj.get("strengths", strengths) if x] or strengths
                attention_points = [str(x) for x in pj.get("attention_points", attention_points) if x] or attention_points
                report_confrontation = [str(x) for x in pj.get("report_confrontation", report_confrontation) if x] or report_confrontation
                provider = llm_res.provider
                model = llm_res.model
                is_det = False

        elapsed = (time.perf_counter() - start_time) * 1000
        return PortfolioAssetAiAnalysisResponse(
            portfolio_id=portfolio_id,
            portfolio_name=analysis.portfolio_name,
            ticker=clean_ticker,
            name=asset_name,
            asset_type=pos_type,
            currency=currency,
            reference_date=analysis.reference_date,
            score=int(asset_eval["score"]),
            verdict_label=str(asset_eval["verdict_label"]),
            position=PortfolioAssetPositionSummary(
                is_held=True,
                quantity=round(qty, 8),
                average_price_brl=round(avg_brl, 2),
                current_price_brl=round(cur_brl, 2) if cur_brl is not None else None,
                current_price_native=round(cur_native, 2) if cur_native is not None else None,
                currency=currency,
                quote_updated_at=_get_field(target_pos, "quote_updated_at"),
                invested_value=round(inv_val, 2),
                current_value=round(cur_val, 2),
                variation_value=var_val,
                variation_pct=var_pct,
                dividends_received=round(divs, 2),
                weight_in_class_pct=w_class,
                weight_in_portfolio_pct=w_port,
                class_label=class_label,
                class_current_weight_pct=class_cur_w,
                class_target_weight_pct=class_tgt_w,
            ),
            executive_summary=exec_summary,
            portfolio_fit_analysis=portfolio_fit,
            strengths=strengths,
            attention_points=attention_points,
            report_confrontation=report_confrontation,
            fundamentals_highlights=fundamentals_highlights,
            price_trend=asset_eval["price_trend"],
            dividend_outlook=asset_eval["dividend_outlook"],
            latest_report_referenced=asset_eval.get("latest_report_referenced"),
            reports_count=len(reports),
            news_count=len(news),
            reports_refresh_pending=reports_refresh_pending,
            metadata=AiExplanationMetadata(
                provider=provider,
                model=model,
                is_mock_or_deterministic=is_det,
                execution_time_ms=round(elapsed, 2),
            ),
        )

    async def simulate_contribution(
        self, portfolio_id: int, user_id: int, amount: float, strategy: str = "patrimonio"
    ) -> ContributionSimulationResponse:
        start_time = time.perf_counter()
        analysis = await self.analysis_service.get_portfolio_analysis(portfolio_id, user_id)

        current_total = analysis.total_value
        projected_total = current_total + amount

        if not analysis.classes:
            elapsed = (time.perf_counter() - start_time) * 1000
            return ContributionSimulationResponse(
                portfolio_id=portfolio_id,
                contribution_amount=amount,
                strategy=strategy,
                current_total_value=0.0,
                projected_total_value=amount,
                suggested_allocations=[],
                suggested_assets=[],
                overall_impact_summary=(
                    "A carteira não possui ativos nem metas de distribuição cadastradas. "
                    "Configure as metas em Configurações > Distribuição para simular aportes inteligentes."
                ),
                metadata=AiExplanationMetadata(
                    provider=getattr(self.explainer, "provider_name", "sgi-audit-explainer-v1"),
                    model=getattr(self.explainer, "model_name", "deterministic-rule-engine"),
                    is_mock_or_deterministic=True,
                    execution_time_ms=round(elapsed, 2),
                ),
            )

        deficit_classes: list[tuple[ClassAnalysisDetail, float]] = []
        for c in analysis.classes:
            target_val = c.allocation.target_value
            if target_val is not None:
                ideal_in_projected = projected_total * ((c.allocation.target_weight_pct or 0.0) / 100.0)
                deficit = ideal_in_projected - c.allocation.current_value
                if deficit > 0:
                    deficit_classes.append((c, deficit))

        allocations: list[ClassContributionAllocation] = []
        total_deficit = sum(d for _, d in deficit_classes)

        assigned_amounts: dict[str, float] = {}
        if total_deficit > 0:
            for c, defic in deficit_classes:
                share = (defic / total_deficit) * amount
                assigned_amounts[c.asset_type] = round(share, 2)
        else:
            for c in analysis.classes:
                target_pct = c.allocation.target_weight_pct or c.allocation.current_weight_pct
                share = (target_pct / 100.0) * amount
                assigned_amounts[c.asset_type] = round(share, 2)

        allocated_sum = sum(assigned_amounts.values())
        diff = round(amount - allocated_sum, 2)
        if diff != 0 and assigned_amounts:
            max_key = max(assigned_amounts, key=lambda k: assigned_amounts[k])
            assigned_amounts[max_key] = round(assigned_amounts[max_key] + diff, 2)

        for c in analysis.classes:
            alloc_amt = assigned_amounts.get(c.asset_type, 0.0)
            proj_val = c.allocation.current_value + alloc_amt
            proj_pct = (proj_val / projected_total) * 100.0 if projected_total > 0 else 0.0

            if alloc_amt > 0:
                explanation = f"Recebe {_fmt_brl(alloc_amt)} para aproximar a fatia da meta ({proj_pct:.1f}%)."
            else:
                explanation = "Sem alocação adicional nesta simulação; classe já opera acima ou dentro da meta."

            allocations.append(
                ClassContributionAllocation(
                    asset_type=c.asset_type,
                    label=c.label,
                    current_value=c.allocation.current_value,
                    current_weight_pct=c.allocation.current_weight_pct,
                    target_weight_pct=c.allocation.target_weight_pct,
                    allocated_amount=alloc_amt,
                    projected_value=round(proj_val, 2),
                    projected_weight_pct=round(proj_pct, 2),
                    action_explanation=explanation,
                )
            )

        # Carrega corretamente as posições abertas da carteira ativa (list[dict] ou mock .groups)
        groups = await self._load_positions_groups(portfolio_id, user_id)
        positions_by_type: dict[str, list[Any]] = {}
        for g in groups:
            norm_t = _group_asset_type(g)
            positions_by_type.setdefault(norm_t, []).extend(_get_field(g, "positions", []) or [])

        suggested_assets: list[AssetContributionAllocation] = []
        for alloc in allocations:
            if alloc.allocated_amount <= 0:
                continue

            class_type = _normalize_asset_type(alloc.asset_type)
            class_amt = alloc.allocated_amount
            pos_list = positions_by_type.get(class_type, [])

            if pos_list:
                if strategy == "proventos":
                    sorted_pos = sorted(
                        pos_list,
                        key=lambda p: (
                            float(_get_field(p, "proventos") or _get_field(p, "received_dividends") or 0.0),
                            float(_get_field(p, "current_value") or _get_field(p, "invested_value") or 0.0),
                        ),
                        reverse=True,
                    )
                elif strategy == "performance":
                    sorted_pos = sorted(
                        pos_list,
                        key=lambda p: (
                            float(
                                _get_field(p, "variation_percent")
                                if _get_field(p, "variation_percent") is not None
                                else (_get_field(p, "variation_pct") or 0.0)
                            ),
                            float(_get_field(p, "variation_value") or _get_field(p, "capital_result_value") or 0.0),
                        ),
                        reverse=True,
                    )
                else:  # patrimonio: prioriza menor participação para reduzir concentração
                    sorted_pos = sorted(
                        pos_list,
                        key=lambda p: float(
                            _get_field(p, "current_value")
                            if _get_field(p, "current_value") is not None
                            else (_get_field(p, "invested_value") or 0.0)
                        ),
                    )

                if len(sorted_pos) == 1 or class_amt < 1000.0:
                    chosen = [(sorted_pos[0], class_amt)]
                else:
                    chosen = [
                        (sorted_pos[0], round(class_amt * 0.6, 2)),
                        (sorted_pos[1], round(class_amt * 0.4, 2)),
                    ]

                for p, p_amt in chosen:
                    p_ticker = str(_get_field(p, "ticker", "")).strip().upper()
                    p_name = str(_get_field(p, "asset_label") or p_ticker)
                    p_qty = float(_get_field(p, "quantity", 0.0) or 0.0)
                    raw_currency = _get_field(p, "currency", "BRL")
                    p_currency = raw_currency.upper() if isinstance(raw_currency, str) and raw_currency else "BRL"
                    raw_updated_at = _get_field(p, "quote_updated_at")
                    p_updated_at = raw_updated_at if isinstance(raw_updated_at, str) else None

                    # Sempre usa o preço REAL em BRL da posição (ou busca no catálogo se ausente)
                    raw_price_brl = _get_field(p, "current_price_brl")
                    if not isinstance(raw_price_brl, (int, float)):
                        raw_price_brl = None
                    raw_is_usd = _get_field(p, "is_usd") is True
                    if raw_price_brl is None and not raw_is_usd:
                        candidate_p = _get_field(p, "current_price")
                        if isinstance(candidate_p, (int, float)):
                            raw_price_brl = candidate_p

                    price_source = "portfolio_position"
                    if raw_price_brl is not None and float(raw_price_brl) > 0:
                        cur_p = float(raw_price_brl)
                    else:
                        db_p, db_ts, db_src = await self._resolve_catalog_price_brl(p_ticker, class_type)
                        if db_p is not None and db_p > 0:
                            cur_p = db_p
                            p_updated_at = p_updated_at or db_ts
                            price_source = db_src
                        else:
                            cur_p = 0.0
                            price_source = "unavailable"

                    cur_val = float(
                        _get_field(p, "current_value")
                        if _get_field(p, "current_value") is not None
                        else (_get_field(p, "invested_value") or 0.0)
                    )
                    sug_qty = round(p_amt / cur_p, 4) if cur_p > 0 else 0.0

                    if strategy == "proventos":
                        prov_val = float(_get_field(p, "proventos") or _get_field(p, "received_dividends") or 0.0)
                        reason = f"Foco em Proventos: ativo já em carteira com {_fmt_brl(prov_val)} recebidos."
                    elif strategy == "performance":
                        var_val = float(
                            _get_field(p, "variation_percent")
                            if _get_field(p, "variation_percent") is not None
                            else (_get_field(p, "variation_pct") or 0.0)
                        )
                        reason = f"Foco em Performance: ativo em carteira com destaque de valorização ({var_val:+.1f}%)."
                    else:
                        reason = f"Acúmulo de Patrimônio: menor peso atual na classe ({p_ticker}), equilibrando a concentração."

                    suggested_assets.append(
                        AssetContributionAllocation(
                            ticker=p_ticker,
                            name=p_name,
                            asset_type=alloc.asset_type,
                            current_quantity=round(p_qty, 8),
                            current_price=round(cur_p, 2),
                            current_value=round(cur_val, 2),
                            suggested_amount=round(p_amt, 2),
                            suggested_quantity=sug_qty,
                            reason=reason,
                            price_source=price_source,
                            price_updated_at=p_updated_at,
                            is_held_in_portfolio=True,
                            currency=p_currency,
                        )
                    )
            else:
                class_refs = REFERENCE_ASSETS.get(class_type, {})
                strategy_names = {
                    "patrimonio": "Acúmulo de Patrimônio",
                    "proventos": "Foco em Proventos",
                    "performance": "Foco em Performance",
                }
                strat_display = strategy_names.get(strategy, "Acúmulo de Patrimônio")
                strategy_refs = class_refs.get(strategy) or class_refs.get("patrimonio") or [
                    (f"{class_type}-REF", f"Ativo de Referência {alloc.label}", f"{strat_display}: ativo sugerido para iniciar posição.")
                ]
                ref_ticker, ref_name, ref_reason = strategy_refs[0]
                ref_price_brl, ref_updated_at, ref_price_source = await self._resolve_catalog_price_brl(
                    ref_ticker, class_type
                )
                effective_price = ref_price_brl if (ref_price_brl is not None and ref_price_brl > 0) else 0.0
                sug_qty = round(class_amt / effective_price, 4) if effective_price > 0 else 0.0

                suggested_assets.append(
                    AssetContributionAllocation(
                        ticker=ref_ticker,
                        name=ref_name,
                        asset_type=alloc.asset_type,
                        current_quantity=0.0,
                        current_price=round(effective_price, 2),
                        current_value=0.0,
                        suggested_amount=round(class_amt, 2),
                        suggested_quantity=sug_qty,
                        reason=ref_reason,
                        price_source=ref_price_source,
                        price_updated_at=ref_updated_at,
                        is_held_in_portfolio=False,
                        currency="BRL",
                    )
                )

        if suggested_assets:
            total_asset_amt = sum(a.suggested_amount for a in suggested_assets)
            diff_assets = round(amount - total_asset_amt, 2)
            if diff_assets != 0:
                suggested_assets[0].suggested_amount = round(suggested_assets[0].suggested_amount + diff_assets, 2)

        impact_summary = await self.explainer.explain_simulation(
            analysis, amount, allocations, strategy=strategy, suggested_assets=suggested_assets
        )
        sim_provider = getattr(self.explainer, "provider_name", "sgi-audit-explainer-v1")
        sim_model = getattr(self.explainer, "model_name", "deterministic-rule-engine")
        sim_is_det = True

        if await llm_synthesis_client.is_configured_for_db(self.db):
            try:
                llm_sim = await llm_synthesis_client.synthesize_text(
                    db=self.db,
                    system_prompt=(
                        "Você é o Assistente de Rebalanceamento do SGI v2. Em Português do Brasil, "
                        "escreva um resumo executivo curto (máximo 4 linhas) explicando os trade-offs "
                        "do aporte simulado abaixo usando EXCLUSIVAMENTE os números fornecidos."
                    ),
                    user_prompt=json.dumps(
                        {
                            "strategy": strategy,
                            "contribution_amount_brl": amount,
                            "current_total_brl": round(current_total, 2),
                            "projected_total_brl": round(projected_total, 2),
                            "allocations": [
                                {
                                    "label": a.label,
                                    "suggested_amount_brl": a.allocated_amount,
                                    "weight_before_pct": a.current_weight_pct,
                                    "weight_after_pct": a.projected_weight_pct,
                                    "target_pct": a.target_weight_pct,
                                }
                                for a in allocations[:8]
                            ],
                            "suggested_assets": [
                                {"ticker": s.ticker, "amount_brl": s.suggested_amount}
                                for s in suggested_assets[:8]
                            ],
                        },
                        ensure_ascii=False,
                    ),
                    max_tokens=260,
                    expect_json=False,
                    context_label=f"sim:{portfolio_id}",
                    cache_ttl_seconds=300,
                )
                if llm_sim and llm_sim.text:
                    impact_summary = llm_sim.text
                    sim_provider = llm_sim.provider
                    sim_model = llm_sim.model
                    sim_is_det = False
            except Exception as exc:
                logger.warning(
                    "LLM synthesis failed during simulate_contribution for portfolio %s: %s",
                    sanitize_log_value(portfolio_id),
                    sanitize_log_value(exc),
                )

        elapsed = (time.perf_counter() - start_time) * 1000

        return ContributionSimulationResponse(
            portfolio_id=portfolio_id,
            contribution_amount=amount,
            strategy=strategy,
            current_total_value=round(current_total, 2),
            projected_total_value=round(projected_total, 2),
            suggested_allocations=allocations,
            suggested_assets=suggested_assets,
            overall_impact_summary=impact_summary,
            metadata=AiExplanationMetadata(
                provider=sim_provider,
                model=sim_model,
                is_mock_or_deterministic=sim_is_det,
                execution_time_ms=round(elapsed, 2),
            ),
        )

    async def answer_ai_question(
        self,
        portfolio_id: int,
        user_id: int,
        question: str,
        history: list[dict[str, str]] | None = None,
    ) -> AiQuestionResponse:
        start_time = time.perf_counter()
        analysis = await self.analysis_service.get_portfolio_analysis(portfolio_id, user_id)
        ans, referenced_metrics = await self.explainer.answer_question(analysis, question)

        provider = getattr(self.explainer, "provider_name", "sgi-audit-explainer-v1")
        model = getattr(self.explainer, "model_name", "deterministic-rule-engine")
        is_det = True

        if await llm_synthesis_client.is_configured_for_db(self.db):
            groups = await self._load_positions_groups(portfolio_id, user_id)
            positions_ctx = [
                {
                    "ticker": _get_field(p, "ticker"),
                    "asset_type": _get_field(p, "asset_type"),
                    "current_price_brl": _get_field(p, "current_price_brl") or _get_field(p, "current_price"),
                    "average_price_brl": _get_field(p, "average_price_brl") or _get_field(p, "average_price"),
                    "current_value_brl": _get_field(p, "current_value"),
                    "variation_pct": _get_field(p, "variation_percent"),
                    "proventos_brl": _get_field(p, "proventos"),
                }
                for g in groups
                for p in (_get_field(g, "positions", []) or [])
            ]
            llm_res = await llm_synthesis_client.synthesize_text(
                db=self.db,
                system_prompt=(
                    "Você é o Assistente de Carteira do SGI v2. Responda objetivamente em Português do Brasil "
                    "usando EXCLUSIVAMENTE os dados reais da carteira ativa abaixo (posições, preços atuais em BRL, "
                    "alocação, metas e proventos). Nunca invente preços ou ativos. Não faça recomendação direta de compra/venda."
                ),
                user_prompt=json.dumps(
                    {
                        "question": question,
                        "portfolio_name": analysis.portfolio_name,
                        "total_value_brl": analysis.total_value,
                        "health_score": analysis.overall_health_score,
                        "classes": [
                            {
                                "label": c.label,
                                "weight_pct": c.allocation.current_weight_pct,
                                "target_pct": c.allocation.target_weight_pct,
                                "gap_pct": c.allocation.gap_weight_pct,
                                "proventos_brl": c.income.total_proventos,
                            }
                            for c in analysis.classes
                        ],
                        "positions": positions_ctx[:40],
                    },
                    ensure_ascii=False,
                ),
                max_tokens=550,
                expect_json=False,
                context_label=f"qa:{portfolio_id}",
                history=history,
            )
            if llm_res and llm_res.text:
                ans = llm_res.text
                provider = llm_res.provider
                model = llm_res.model
                is_det = False

        elapsed = (time.perf_counter() - start_time) * 1000
        return AiQuestionResponse(
            portfolio_id=portfolio_id,
            question=question,
            answer=ans,
            key_metrics_referenced=referenced_metrics,
            metadata=AiExplanationMetadata(
                provider=provider,
                model=model,
                is_mock_or_deterministic=is_det,
                execution_time_ms=round(elapsed, 2),
            ),
        )

    async def generate_irpf_ai_brief(
        self, portfolio_id: int, user_id: int, ano: int
    ) -> PortfolioIrpfAiBriefResponse:
        """Gera guia explicativo em linguagem simples sobre o relatório IRPF já calculado."""
        start_time = time.perf_counter()
        from app.services.irpf_report_service import generate_irpf_report

        report = await generate_irpf_report(self.db, portfolio_id, user_id, ano)
        bens = getattr(report, "bens_direitos", None) or (report.get("bens_direitos", []) if isinstance(report, dict) else [])
        rv = getattr(report, "ganhos_mensais", None) or (report.get("ganhos_mensais", []) if isinstance(report, dict) else [])
        isentos = getattr(report, "dividendos", None) or (report.get("dividendos", []) if isinstance(report, dict) else [])
        exclusivos = getattr(report, "jcp", None) or (report.get("jcp", []) if isinstance(report, dict) else [])

        total_darf = 0.0
        darf_months: list[str] = []
        for item in rv or []:
            darf_val = float(_get_field(item, "ir_a_recolher", 0.0) or 0.0)
            if darf_val > 0:
                total_darf += darf_val
                mes = _get_field(item, "mes", "")
                darf_months.append(f"Mês {mes}: DARF estimado R$ {darf_val:,.2f}")

        exec_summary = (
            f"Relatório IRPF {ano} consolidado com {len(bens)} ativo(s) em Bens e Direitos, "
            f"{len(isentos)} registro(s) de rendimentos isentos e {len(exclusivos)} de tributação exclusiva. "
            + (
                f"Foram identificados {len(darf_months)} mês(es) com DARF estimado totalizando R$ {total_darf:,.2f}."
                if darf_months
                else "Não houve DARF devido apurado nas operações mensais do exercício."
            )
        )
        checklist = [
            f"Declarar os {len(bens)} ativo(s) na ficha Bens e Direitos pelo custo de aquisição em 31/12/{ano}.",
            f"Lançar dividendos e rendimentos de FIIs na ficha Rendimentos Isentos e Não Tributáveis ({len(isentos)} item(ns)).",
            f"Lançar JCP e rendimentos sujeitos à retenção na ficha Tributação Exclusiva/Definitiva ({len(exclusivos)} item(ns)).",
        ]
        attention = [
            "Conferir sempre os informes oficiais das corretoras e escrituradores antes do envio à Receita Federal."
        ]
        if total_darf > 0:
            attention.insert(
                0,
                "Verificar se todos os DARFs mensais apurados foram pagos no prazo (último dia útil do mês seguinte).",
            )

        provider = "sgi-audit-explainer-v1"
        model = "deterministic-rule-engine"
        is_det = True

        if await llm_synthesis_client.is_configured_for_db(self.db):
            llm_res = await llm_synthesis_client.synthesize_text(
                db=self.db,
                system_prompt=(
                    "Você é o Assistente Fiscal educativo do SGI v2. Responda em JSON com as chaves "
                    "'executive_summary' (string), 'darf_highlights' (lista de até 4 strings), "
                    "'filing_checklist' (lista de até 4 strings) e 'attention_points' (lista de até 3 strings). "
                    "Use EXCLUSIVAMENTE os números do relatório IRPF abaixo, em Português do Brasil claro e objetivo."
                ),
                user_prompt=json.dumps(
                    {
                        "ano": ano,
                        "qtd_bens_e_direitos": len(bens),
                        "qtd_rendimentos_isentos": len(isentos),
                        "qtd_tributacao_exclusiva": len(exclusivos),
                        "total_darf_estimado_brl": round(total_darf, 2),
                        "meses_com_darf": darf_months[:12],
                    },
                    ensure_ascii=False,
                ),
                max_tokens=500,
                expect_json=True,
                context_label=f"irpf-brief:{portfolio_id}:{ano}",
                cache_ttl_seconds=600,
            )
            if llm_res and isinstance(llm_res.parsed_json, dict):
                pj = llm_res.parsed_json
                if isinstance(pj.get("executive_summary"), str) and pj["executive_summary"].strip():
                    exec_summary = pj["executive_summary"].strip()
                if isinstance(pj.get("darf_highlights"), list):
                    darf_months = [str(x) for x in pj["darf_highlights"][:4] if str(x).strip()]
                if isinstance(pj.get("filing_checklist"), list) and pj["filing_checklist"]:
                    checklist = [str(x) for x in pj["filing_checklist"][:4] if str(x).strip()]
                if isinstance(pj.get("attention_points"), list) and pj["attention_points"]:
                    attention = [str(x) for x in pj["attention_points"][:3] if str(x).strip()]
                provider = llm_res.provider
                model = llm_res.model
                is_det = False

        elapsed = (time.perf_counter() - start_time) * 1000
        return PortfolioIrpfAiBriefResponse(
            portfolio_id=portfolio_id,
            ano=ano,
            executive_summary=exec_summary,
            darf_highlights=darf_months,
            filing_checklist=checklist,
            attention_points=attention,
            metadata=AiExplanationMetadata(
                provider=provider,
                model=model,
                is_mock_or_deterministic=is_det,
                execution_time_ms=round(elapsed, 2),
            ),
        )
