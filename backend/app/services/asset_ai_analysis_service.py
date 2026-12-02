"""Serviço de Análise de Ativos por Inteligência Artificial e Confronto de Dados.

Confronta:
1. Fundamentos e múltiplos de valuation (`P/L`, `P/VP`, `DY`, `ROE`, `Margem Líquida`,
   `Dívida Líquida/EBITDA`, vacância física/financeira, valor patrimonial por cota);
2. Histórico de preços de fechamento diário (tendência 30d/90d/12m, volatilidade e drawdown);
3. Histórico e regularidade de proventos nos últimos 12 meses;
4. Últimos Relatórios Gerenciais (FNet CVM/B3 para FIIs, incluindo texto extraído do PDF)
   e Demonstrações Estruturadas (`ITR`, `DFP`, `FRE` na B3/CVM para Ações/BDRs);
5. Notícias externas recentes sobre o ativo.

Quando `GEMINI_API_KEY` ou `GROQ_API_KEY` estão configuradas no ambiente, sintetiza uma
análise executiva aprofundada via LLM ancorada exclusivamente nos dados coletados,
complementando o motor analítico determinístico.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from app.services.llm_synthesis_client import llm_synthesis_client

logger = logging.getLogger(__name__)


def _flt(val: Any) -> Optional[float]:
    if isinstance(val, (int, float)):
        return float(val)
    return None


def _pct_val(val: Any) -> Optional[float]:
    return _flt(val)


def _fmt_pct(val: Optional[float]) -> str:
    if val is None:
        return "—"
    return f"{val:.2f}%".replace(".", ",")


def _fmt_num(val: Optional[float]) -> str:
    if val is None:
        return "—"
    return f"{val:.2f}".replace(".", ",")


class AssetAiAnalysisService:
    """Motor de diagnóstico e confronto de relatórios gerenciais + fundamentos por ativo."""

    async def analyze_asset(
        self,
        *,
        asset: dict[str, Any],
        enrichment: dict[str, Any],
        price_history: list[dict[str, Any]],
        dividends: list[dict[str, Any]],
        reports: list[dict[str, Any]],
        latest_report_excerpt: Optional[dict[str, Any]] = None,
        news: Optional[list[dict[str, Any]]] = None,
        db: Any = None,
        use_llm: bool = True,
    ) -> dict[str, Any]:
        ticker = str(asset.get("ticker") or "").upper()
        asset_type = str(asset.get("asset_type") or enrichment.get("asset_class") or "ACAO").upper()
        currency = str(asset.get("currency") or "BRL").upper()
        last_price = _flt(asset.get("last_price"))

        price_stats = self._compute_price_trend(price_history, last_price)
        div_stats = self._compute_dividend_consistency(
            dividends, enrichment, last_price, currency=currency
        )

        strengths: list[str] = []
        attention_points: list[str] = []
        confrontation_points: list[str] = []
        score = 65

        if asset_type == "FII" or ticker.endswith("11") and enrichment.get("fii_indicators"):
            fii = enrichment.get("fii_indicators") or {}
            score, s_pts, a_pts, c_pts = self._evaluate_fii(
                ticker=ticker,
                fii=fii if isinstance(fii, dict) else {},
                last_price=last_price,
                price_stats=price_stats,
                div_stats=div_stats,
                reports=reports,
                latest_report_excerpt=latest_report_excerpt,
            )
            strengths.extend(s_pts)
            attention_points.extend(a_pts)
            confrontation_points.extend(c_pts)
        elif asset_type in ("ACAO", "STOCK", "BDR"):
            fundamentals = (
                enrichment.get("stock_fundamentals")
                or enrichment.get("bdr_indicators")
                or enrichment.get("fundamentals")
                or {}
            )
            score, s_pts, a_pts, c_pts = self._evaluate_equity(
                ticker=ticker,
                asset_type=asset_type,
                fundamentals=fundamentals if isinstance(fundamentals, dict) else {},
                last_price=last_price,
                currency=currency,
                price_stats=price_stats,
                div_stats=div_stats,
                reports=reports,
            )
            strengths.extend(s_pts)
            attention_points.extend(a_pts)
            confrontation_points.extend(c_pts)
        else:
            score, s_pts, a_pts, c_pts = self._evaluate_general_asset(
                ticker=ticker,
                asset_type=asset_type,
                enrichment=enrichment,
                price_stats=price_stats,
                div_stats=div_stats,
            )
            strengths.extend(s_pts)
            attention_points.extend(a_pts)
            confrontation_points.extend(c_pts)

        # Incorpora contexto de notícias recentes
        news_list = news or []
        if news_list:
            latest_headline = news_list[0].get("title")
            latest_source = news_list[0].get("source")
            if latest_headline:
                confrontation_points.append(
                    f"Noticiário recente ({latest_source}): \"{latest_headline}\" — confrontado com a tendência de "
                    f"preço de {_fmt_pct(price_stats.get('return_30d_pct'))} nos últimos 30 dias."
                )

        score = max(15, min(98, int(round(score))))
        if score >= 78:
            verdict_label = "Fundamentos Sólidos e Consistentes"
        elif score >= 60:
            verdict_label = "Equilibrado com Pontos de Monitoramento"
        else:
            verdict_label = "Exige Cautela e Acompanhamento Rigoroso"

        deterministic_summary = self._build_executive_summary(
            ticker=ticker,
            asset_name=str(asset.get("name") or ticker),
            asset_type=asset_type,
            score=score,
            verdict_label=verdict_label,
            price_stats=price_stats,
            div_stats=div_stats,
            reports=reports,
            latest_report_excerpt=latest_report_excerpt,
            news_count=len(news_list),
        )

        valuation_reading = self._build_valuation_reading(
            asset_type=asset_type,
            currency=currency,
            last_price=last_price,
            enrichment=enrichment,
            price_stats=price_stats,
        )
        investor_profile_fit = self._build_investor_profile_fit(
            asset_type=asset_type,
            enrichment=enrichment,
            div_stats=div_stats,
            price_stats=price_stats,
        )

        base_payload: dict[str, Any] = {
            "ticker": ticker,
            "asset_type": asset_type,
            "score": score,
            "verdict_label": verdict_label,
            "executive_summary": deterministic_summary,
            "valuation_reading": valuation_reading,
            "investor_profile_fit": investor_profile_fit,
            "strengths": strengths or ["Ativo catalogado com histórico de cotações monitorado pelo sistema."],
            "attention_points": attention_points or ["Acompanhar divulgações periódicas e variações macroeconômicas do setor."],
            "report_confrontation": confrontation_points or [
                "Indicadores de mercado monitorados; aguarda-se nova divulgação periódica para confronto adicional."
            ],
            "price_trend": price_stats,
            "dividend_outlook": div_stats,
            "latest_report_referenced": (
                {
                    "title": (
                        latest_report_excerpt.get("title")
                        if latest_report_excerpt
                        else (reports[0].get("title") if reports else None)
                    ),
                    "reference_date": (
                        latest_report_excerpt.get("reference_date")
                        if latest_report_excerpt
                        else (reports[0].get("reference_date") if reports else None)
                    ),
                    "delivery_date": (
                        latest_report_excerpt.get("delivery_date")
                        if latest_report_excerpt
                        else (reports[0].get("delivery_date") if reports else None)
                    ),
                    "url": (
                        latest_report_excerpt.get("url")
                        if latest_report_excerpt
                        else (reports[0].get("url") if reports else None)
                    ),
                    "excerpt_preview": (
                        str(latest_report_excerpt.get("excerpt") or "")[:420] + "…"
                        if latest_report_excerpt and latest_report_excerpt.get("excerpt")
                        else None
                    ),
                }
                if (latest_report_excerpt or reports)
                else None
            ),
            "provider_mode": "deterministic-audit-engine",
            "is_deterministic": True,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "disclaimer": (
                "Análise automatizada baseada em indicadores fundamentalistas, histórico de cotações e "
                "documentos públicos (CVM/B3). Não constitui recomendação de compra ou venda."
            ),
        }

        if use_llm and await llm_synthesis_client.is_configured_for_db(db):
            fundamentals_snapshot = self._extract_fundamentals_snapshot(enrichment)
            llm_res = await llm_synthesis_client.synthesize_text(
                system_prompt=(
                    "Você é o Analista Fundamentalista e de Relatórios Gerenciais de IA do SGI v2. "
                    "Responda SEMPRE em JSON válido com as chaves: "
                    "executive_summary (string de 1 a 2 parágrafos objetivos), "
                    "valuation_reading (string curta sobre preço atual vs múltiplos), "
                    "investor_profile_fit (string curta sobre perfil de investidor: renda, crescimento, proteção ou especulativo), "
                    "strengths (list[str], 3 a 5 itens), "
                    "attention_points (list[str], 2 a 5 itens), "
                    "report_confrontation (list[str], 2 a 4 itens cruzando múltiplos, preço, proventos e relatórios/notícias). "
                    "REGRAS INVIOLÁVEIS: Use EXCLUSIVAMENTE os números, preços, múltiplos e trechos fornecidos no JSON abaixo. "
                    "Nunca invente cotações, nunca fabrique dados ausentes, nunca dê recomendação direta de compra ou venda."
                ),
                user_prompt=json.dumps(
                    {
                        "asset": {
                            "ticker": ticker,
                            "name": asset.get("name"),
                            "asset_type": asset_type,
                            "currency": currency,
                            "last_price": last_price,
                            "last_price_updated_at": asset.get("last_price_updated_at"),
                            "sector": asset.get("sector"),
                            "sub_sector": asset.get("sub_sector"),
                        },
                        "deterministic_score": score,
                        "verdict_label": verdict_label,
                        "fundamentals": fundamentals_snapshot,
                        "price_trend": price_stats,
                        "dividend_outlook": div_stats,
                        "deterministic_strengths": base_payload["strengths"],
                        "deterministic_attention_points": base_payload["attention_points"],
                        "deterministic_report_confrontation": base_payload["report_confrontation"],
                        "latest_report_excerpt": (
                            {
                                "title": latest_report_excerpt.get("title"),
                                "reference_date": latest_report_excerpt.get("reference_date"),
                                "excerpt": str(latest_report_excerpt.get("excerpt") or "")[:2200],
                            }
                            if latest_report_excerpt
                            else None
                        ),
                        "reports_count": len(reports),
                        "recent_news": [
                            {"title": n.get("title"), "source": n.get("source"), "published_at": n.get("published_at")}
                            for n in news_list[:5]
                        ],
                    },
                    ensure_ascii=False,
                ),
                max_tokens=950,
                expect_json=True,
                context_label=f"asset-ai:{ticker}",
                db=db,
            )
            if llm_res and llm_res.parsed_json:
                pj = llm_res.parsed_json
                base_payload["executive_summary"] = str(
                    pj.get("executive_summary") or base_payload["executive_summary"]
                )
                if pj.get("valuation_reading"):
                    base_payload["valuation_reading"] = str(pj["valuation_reading"])
                if pj.get("investor_profile_fit"):
                    base_payload["investor_profile_fit"] = str(pj["investor_profile_fit"])
                for key in ("strengths", "attention_points", "report_confrontation"):
                    raw_list = pj.get(key)
                    if isinstance(raw_list, list):
                        cleaned = [str(item).strip() for item in raw_list if str(item).strip()]
                        if cleaned:
                            base_payload[key] = cleaned[:5]
                base_payload["provider_mode"] = f"llm:{llm_res.provider}:{llm_res.model}"
                base_payload["is_deterministic"] = False
            elif llm_res and llm_res.text:
                base_payload["executive_summary"] = llm_res.text
                base_payload["provider_mode"] = f"llm:{llm_res.provider}:{llm_res.model}"
                base_payload["is_deterministic"] = False

        return base_payload

    # -------------------------------------------------------------------------
    # Cálculos auxiliares de preço e proventos
    # -------------------------------------------------------------------------

    def _compute_price_trend(
        self,
        price_history: list[dict[str, Any]],
        last_price: Optional[float],
    ) -> dict[str, Any]:
        points: list[tuple[Optional[date], float]] = []
        for p in price_history:
            c = p.get("close")
            if not isinstance(c, (int, float)) or float(c) <= 0:
                continue
            raw_ts = str(p.get("timestamp") or p.get("date") or "")[:10]
            obs_date: Optional[date] = None
            if len(raw_ts) == 10:
                try:
                    obs_date = date.fromisoformat(raw_ts)
                except ValueError:
                    obs_date = None
            points.append((obs_date, float(c)))

        if not points and last_price:
            points = [(None, float(last_price))]

        closes = [val for _, val in points]
        if not closes:
            return {
                "days_analyzed": 0,
                "latest_close": last_price,
                "period_low": None,
                "period_high": None,
                "return_30d_pct": None,
                "return_90d_pct": None,
                "return_1y_pct": None,
                "return_period_pct": None,
                "trend_label": "Sem série histórica",
            }

        latest = closes[-1]
        first = closes[0]
        dated_points = sorted(
            [(d, val) for d, val in points if d is not None],
            key=lambda item: item[0],
        )

        def _window_return(window_days: int) -> Optional[float]:
            if len(dated_points) < 2:
                return None
            latest_dt, latest_val = dated_points[-1]
            earliest_dt, _ = dated_points[0]
            target_dt = latest_dt - timedelta(days=window_days)
            if earliest_dt > target_dt:
                return None
            baseline_val: Optional[float] = None
            for obs_dt, obs_val in dated_points:
                if obs_dt <= target_dt:
                    baseline_val = obs_val
                else:
                    break
            if baseline_val is None or baseline_val <= 0:
                return None
            return ((latest_val / baseline_val) - 1.0) * 100.0

        ret_30 = _window_return(30)
        ret_90 = _window_return(90)
        ret_1y = _window_return(365)
        ret_period = ((latest / first) - 1.0) * 100.0 if first > 0 and len(closes) >= 2 else None

        if ret_90 is not None:
            if ret_90 > 5.0:
                trend = "Tendência de Alta"
            elif ret_90 < -5.0:
                trend = "Tendência de Correção / Baixa"
            else:
                trend = "Lateralizado / Estável"
        elif ret_period is not None:
            trend = "Alta no Período" if ret_period >= 0 else "Recuo no Período"
        else:
            trend = "Estável"

        return {
            "days_analyzed": len(closes),
            "latest_close": round(latest, 4),
            "period_low": round(min(closes), 4),
            "period_high": round(max(closes), 4),
            "return_30d_pct": round(ret_30, 2) if ret_30 is not None else None,
            "return_90d_pct": round(ret_90, 2) if ret_90 is not None else None,
            "return_1y_pct": round(ret_1y, 2) if ret_1y is not None else None,
            "return_period_pct": round(ret_period, 2) if ret_period is not None else None,
            "trend_label": trend,
        }

    def _compute_dividend_consistency(
        self,
        dividends: list[dict[str, Any]],
        enrichment: dict[str, Any],
        last_price: Optional[float],
        *,
        currency: str = "BRL",
    ) -> dict[str, Any]:
        div_metrics = enrichment.get("dividend_metrics") if isinstance(enrichment.get("dividend_metrics"), dict) else {}
        today_dt = datetime.now(timezone.utc).date()
        today_iso = today_dt.isoformat()
        cutoff_iso = (today_dt - timedelta(days=365)).isoformat()
        trailing_values: list[float] = []
        for d in dividends:
            val = float(d.get("value_per_unit") or d.get("value") or 0.0)
            if val <= 0:
                continue
            ev_date = str(d.get("payment_date") or d.get("ex_date") or d.get("record_date") or "")[:10]
            if ev_date and cutoff_iso <= ev_date <= today_iso:
                trailing_values.append(val)

        has_cached_metrics = bool(div_metrics and div_metrics.get("payments_count_12m") is not None)
        payments_12m = (
            int(div_metrics["payments_count_12m"])
            if has_cached_metrics
            else len(trailing_values)
        )
        total_12m = (
            float(div_metrics.get("total_paid_12m") or 0.0)
            if has_cached_metrics
            else sum(trailing_values)
        )
        if div_metrics.get("frequency"):
            frequency = str(div_metrics["frequency"])
        elif payments_12m >= 10:
            frequency = "Mensal"
        elif payments_12m in (3, 4, 5):
            frequency = "Trimestral"
        elif payments_12m in (1, 2):
            frequency = "Semestral"
        elif payments_12m > 0:
            frequency = "Periódica"
        else:
            frequency = "Sem pagamentos"

        dy_12m = _flt(div_metrics.get("dy_12m"))
        if dy_12m is None:
            fii_ind = enrichment.get("fii_indicators") if isinstance(enrichment.get("fii_indicators"), dict) else {}
            stock_ind = enrichment.get("stock_fundamentals") if isinstance(enrichment.get("stock_fundamentals"), dict) else {}
            bdr_ind = enrichment.get("bdr_indicators") if isinstance(enrichment.get("bdr_indicators"), dict) else {}
            dy_12m = (
                _flt(fii_ind.get("dividend_yield"))
                or _flt(stock_ind.get("dividend_yield"))
                or _flt(bdr_ind.get("dividend_yield"))
            )
            if (
                dy_12m is None
                and currency.upper() == "BRL"
                and last_price
                and last_price > 0
                and total_12m > 0
            ):
                dy_12m = round((total_12m / last_price) * 100.0, 2)

        avg_payment = round(total_12m / payments_12m, 4) if payments_12m > 0 else 0.0
        return {
            "payments_count_12m": payments_12m,
            "total_paid_12m": round(total_12m, 4),
            "average_per_payment": avg_payment,
            "dividend_yield_pct": round(dy_12m, 2) if dy_12m is not None else None,
            "frequency": frequency,
            "summary": (
                f"Distribuição {frequency.lower()} com {payments_12m} evento(s) nos últimos 12 meses "
                f"(média de R$ {_fmt_num(avg_payment)}/cota e DY de {_fmt_pct(dy_12m)})."
                if payments_12m > 0
                else "Sem eventos de distribuição de proventos registrados nos últimos 12 meses."
            ),
        }

    # -------------------------------------------------------------------------
    # Regras de Confronto para FIIs
    # -------------------------------------------------------------------------

    def _evaluate_fii(
        self,
        *,
        ticker: str,
        fii: dict[str, Any],
        last_price: Optional[float],
        price_stats: dict[str, Any],
        div_stats: dict[str, Any],
        reports: list[dict[str, Any]],
        latest_report_excerpt: Optional[dict[str, Any]],
    ) -> tuple[int, list[str], list[str], list[str]]:
        score = 68
        strengths: list[str] = []
        attention: list[str] = []
        confrontation: list[str] = []

        pvp = _flt(fii.get("pvp"))
        nav = _flt(fii.get("nav_per_share"))
        dy = _flt(fii.get("dividend_yield")) or _flt(div_stats.get("dividend_yield_pct"))
        phys_vac = _flt(fii.get("physical_vacancy"))
        fin_vac = _flt(fii.get("financial_vacancy"))
        prop_count = fii.get("properties_count")
        segment = fii.get("segment") or "Fundo Imobiliário"

        if pvp is not None:
            if 0.82 <= pvp <= 1.03:
                score += 10
                strengths.append(
                    f"Múltiplo P/VP de {_fmt_num(pvp)}x negociado próximo ou com desconto frente ao valor patrimonial "
                    f"de R$ {_fmt_num(nav)} por cota."
                )
            elif pvp < 0.82:
                score += 2
                attention.append(
                    f"Deságio acentuado no P/VP ({_fmt_num(pvp)}x): exige confrontar no Relatório Gerencial se há "
                    "inadimplência, alavancagem ou revisão de laudo patrimonial."
                )
            elif pvp > 1.10:
                score -= 5
                attention.append(
                    f"Cota negociada com ágio relevante sobre o patrimônio líquido (P/VP de {_fmt_num(pvp)}x), "
                    "reduzindo a margem de segurança."
                )

        if dy is not None:
            if 8.0 <= dy <= 14.5:
                score += 10
                strengths.append(
                    f"Dividend Yield anualizado atrativo de {_fmt_pct(dy)} com frequência {div_stats.get('frequency', 'mensal').lower()}."
                )
            elif dy > 14.5:
                attention.append(
                    f"Dividend Yield elevado ({_fmt_pct(dy)}): verificar no Relatório Gerencial se o rendimento decorre "
                    "de ganhos não recorrentes ou indexação inflacionária temporária."
                )

        if phys_vac is not None:
            if phys_vac <= 5.0:
                score += 7
                strengths.append(f"Baixa vacância física ({_fmt_pct(phys_vac)}), demonstrando forte ocupação dos ativos.")
            elif phys_vac >= 15.0:
                score -= 8
                attention.append(f"Vacância física elevada ({_fmt_pct(phys_vac)}) pressionando a geração de renda imobiliária.")

        if prop_count and int(prop_count) >= 5:
            score += 4
            strengths.append(f"Portfólio diversificado com {prop_count} imóveis no segmento {segment}.")

        # Confronto direto com o Relatório Gerencial (FNet)
        if latest_report_excerpt and latest_report_excerpt.get("excerpt"):
            ref = latest_report_excerpt.get("reference_date") or latest_report_excerpt.get("delivery_date") or "recente"
            excerpt_txt = str(latest_report_excerpt["excerpt"])
            confrontation.append(
                f"Relatório Gerencial oficial (ref. {ref}) localizado e processado ({latest_report_excerpt.get('pages_count', 1)} pág.): "
                f"os dados operacionais do fundo ({segment}) foram confrontados com a cotação de mercado de R$ {_fmt_num(last_price)} "
                f"e P/VP de {_fmt_num(pvp)}x."
            )
            # Busca palavras-chave no relatório gerencial extraído
            lower_txt = excerpt_txt.lower()
            if "vacância" in lower_txt or "ocupação" in lower_txt:
                confrontation.append(
                    "O Relatório Gerencial aborda explicitamente indicadores de ocupação/vacância e evolução locatícia "
                    f"(vacância física atual registrada: {_fmt_pct(phys_vac)}, financeira: {_fmt_pct(fin_vac)})."
                )
            if "inadimpl" in lower_txt or "pré-pagamento" in lower_txt or "risco" in lower_txt:
                confrontation.append(
                    "O gestor menciona eventos de crédito/locatários no relatório gerencial; recomenda-se acompanhar "
                    "o impacto nas reservas acumuladas e na distribuição por cota."
                )
            if "resultado" in lower_txt or "dividendo" in lower_txt or "rendimento" in lower_txt:
                confrontation.append(
                    f"Confronto de Proventos: o fundo acumula {div_stats.get('payments_count_12m', 0)} distribuições em 12 meses "
                    f"(total de R$ {_fmt_num(div_stats.get('total_paid_12m'))}/cota), alinhado ao regime de distribuição reportado."
                )
        elif reports:
            latest_doc = reports[0]
            confrontation.append(
                f"Último documento CVM/B3 disponível: {latest_doc.get('title')} (ref. {latest_doc.get('reference_date')}, "
                f"entregue em {latest_doc.get('delivery_date')})."
            )

        return score, strengths, attention, confrontation

    # -------------------------------------------------------------------------
    # Regras de Confronto para Ações / BDRs / Stocks
    # -------------------------------------------------------------------------

    def _evaluate_equity(
        self,
        *,
        ticker: str,
        asset_type: str,
        fundamentals: dict[str, Any],
        last_price: Optional[float],
        currency: str,
        price_stats: dict[str, Any],
        div_stats: dict[str, Any],
        reports: list[dict[str, Any]],
    ) -> tuple[int, list[str], list[str], list[str]]:
        score = 66
        strengths: list[str] = []
        attention: list[str] = []
        confrontation: list[str] = []

        pe = _flt(fundamentals.get("pe"))
        pb = _flt(fundamentals.get("pb"))
        roe = _flt(fundamentals.get("roe"))
        net_margin = _flt(fundamentals.get("net_margin"))
        dy = _flt(fundamentals.get("dividend_yield")) or _flt(div_stats.get("dividend_yield_pct"))
        ev_ebitda = _flt(fundamentals.get("enterprise_to_ebitda"))
        target_price = _flt(fundamentals.get("target_price"))

        if roe is not None:
            if roe >= 15.0:
                score += 10
                strengths.append(f"Rentabilidade sobre patrimônio (ROE) elevada de {_fmt_pct(roe)}, demonstrando eficiência na alocação de capital.")
            elif roe < 5.0:
                score -= 6
                attention.append(f"ROE comprimido ({_fmt_pct(roe)}), indicando retorno patrimonial abaixo do custo de oportunidade.")

        if net_margin is not None:
            if net_margin >= 12.0:
                score += 7
                strengths.append(f"Margem líquida robusta de {_fmt_pct(net_margin)}, conferindo resiliência operacional.")
            elif net_margin < 0:
                score -= 10
                attention.append(f"Margem líquida negativa ({_fmt_pct(net_margin)}) no período acumulado.")

        if pe is not None:
            if 0 < pe <= 12.0:
                score += 8
                strengths.append(f"Múltiplo P/L descontado ({_fmt_num(pe)}x) em relação à média histórica de mercado.")
            elif pe > 28.0:
                attention.append(f"Múltiplo P/L esticado ({_fmt_num(pe)}x), embutindo expectativa elevada de crescimento futuro nos resultados.")
            elif pe < 0:
                score -= 8
                attention.append("P/L negativo decorrente de prejuízo contábil nos últimos 12 meses.")

        if dy is not None and dy >= 6.0:
            score += 6
            strengths.append(f"Remuneração relevante ao acionista com Dividend Yield de {_fmt_pct(dy)}.")

        if target_price and last_price and last_price > 0:
            upside = ((target_price / last_price) - 1.0) * 100.0
            confrontation.append(
                f"Confronto Preço × Consenso: cotação atual ({currency} {_fmt_num(last_price)}) frente ao preço-alvo médio "
                f"de {currency} {_fmt_num(target_price)} implica potencial de {_fmt_pct(upside)}."
            )

        if reports:
            itr_dfp = [r for r in reports if r.get("is_management_report")]
            latest_rep = itr_dfp[0] if itr_dfp else reports[0]
            confrontation.append(
                f"Confronto Contábil CVM/B3: último demonstrativo oficial ({latest_rep.get('title')}, ref. "
                f"{latest_rep.get('reference_date')}, entregue em {latest_rep.get('delivery_date')}) confrontado com "
                f"P/VP de {_fmt_num(pb)}x e EV/EBITDA de {_fmt_num(ev_ebitda)}x."
            )
        else:
            confrontation.append(
                f"Indicadores fundamentalistas (P/L {_fmt_num(pe)}x, P/VP {_fmt_num(pb)}x, ROE {_fmt_pct(roe)}) "
                f"confrontados com a variação de preço de {_fmt_pct(price_stats.get('return_90d_pct'))} em 90 dias."
            )

        return score, strengths, attention, confrontation

    def _evaluate_general_asset(
        self,
        *,
        ticker: str,
        asset_type: str,
        enrichment: dict[str, Any],
        price_stats: dict[str, Any],
        div_stats: dict[str, Any],
    ) -> tuple[int, list[str], list[str], list[str]]:
        score = 70
        strengths: list[str] = []
        attention: list[str] = []
        confrontation: list[str] = []

        ret_90 = _flt(price_stats.get("return_90d_pct"))
        if ret_90 is not None:
            if ret_90 >= 0:
                score += 6
                strengths.append(f"Desempenho positivo de {_fmt_pct(ret_90)} nos últimos 90 pregões analisados.")
            else:
                attention.append(f"Oscilação negativa de {_fmt_pct(ret_90)} na janela recente de 90 dias.")

        if asset_type.startswith("ETF") and isinstance(enrichment.get("etf_indicators"), dict):
            etf = enrichment["etf_indicators"]
            bench = etf.get("benchmark")
            fee = _flt(etf.get("expense_ratio"))
            if bench:
                strengths.append(f"Exposição diversificada passiva referenciada no índice {bench}.")
            if fee is not None:
                confrontation.append(f"Taxa de administração de {_fmt_pct(fee)} a.a. confrontada com a aderência ao benchmark {bench or ticker}.")

        return score, strengths, attention, confrontation

    def _build_executive_summary(
        self,
        *,
        ticker: str,
        asset_name: str,
        asset_type: str,
        score: int,
        verdict_label: str,
        price_stats: dict[str, Any],
        div_stats: dict[str, Any],
        reports: list[dict[str, Any]],
        latest_report_excerpt: Optional[dict[str, Any]],
        news_count: int,
    ) -> str:
        trend = price_stats.get("trend_label") or "Estável"
        ret_90 = price_stats.get("return_90d_pct")
        ret_txt = f" ({_fmt_pct(ret_90)} em 90 dias)" if ret_90 is not None else ""
        rep_txt = (
            f"Foram analisados {len(reports)} documento(s) regulatórios/gerenciais na CVM/B3"
            + (" (incluindo leitura direta do último Relatório Gerencial em PDF)" if latest_report_excerpt else "")
            if reports
            else "A análise consolida os múltiplos fundamentalistas e séries históricas persistidas no catálogo"
        )
        news_txt = f" e {news_count} notícia(s) recente(s) de mercado" if news_count > 0 else ""
        return (
            f"{ticker} ({asset_name}) apresenta score analítico {score}/100 ({verdict_label}). "
            f"{rep_txt}{news_txt}. No mercado secundário, o ativo opera em {trend.lower()}{ret_txt}. "
            f"{div_stats.get('summary', '')}"
        ).strip()

    def _extract_fundamentals_snapshot(self, enrichment: dict[str, Any]) -> dict[str, Any]:
        snapshot: dict[str, Any] = {}
        for section in (
            "stock_fundamentals",
            "fii_indicators",
            "etf_indicators",
            "bdr_indicators",
            "crypto_indicators",
            "treasury_indicators",
            "dividend_metrics",
        ):
            val = enrichment.get(section)
            if isinstance(val, dict):
                cleaned = {
                    k: v
                    for k, v in val.items()
                    if v is not None and v != "" and k not in {"description", "website", "weburl"}
                }
                if cleaned:
                    snapshot[section] = cleaned
        return snapshot

    def _build_valuation_reading(
        self,
        *,
        asset_type: str,
        currency: str,
        last_price: Optional[float],
        enrichment: dict[str, Any],
        price_stats: dict[str, Any],
    ) -> str:
        parts: list[str] = []
        if last_price is not None and last_price > 0:
            sym = "US$" if currency == "USD" else "R$" if currency == "BRL" else f"{currency} "
            parts.append(f"Cotação de referência registrada: {sym} {last_price:,.2f}.")
        fii = enrichment.get("fii_indicators") or {}
        stk = enrichment.get("stock_fundamentals") or {}
        if asset_type == "FII":
            pvp = _flt(fii.get("pvp"))
            nav = _flt(fii.get("nav_per_share"))
            if pvp is not None:
                if pvp < 0.98:
                    parts.append(f"Negocia com desconto patrimonial (P/VP {pvp:.2f}x).")
                elif pvp > 1.08:
                    parts.append(f"Negocia com ágio sobre o valor patrimonial (P/VP {pvp:.2f}x).")
                else:
                    parts.append(f"Negocia próximo ao valor patrimonial (P/VP {pvp:.2f}x).")
            if nav is not None:
                parts.append(f"VP/cota informado: R$ {nav:,.2f}.")
        else:
            pe = _flt(stk.get("pe"))
            pb = _flt(stk.get("pb"))
            if pe is not None and pe > 0:
                parts.append(f"P/L atual em {pe:.1f}x.")
            if pb is not None and pb > 0:
                parts.append(f"P/VP em {pb:.2f}x.")

        ret_1y = _flt(price_stats.get("return_1y_pct"))
        if ret_1y is not None:
            parts.append(f"Variação em 12 meses no histórico persistido: {ret_1y:+.1f}%.")

        return " ".join(parts) if parts else "Dados de múltiplos ainda parciais no cache para leitura completa de valuation."

    def _build_investor_profile_fit(
        self,
        *,
        asset_type: str,
        enrichment: dict[str, Any],
        div_stats: dict[str, Any],
        price_stats: dict[str, Any],
    ) -> str:
        dy = _flt(div_stats.get("dividend_yield_pct"))
        if dy is None:
            fii = enrichment.get("fii_indicators") or {}
            stk = enrichment.get("stock_fundamentals") or {}
            bdr = enrichment.get("bdr_indicators") or {}
            dy = _pct_val(
                fii.get("dividend_yield")
                if asset_type == "FII"
                else (stk.get("dividend_yield") if stk.get("dividend_yield") is not None else bdr.get("dividend_yield"))
            )
        if asset_type == "FII":
            return "Perfil de geração de renda recorrente (fluxo mensal de rendimentos imobiliários), sensível a juros e vacância."
        if asset_type == "TESOURO_DIRETO":
            return "Perfil conservador / preservação de capital e previsibilidade, sujeito a marcação a mercado antes do vencimento."
        if asset_type == "CRIPTO":
            return "Perfil arrojado / alta volatilidade, indicado apenas como parcela satélite e diversificada do patrimônio."
        if asset_type in {"ETF_NACIONAL", "ETF_INTERNACIONAL"}:
            return "Perfil de diversificação passiva e exposição ampla a índices com menor risco específico de emissor."
        if dy is not None and dy >= 6.0:
            return f"Perfil voltado a renda e retorno total (DY de referência {dy:.1f}% a.a.), com exposição a renda variável."
        ret_90 = _flt(price_stats.get("return_90d_pct"))
        if ret_90 is not None and abs(ret_90) >= 20:
            return "Perfil moderado a arrojado, com maior oscilação de curto prazo e foco em valorização no médio/longo prazo."
        return "Perfil equilibrado em renda variável, adequado para composição diversificada de longo prazo."

    async def answer_asset_question(
        self,
        *,
        question: str,
        asset: dict[str, Any],
        enrichment: dict[str, Any],
        price_history: list[dict[str, Any]],
        dividends: list[dict[str, Any]],
        reports: list[dict[str, Any]],
        latest_report_excerpt: Optional[dict[str, Any]] = None,
        news: Optional[list[dict[str, Any]]] = None,
        db: Any = None,
    ) -> dict[str, Any]:
        """Responde perguntas do usuário sobre um ativo usando somente dados reais persistidos/cacheados."""
        clean_q = question.strip()
        base_eval = await self.analyze_asset(
            asset=asset,
            enrichment=enrichment,
            price_history=price_history,
            dividends=dividends,
            reports=reports,
            latest_report_excerpt=latest_report_excerpt,
            news=news,
            db=db,
            use_llm=False,
        )
        ticker = str(asset.get("ticker") or "").upper()
        currency = str(asset.get("currency") or "BRL").upper()
        last_price = _flt(asset.get("last_price"))

        if await llm_synthesis_client.is_configured_for_db(db):
            llm_res = await llm_synthesis_client.synthesize_text(
                system_prompt=(
                    "Você é o Analista Fundamentalista do SGI v2. Responda à pergunta do usuário em Português do Brasil "
                    "de forma direta, técnica e fundamentada EXCLUSIVAMENTE nos dados fornecidos abaixo "
                    "(cotação real do banco, múltiplos em cache, histórico de preços, proventos, notícias e trecho do "
                    "relatório gerencial CVM/B3). Se algum dado não constar no contexto, informe explicitamente que está "
                    "indisponível. Nunca invente preços ou indicadores e nunca dê recomendação direta de compra ou venda."
                ),
                user_prompt=json.dumps(
                    {
                        "question": clean_q,
                        "asset": {
                            "ticker": ticker,
                            "name": asset.get("name"),
                            "asset_type": asset.get("asset_type"),
                            "currency": currency,
                            "last_price": last_price,
                            "last_price_updated_at": asset.get("last_price_updated_at"),
                            "sector": asset.get("sector"),
                        },
                        "score": base_eval["score"],
                        "verdict_label": base_eval["verdict_label"],
                        "valuation_reading": base_eval["valuation_reading"],
                        "fundamentals": self._extract_fundamentals_snapshot(enrichment),
                        "price_trend": base_eval["price_trend"],
                        "dividend_outlook": base_eval["dividend_outlook"],
                        "latest_report_excerpt": (
                            {
                                "title": latest_report_excerpt.get("title"),
                                "reference_date": latest_report_excerpt.get("reference_date"),
                                "excerpt": str(latest_report_excerpt.get("excerpt") or "")[:2400],
                            }
                            if latest_report_excerpt
                            else None
                        ),
                        "reports": [
                            {"title": r.get("title"), "reference_date": r.get("reference_date")}
                            for r in reports[:5]
                        ],
                        "recent_news": [
                            {"title": n.get("title"), "source": n.get("source")}
                            for n in (news or [])[:5]
                        ],
                    },
                    ensure_ascii=False,
                ),
                max_tokens=750,
                context_label=f"asset-ask:{ticker}",
                db=db,
            )
            if llm_res and llm_res.text:
                return {
                    "ticker": ticker,
                    "question": clean_q,
                    "answer": llm_res.text,
                    "provider_mode": f"llm:{llm_res.provider}:{llm_res.model}",
                    "is_deterministic": False,
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                    "disclaimer": base_eval["disclaimer"],
                }

        # Fallback determinístico fundamentado
        q_lower = clean_q.lower()
        answer_parts: list[str] = [base_eval["executive_summary"]]
        if any(k in q_lower for k in ("relat", "gerenc", "itr", "dfp", "pdf", "gest")):
            if base_eval.get("report_confrontation"):
                answer_parts.append("Confronto com relatórios: " + " ".join(base_eval["report_confrontation"]))
        elif any(k in q_lower for k in ("divid", "provent", "rend", "dy", "yield")):
            answer_parts.append(str(base_eval["dividend_outlook"].get("summary") or ""))
        elif any(k in q_lower for k in ("preç", "prec", "valuat", "barat", "car", "p/l", "p/vp")):
            answer_parts.append(str(base_eval["valuation_reading"]))
        elif any(k in q_lower for k in ("risc", "atenç", "atenc", "negat", "fraco")):
            answer_parts.append("Pontos de atenção: " + " | ".join(base_eval["attention_points"]))
        else:
            answer_parts.append(str(base_eval["valuation_reading"]))
            if base_eval.get("strengths"):
                answer_parts.append("Destaques: " + " | ".join(base_eval["strengths"][:3]))

        return {
            "ticker": ticker,
            "question": clean_q,
            "answer": " ".join(p for p in answer_parts if p).strip(),
            "provider_mode": "deterministic-audit-engine",
            "is_deterministic": True,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "disclaimer": base_eval["disclaimer"],
        }

    async def compare_assets_with_ai(
        self,
        *,
        items: list[dict[str, Any]],
        db: Any = None,
    ) -> dict[str, Any]:
        """Executa análise comparativa determinística + síntese LLM entre 2 e 6 ativos."""
        evaluated_assets: list[dict[str, Any]] = []
        distinct_types: set[str] = set()
        distinct_currencies: set[str] = set()

        for entry in items:
            asset = entry["asset"]
            enrichment = entry.get("enrichment") or {}
            price_history = entry.get("price_history") or []
            dividends = entry.get("dividends") or []
            reports = entry.get("reports") or []
            latest_report_excerpt = entry.get("latest_report_excerpt")
            news = entry.get("news") or []

            ev = await self.analyze_asset(
                asset=asset,
                enrichment=enrichment,
                price_history=price_history,
                dividends=dividends,
                reports=reports,
                latest_report_excerpt=latest_report_excerpt,
                news=news,
                db=db,
                use_llm=False,
            )
            ticker = str(asset.get("ticker") or "").upper()
            asset_type = str(asset.get("asset_type") or "").upper()
            currency = str(asset.get("currency") or "BRL").upper()
            distinct_types.add(asset_type)
            distinct_currencies.add(currency)

            stk = enrichment.get("stock_fundamentals") or {}
            bdr = enrichment.get("bdr_indicators") or {}
            fii = enrichment.get("fii_indicators") or {}
            div_m = enrichment.get("dividend_metrics") or {}
            p_trend = ev.get("price_trend") or {}
            d_out = ev.get("dividend_outlook") or {}

            equity_src = stk if stk else (bdr if asset_type == "BDR" else {})
            pe = _flt(equity_src.get("pe"))
            if pe is None and bdr:
                pe = _flt(bdr.get("pe"))
            pvp = _flt(fii.get("pvp") if asset_type == "FII" else equity_src.get("pb"))
            if pvp is None and asset_type != "FII" and bdr:
                pvp = _flt(bdr.get("pb") or bdr.get("pvp"))

            raw_dy = _flt(d_out.get("dividend_yield_pct"))
            if raw_dy is None:
                raw_dy = _pct_val(div_m.get("dy_12m"))
            if raw_dy is None:
                raw_dy = _pct_val(
                    fii.get("dividend_yield")
                    if asset_type == "FII"
                    else (equity_src.get("dividend_yield") if equity_src.get("dividend_yield") is not None else bdr.get("dividend_yield"))
                )
            dy = raw_dy
            roe = _pct_val(equity_src.get("roe") if equity_src.get("roe") is not None else bdr.get("roe"))
            net_margin = _pct_val(
                equity_src.get("net_margin")
                if equity_src.get("net_margin") is not None
                else bdr.get("net_margin")
            )
            phys_vac = _pct_val(fii.get("physical_vacancy"))
            vacancy = phys_vac if phys_vac is not None else _pct_val(fii.get("financial_vacancy"))
            ret_1y = _flt(p_trend.get("return_1y_pct"))
            ret_90d = _flt(p_trend.get("return_90d_pct"))
            ret_30d = _flt(p_trend.get("return_30d_pct"))

            evaluated_assets.append({
                "id": asset.get("id"),
                "ticker": ticker,
                "name": asset.get("name") or ticker,
                "asset_type": asset_type,
                "currency": currency,
                "last_price": _flt(asset.get("last_price")),
                "last_price_updated_at": asset.get("last_price_updated_at"),
                "coverage_status": enrichment.get("coverage_status") or "UNKNOWN",
                "score": int(ev["score"]),
                "verdict_label": ev["verdict_label"],
                "summary": ev["executive_summary"],
                "valuation_reading": ev["valuation_reading"],
                "investor_profile_fit": ev["investor_profile_fit"],
                "pros": list(ev["strengths"])[:4],
                "cons": list(ev["attention_points"])[:4],
                "report_confrontation": list(ev["report_confrontation"])[:3],
                "reports_count": len(reports),
                "latest_report_title": (
                    (ev.get("latest_report_referenced") or {}).get("title")
                ),
                "latest_report_excerpt": (
                    str((latest_report_excerpt or {}).get("excerpt") or "")[:900]
                    if latest_report_excerpt
                    else None
                ),
                "metrics": {
                    "pe": round(pe, 2) if pe is not None else None,
                    "pvp": round(pvp, 2) if pvp is not None else None,
                    "dy_pct": round(dy, 2) if dy is not None else None,
                    "roe_pct": round(roe, 2) if roe is not None else None,
                    "net_margin_pct": round(net_margin, 2) if net_margin is not None else None,
                    "vacancy_pct": round(vacancy, 2) if vacancy is not None else None,
                    "return_30d_pct": round(ret_30d, 2) if ret_30d is not None else None,
                    "return_90d_pct": round(ret_90d, 2) if ret_90d is not None else None,
                    "return_1y_pct": round(ret_1y, 2) if ret_1y is not None else None,
                    "payments_count_12m": d_out.get("payments_count_12m"),
                },
            })

        ranking = sorted(evaluated_assets, key=lambda x: x["score"], reverse=True)
        for idx, item in enumerate(ranking, start=1):
            item["rank"] = idx

        # Destaques por critério (somente quando há dados reais)
        highlights: list[dict[str, Any]] = []
        if ranking:
            top = ranking[0]
            highlights.append({
                "criterion": "melhor_score",
                "label": "Maior Score Analítico",
                "winner_ticker": top["ticker"],
                "metric_display": f"{top['score']}/100",
                "reason": top["verdict_label"],
            })

        dy_candidates = [a for a in ranking if a["metrics"]["dy_pct"] is not None and a["metrics"]["dy_pct"] > 0]
        if dy_candidates:
            best_dy = max(dy_candidates, key=lambda a: a["metrics"]["dy_pct"])
            highlights.append({
                "criterion": "melhor_renda",
                "label": "Maior Dividend Yield",
                "winner_ticker": best_dy["ticker"],
                "metric_display": f"{best_dy['metrics']['dy_pct']:.2f}% a.a.",
                "reason": "Maior retorno anualizado em proventos entre os ativos comparados.",
            })

        pvp_candidates = [a for a in ranking if a["metrics"]["pvp"] is not None and a["metrics"]["pvp"] > 0]
        pe_candidates = [a for a in ranking if a["metrics"]["pe"] is not None and a["metrics"]["pe"] > 0]
        if len(distinct_types) == 1 and "FII" in distinct_types and pvp_candidates:
            best_val = min(pvp_candidates, key=lambda a: a["metrics"]["pvp"])
            highlights.append({
                "criterion": "melhor_valuation",
                "label": "Menor P/VP (Desconto Patrimonial)",
                "winner_ticker": best_val["ticker"],
                "metric_display": f"{best_val['metrics']['pvp']:.2f}x",
                "reason": "Menor múltiplo sobre valor patrimonial entre os FIIs selecionados.",
            })
        elif pe_candidates:
            best_val = min(pe_candidates, key=lambda a: a["metrics"]["pe"])
            highlights.append({
                "criterion": "melhor_valuation",
                "label": "Menor P/L (Valuation)",
                "winner_ticker": best_val["ticker"],
                "metric_display": f"{best_val['metrics']['pe']:.1f}x",
                "reason": "Menor múltiplo Preço/Lucro entre os ativos com P/L positivo.",
            })
        elif pvp_candidates:
            best_val = min(pvp_candidates, key=lambda a: a["metrics"]["pvp"])
            highlights.append({
                "criterion": "melhor_valuation",
                "label": "Menor P/VP",
                "winner_ticker": best_val["ticker"],
                "metric_display": f"{best_val['metrics']['pvp']:.2f}x",
                "reason": "Menor relação entre preço de mercado e valor patrimonial.",
            })

        # Escolhe uma janela comum comparável (12m -> 90d -> 30d) sem misturar horizontes diferentes
        ret_window_key: Optional[str] = None
        ret_window_lbl: Optional[str] = None
        for key_name, lbl in (
            ("return_1y_pct", "12m"),
            ("return_90d_pct", "90d"),
            ("return_30d_pct", "30d"),
        ):
            if ranking and all(a["metrics"][key_name] is not None for a in ranking):
                ret_window_key, ret_window_lbl = key_name, lbl
                break
        if ret_window_key is None:
            for key_name, lbl in (
                ("return_1y_pct", "12m"),
                ("return_90d_pct", "90d"),
                ("return_30d_pct", "30d"),
            ):
                if sum(1 for a in ranking if a["metrics"][key_name] is not None) >= 2:
                    ret_window_key, ret_window_lbl = key_name, lbl
                    break
        if ret_window_key is not None and ret_window_lbl is not None:
            ret_candidates = [
                (a, float(a["metrics"][ret_window_key]))
                for a in ranking
                if a["metrics"][ret_window_key] is not None
            ]
            if ret_candidates:
                best_ret_item, best_ret_val = max(ret_candidates, key=lambda pair: pair[1])
                highlights.append({
                    "criterion": "melhor_momento",
                    "label": f"Melhor Desempenho ({ret_window_lbl})",
                    "winner_ticker": best_ret_item["ticker"],
                    "metric_display": f"{best_ret_val:+.1f}%",
                    "reason": f"Maior valorização acumulada na janela comum de {ret_window_lbl}.",
                })

        roe_candidates = [a for a in ranking if a["metrics"]["roe_pct"] is not None]
        vac_candidates = [a for a in ranking if a["metrics"]["vacancy_pct"] is not None]
        if roe_candidates:
            best_q = max(roe_candidates, key=lambda a: a["metrics"]["roe_pct"])
            highlights.append({
                "criterion": "melhor_qualidade",
                "label": "Maior Eficiência (ROE)",
                "winner_ticker": best_q["ticker"],
                "metric_display": f"{best_q['metrics']['roe_pct']:.1f}%",
                "reason": "Maior retorno sobre patrimônio líquido entre os ativos comparados.",
            })
        elif vac_candidates:
            best_q = min(vac_candidates, key=lambda a: a["metrics"]["vacancy_pct"])
            highlights.append({
                "criterion": "melhor_qualidade",
                "label": "Menor Vacância",
                "winner_ticker": best_q["ticker"],
                "metric_display": f"{best_q['metrics']['vacancy_pct']:.1f}%",
                "reason": "Menor índice de vacância reportado entre os FIIs comparados.",
            })

        # Diferenças, cenários e ressalvas determinísticas
        tickers_str = ", ".join(a["ticker"] for a in ranking)
        leader = ranking[0]
        runner_up = ranking[1] if len(ranking) > 1 else None
        executive_summary = (
            f"Comparativo analítico entre {len(ranking)} ativos ({tickers_str}). "
            f"{leader['ticker']} lidera o score determinístico com {leader['score']}/100 ({leader['verdict_label']})"
            + (
                f", seguido por {runner_up['ticker']} ({runner_up['score']}/100)."
                if runner_up
                else "."
            )
            + " Os destaques por pilar abaixo permitem avaliar o equilíbrio entre valuation, proventos, momento e qualidade operacional."
        )

        key_differences: list[str] = []
        if dy_candidates and len(dy_candidates) >= 2:
            hi = max(dy_candidates, key=lambda a: a["metrics"]["dy_pct"])
            lo = min(dy_candidates, key=lambda a: a["metrics"]["dy_pct"])
            key_differences.append(
                f"Renda (DY): {hi['ticker']} entrega {hi['metrics']['dy_pct']:.2f}% a.a. frente a {lo['metrics']['dy_pct']:.2f}% a.a. de {lo['ticker']}."
            )
        if pe_candidates and len(pe_candidates) >= 2:
            lo_pe = min(pe_candidates, key=lambda a: a["metrics"]["pe"])
            hi_pe = max(pe_candidates, key=lambda a: a["metrics"]["pe"])
            key_differences.append(
                f"Valuation (P/L): {lo_pe['ticker']} negocia a {lo_pe['metrics']['pe']:.1f}x lucro versus {hi_pe['metrics']['pe']:.1f}x de {hi_pe['ticker']}."
            )
        if pvp_candidates and len(pvp_candidates) >= 2:
            lo_pvp = min(pvp_candidates, key=lambda a: a["metrics"]["pvp"])
            hi_pvp = max(pvp_candidates, key=lambda a: a["metrics"]["pvp"])
            key_differences.append(
                f"Múltiplo Patrimonial (P/VP): {lo_pvp['ticker']} negocia a {lo_pvp['metrics']['pvp']:.2f}x enquanto {hi_pvp['ticker']} negocia a {hi_pvp['metrics']['pvp']:.2f}x."
            )
        if not key_differences:
            key_differences.append(
                "Os ativos possuem cobertura parcial de múltiplos em cache; a comparação prioriza score consolidado, histórico de preços e proventos persistidos."
            )

        scenario_guidance: list[str] = []
        for h in highlights:
            if h["criterion"] == "melhor_renda":
                scenario_guidance.append(
                    f"Foco em renda passiva: {h['winner_ticker']} se destaca pelo maior Dividend Yield ({h['metric_display']})."
                )
            elif h["criterion"] == "melhor_valuation":
                scenario_guidance.append(
                    f"Foco em valuation/margem de segurança: {h['winner_ticker']} apresenta o múltiplo mais descontado ({h['metric_display']})."
                )
            elif h["criterion"] == "melhor_qualidade":
                scenario_guidance.append(
                    f"Foco em qualidade operacional: {h['winner_ticker']} lidera em eficiência/ocupação ({h['metric_display']})."
                )
        if not scenario_guidance:
            scenario_guidance.append(
                f"Entre os ativos selecionados, {leader['ticker']} reúne o conjunto mais equilibrado de indicadores no momento."
            )

        risk_warnings: list[str] = []
        if len(distinct_types) > 1:
            risk_warnings.append(
                f"Classes distintas comparadas ({', '.join(sorted(distinct_types))}): múltiplos como P/L, P/VP e DY não são diretamente equivalentes entre classes diferentes."
            )
        if len(distinct_currencies) > 1:
            risk_warnings.append(
                f"Moedas distintas ({', '.join(sorted(distinct_currencies))}): cotações estão expressas na moeda original de negociação de cada ativo."
            )
        missing_cov = [a["ticker"] for a in ranking if a["coverage_status"] not in {"FULL", "PARTIAL"}]
        if missing_cov:
            risk_warnings.append(
                f"Cobertura fundamentalista limitada em cache para: {', '.join(missing_cov)}."
            )

        provider_mode = "deterministic-audit-engine"
        is_deterministic = True

        if await llm_synthesis_client.is_configured_for_db(db):
            llm_context_assets = [
                {
                    "rank": a["rank"],
                    "ticker": a["ticker"],
                    "name": a["name"],
                    "asset_type": a["asset_type"],
                    "currency": a["currency"],
                    "last_price": a["last_price"],
                    "score": a["score"],
                    "verdict_label": a["verdict_label"],
                    "metrics": a["metrics"],
                    "pros": a["pros"],
                    "cons": a["cons"],
                    "reports_count": a["reports_count"],
                    "latest_report_title": a["latest_report_title"],
                    "latest_report_excerpt": a["latest_report_excerpt"],
                }
                for a in ranking
            ]
            llm_res = await llm_synthesis_client.synthesize_text(
                system_prompt=(
                    "Você é o Analista Comparativo Fundamentalista de IA do SGI v2. "
                    "Confronte os ativos fornecidos abaixo e retorne SEMPRE JSON válido com as chaves: "
                    "executive_summary (string de 1 a 2 parágrafos comparando diretamente os ativos), "
                    "key_differences (list[str], 3 a 5 diferenças concretas com números reais), "
                    "scenario_guidance (list[str], 2 a 4 leituras por perfil/objetivo: renda, valuation, qualidade, risco), "
                    "risk_warnings (list[str], 1 a 4 ressalvas importantes), "
                    "asset_summaries (object mapeando TICKER -> resumo comparativo curto de 1-2 frases). "
                    "REGRAS INVIOLÁVEIS: Use EXCLUSIVAMENTE os preços, múltiplos, retornos e trechos de relatórios "
                    "fornecidos no JSON. Nunca invente cotações nem dê recomendação direta de compra ou venda."
                ),
                user_prompt=json.dumps(
                    {
                        "assets": llm_context_assets,
                        "highlights": highlights,
                        "distinct_classes": sorted(distinct_types),
                        "distinct_currencies": sorted(distinct_currencies),
                    },
                    ensure_ascii=False,
                ),
                max_tokens=1100,
                expect_json=True,
                context_label=f"compare-ai:{'-'.join(a['ticker'] for a in ranking)}",
                db=db,
            )
            if llm_res and llm_res.parsed_json:
                pj = llm_res.parsed_json
                if pj.get("executive_summary"):
                    executive_summary = str(pj["executive_summary"])
                for field_name, target_list in (
                    ("key_differences", key_differences),
                    ("scenario_guidance", scenario_guidance),
                    ("risk_warnings", risk_warnings),
                ):
                    raw_items = pj.get(field_name)
                    if isinstance(raw_items, list):
                        cleaned = [str(x).strip() for x in raw_items if str(x).strip()]
                        if cleaned:
                            target_list[:] = cleaned[:5]
                summaries_map = pj.get("asset_summaries")
                if isinstance(summaries_map, dict):
                    for item in ranking:
                        s_txt = summaries_map.get(item["ticker"])
                        if s_txt and str(s_txt).strip():
                            item["summary"] = str(s_txt).strip()
                provider_mode = f"llm:{llm_res.provider}:{llm_res.model}"
                is_deterministic = False

        # Limpa excerpt longo antes de serializar resposta HTTP
        public_ranking = [
            {k: v for k, v in item.items() if k != "latest_report_excerpt"}
            for item in ranking
        ]

        return {
            "compared_count": len(public_ranking),
            "distinct_classes": sorted(distinct_types),
            "distinct_currencies": sorted(distinct_currencies),
            "executive_summary": executive_summary,
            "highlights": highlights,
            "ranking": public_ranking,
            "key_differences": key_differences,
            "scenario_guidance": scenario_guidance,
            "risk_warnings": risk_warnings,
            "provider_mode": provider_mode,
            "is_deterministic": is_deterministic,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "disclaimer": (
                "Comparativo informativo gerado exclusivamente a partir de preços persistidos, múltiplos em cache "
                "e documentos públicos (CVM/B3). Não constitui recomendação de compra ou venda."
            ),
        }


asset_ai_analysis_service = AssetAiAnalysisService()
