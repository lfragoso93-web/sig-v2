"""Testes da expansão de IA para Análise de Ativos (JSON estruturado + Q&A) e Comparador de Ativos."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from app.services.asset_ai_analysis_service import asset_ai_analysis_service
from app.services.llm_synthesis_client import LlmSynthesisResult


@pytest.mark.asyncio
async def test_analyze_asset_enriches_structured_fields_when_llm_configured() -> None:
    fake_llm = LlmSynthesisResult(
        text="{}",
        provider="openrouter",
        model="openrouter/free",
        parsed_json={
            "executive_summary": "Síntese LLM fundamentada para ITUB4 a R$ 35,00.",
            "valuation_reading": "P/L 8,5x e ROE 21% sugerem valuation equilibrado.",
            "investor_profile_fit": "Perfil renda e qualidade bancária.",
            "strengths": ["ROE consistente de 21%", "Dividend yield atrativo"],
            "attention_points": ["Ciclo de crédito doméstico"],
            "report_confrontation": ["ITR confirma rentabilidade recorrente acima de 20%."],
        },
    )
    with (
        patch(
            "app.services.asset_ai_analysis_service.llm_synthesis_client.is_configured_for_db",
            new=AsyncMock(return_value=True),
        ),
        patch(
            "app.services.asset_ai_analysis_service.llm_synthesis_client.synthesize_text",
            new=AsyncMock(return_value=fake_llm),
        ),
    ):
        res = await asset_ai_analysis_service.analyze_asset(
            asset={"ticker": "ITUB4", "name": "Itaú Unibanco", "asset_type": "ACAO", "currency": "BRL", "last_price": 35.0},
            enrichment={"stock_fundamentals": {"pe": 8.5, "pb": 1.8, "roe": 21.0, "dividend_yield": 7.2}},
            price_history=[{"timestamp": "2026-10-01", "close": 33.0}, {"timestamp": "2026-11-01", "close": 35.0}],
            dividends=[],
            reports=[],
        )

    assert res["is_deterministic"] is False
    assert res["provider_mode"] == "llm:openrouter:openrouter/free"
    assert "ITUB4" in res["executive_summary"]
    assert "P/L 8,5x" in res["valuation_reading"]
    assert res["investor_profile_fit"] == "Perfil renda e qualidade bancária."
    assert res["strengths"] == ["ROE consistente de 21%", "Dividend yield atrativo"]


@pytest.mark.asyncio
async def test_answer_asset_question_deterministic_fallback() -> None:
    with patch(
        "app.services.asset_ai_analysis_service.llm_synthesis_client.is_configured_for_db",
        new=AsyncMock(return_value=False),
    ):
        res = await asset_ai_analysis_service.answer_asset_question(
            question="Como está o valuation e o P/VP deste fundo?",
            asset={"ticker": "HGLG11", "name": "CSHG Logística", "asset_type": "FII", "currency": "BRL", "last_price": 158.0},
            enrichment={"fii_indicators": {"pvp": 0.97, "nav_per_share": 162.8, "dividend_yield": 8.6}},
            price_history=[{"timestamp": "2026-11-01", "close": 158.0}],
            dividends=[],
            reports=[],
        )

    assert res["ticker"] == "HGLG11"
    assert res["is_deterministic"] is True
    assert "0.97" in res["answer"]


@pytest.mark.asyncio
async def test_compare_assets_with_ai_ranks_and_builds_highlights_deterministically() -> None:
    items = [
        {
            "asset": {"id": 1, "ticker": "ITUB4", "name": "Itaú Unibanco", "asset_type": "ACAO", "currency": "BRL", "last_price": 35.0},
            "enrichment": {
                "coverage_status": "FULL",
                "stock_fundamentals": {"pe": 8.5, "pb": 1.8, "roe": 21.0, "net_margin": 19.5, "dividend_yield": 7.0},
                "dividend_metrics": {"dy_12m": 7.0, "payments_count_12m": 12},
            },
            "price_history": [{"timestamp": "2025-11-01", "close": 30.0}, {"timestamp": "2026-11-01", "close": 35.0}],
            "dividends": [{"ex_date": "2026-10-01", "value_per_unit": 0.25}],
            "reports": [{"title": "ITR 3T26"}],
            "latest_report_excerpt": None,
            "news": [],
        },
        {
            "asset": {"id": 2, "ticker": "BBAS3", "name": "Banco do Brasil", "asset_type": "ACAO", "currency": "BRL", "last_price": 26.0},
            "enrichment": {
                "coverage_status": "FULL",
                "stock_fundamentals": {"pe": 4.5, "pb": 0.85, "roe": 18.0, "net_margin": 16.0, "dividend_yield": 10.2},
                "dividend_metrics": {"dy_12m": 10.2, "payments_count_12m": 8},
            },
            "price_history": [{"timestamp": "2025-11-01", "close": 25.0}, {"timestamp": "2026-11-01", "close": 26.0}],
            "dividends": [{"ex_date": "2026-10-01", "value_per_unit": 0.45}],
            "reports": [],
            "latest_report_excerpt": None,
            "news": [],
        },
    ]

    with patch(
        "app.services.asset_ai_analysis_service.llm_synthesis_client.is_configured_for_db",
        new=AsyncMock(return_value=False),
    ):
        res = await asset_ai_analysis_service.compare_assets_with_ai(items=items)

    assert res["compared_count"] == 2
    assert res["is_deterministic"] is True
    assert len(res["ranking"]) == 2
    assert res["ranking"][0]["rank"] == 1
    assert res["ranking"][1]["rank"] == 2
    by_crit = {h["criterion"]: h for h in res["highlights"]}
    assert by_crit["melhor_renda"]["winner_ticker"] == "BBAS3"
    assert by_crit["melhor_valuation"]["winner_ticker"] == "BBAS3"
    assert by_crit["melhor_qualidade"]["winner_ticker"] == "ITUB4"
    assert by_crit["melhor_momento"]["winner_ticker"] == "ITUB4"
    assert len(res["key_differences"]) >= 2
    assert len(res["scenario_guidance"]) >= 2
