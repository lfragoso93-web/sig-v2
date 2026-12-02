"""Testes da Onda 4 — IA da carteira ancorada em preços reais do banco, análise por classe e por ativo com relatórios gerenciais."""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.database import Base
from app.models.asset import Asset
from app.models.asset_dividend import AssetDividend
from app.models.asset_price import AssetPrice
from app.models.fx_rate import FxRate
from app.models.portfolio import Portfolio
from app.models.user import User
from app.schemas.portfolio_analysis import (
    ClassAllocationAnalysis,
    ClassAnalysisDetail,
    ClassConcentrationAnalysis,
    ClassFixedIncomeAnalysis,
    ClassIncomeAnalysis,
    ConcentrationRiskLevel,
    PortfolioConsolidatedAnalysisResponse,
    RebalanceAction,
    TopAssetConcentration,
)
from app.services.portfolio_ai_analysis_service import (
    DeterministicAuditExplainer,
    PortfolioAiAnalysisService,
)


def _sample_analysis() -> PortfolioConsolidatedAnalysisResponse:
    return PortfolioConsolidatedAnalysisResponse(
        portfolio_id=1,
        portfolio_name="Carteira Ativa Real",
        reference_date="2026-12-01",
        total_value=50000.0,
        overall_health_score=80,
        max_divergence_class="FIIs",
        classes_analyzed_count=2,
        rebalance_priority_classes=["FIIs"],
        classes=[
            ClassAnalysisDetail(
                asset_type="ACAO",
                label="Ações",
                health_score=85,
                allocation=ClassAllocationAnalysis(
                    current_value=30000.0,
                    current_weight_pct=60.0,
                    target_weight_pct=50.0,
                    target_value=25000.0,
                    gap_weight_pct=10.0,
                    gap_value=5000.0,
                    rebalance_action=RebalanceAction.REDUCE,
                    suggested_action_label="Aguardar",
                ),
                concentration=ClassConcentrationAnalysis(
                    asset_count=1,
                    top_asset=TopAssetConcentration(
                        ticker="ITUB4",
                        name="Itaú Unibanco PN",
                        current_value=30000.0,
                        weight_in_class_pct=100.0,
                        weight_in_portfolio_pct=60.0,
                    ),
                    hhi_score=1.0,
                    risk_level=ConcentrationRiskLevel.CRITICAL,
                    risk_label="Crítico",
                    status_message="Concentração em ativo único",
                ),
                income=ClassIncomeAnalysis(
                    is_applicable=True,
                    total_proventos=1500.0,
                    weighted_dy_pct=5.0,
                    top_income_asset="ITUB4",
                    status_label="Ativo",
                ),
                fixed_income=ClassFixedIncomeAnalysis(is_applicable=False),
                key_findings=[],
            ),
            ClassAnalysisDetail(
                asset_type="FII",
                label="FIIs",
                health_score=75,
                allocation=ClassAllocationAnalysis(
                    current_value=20000.0,
                    current_weight_pct=40.0,
                    target_weight_pct=50.0,
                    target_value=25000.0,
                    gap_weight_pct=-10.0,
                    gap_value=-5000.0,
                    rebalance_action=RebalanceAction.BUY,
                    suggested_action_label="Aportar",
                ),
                concentration=ClassConcentrationAnalysis(
                    asset_count=1,
                    top_asset=TopAssetConcentration(
                        ticker="HGLG11",
                        name="CSHG Logística FII",
                        current_value=20000.0,
                        weight_in_class_pct=100.0,
                        weight_in_portfolio_pct=40.0,
                    ),
                    hhi_score=1.0,
                    risk_level=ConcentrationRiskLevel.WARNING,
                    risk_label="Atenção",
                    status_message="Concentração elevada",
                ),
                income=ClassIncomeAnalysis(
                    is_applicable=True,
                    total_proventos=1800.0,
                    weighted_dy_pct=9.0,
                    top_income_asset="HGLG11",
                    status_label="Ativo",
                ),
                fixed_income=ClassFixedIncomeAnalysis(is_applicable=False),
                key_findings=[],
            ),
        ],
    )


def test_determine_posture_recognizes_singular_canonical_asset_types():
    explainer = DeterministicAuditExplainer()
    posture_label, _ = explainer._determine_posture(_sample_analysis().classes)
    # 60% in singular "ACAO" -> must be classified as Arrojada, NOT Equilibrada
    assert "Arrojada" in posture_label


@pytest.mark.asyncio
async def test_simulate_contribution_uses_real_held_positions_and_real_prices():
    real_groups = [
        {
            "label": "FIIs",
            "total_value": 20000.0,
            "total_invested": 18000.0,
            "positions": [
                {
                    "ticker": "HGLG11",
                    "asset_type": "FII",
                    "asset_label": "CSHG Logística FII",
                    "quantity": 125.0,
                    "average_price": 144.0,
                    "average_price_brl": 144.0,
                    "current_price": 154.32,
                    "current_price_brl": 154.32,
                    "current_value": 19290.0,
                    "invested_value": 18000.0,
                    "variation_percent": 7.17,
                    "proventos": 1800.0,
                    "currency": "BRL",
                    "quote_updated_at": "2026-12-01T18:00:00Z",
                }
            ],
        }
    ]
    service = PortfolioAiAnalysisService(AsyncMock())
    service.analysis_service.get_portfolio_analysis = AsyncMock(return_value=_sample_analysis())

    with patch(
        "app.services.portfolio_ai_analysis_service.get_canonical_portfolio_positions",
        AsyncMock(return_value=real_groups),
    ):
        sim = await service.simulate_contribution(portfolio_id=1, user_id=1, amount=3086.40, strategy="proventos")

    assert len(sim.suggested_assets) == 1
    asset_rec = sim.suggested_assets[0]
    assert asset_rec.ticker == "HGLG11"
    assert asset_rec.is_held_in_portfolio is True
    assert asset_rec.price_source == "portfolio_position"
    assert asset_rec.current_price == 154.32
    assert asset_rec.suggested_quantity == pytest.approx(20.0, abs=0.01)


@pytest.mark.asyncio
async def test_simulate_contribution_catalog_fallback_uses_db_price_and_fx_not_hardcoded():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    try:
        async with factory() as db:
            aapl = Asset(
                ticker="AAPL",
                name="Apple Inc",
                asset_type="STOCK",
                currency="USD",
                last_price=Decimal("250.00"),
                last_price_updated_at=datetime(2026, 12, 1, 18, 0, tzinfo=timezone.utc),
            )
            db.add(aapl)
            db.add(FxRate(pair="USD-BRL", rate_date=date(2026, 12, 1), rate=Decimal("6.00")))
            await db.commit()

            analysis = PortfolioConsolidatedAnalysisResponse(
                portfolio_id=1,
                portfolio_name="Carteira Global",
                reference_date="2026-12-01",
                total_value=10000.0,
                overall_health_score=70,
                max_divergence_class="Stocks",
                classes_analyzed_count=1,
                rebalance_priority_classes=["Stocks"],
                classes=[
                    ClassAnalysisDetail(
                        asset_type="STOCK",
                        label="Stocks",
                        health_score=70,
                        allocation=ClassAllocationAnalysis(
                            current_value=0.0,
                            current_weight_pct=0.0,
                            target_weight_pct=100.0,
                            target_value=10000.0,
                            gap_weight_pct=-100.0,
                            gap_value=-10000.0,
                            rebalance_action=RebalanceAction.BUY,
                            suggested_action_label="Aportar",
                        ),
                        concentration=ClassConcentrationAnalysis(
                            asset_count=0,
                            risk_level=ConcentrationRiskLevel.LOW,
                            risk_label="Sem ativos",
                            status_message="Sem ativos",
                        ),
                        income=ClassIncomeAnalysis(
                            is_applicable=True,
                            total_proventos=0.0,
                            status_label="Sem proventos",
                        ),
                        fixed_income=ClassFixedIncomeAnalysis(is_applicable=False),
                        key_findings=[],
                    )
                ],
            )
            service = PortfolioAiAnalysisService(db)
            service.analysis_service.get_portfolio_analysis = AsyncMock(return_value=analysis)

            with patch(
                "app.services.portfolio_ai_analysis_service.get_canonical_portfolio_positions",
                AsyncMock(return_value=[]),
            ):
                sim = await service.simulate_contribution(portfolio_id=1, user_id=1, amount=3000.0, strategy="patrimonio")

            assert len(sim.suggested_assets) == 1
            rec = sim.suggested_assets[0]
            assert rec.ticker == "AAPL"
            assert rec.is_held_in_portfolio is False
            assert rec.price_source == "database_catalog"
            # 250 USD * 6.00 BRL = R$ 1500.00 (NOT hardcoded 220!)
            assert rec.current_price == 1500.0
            assert rec.suggested_quantity == 2.0
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_class_and_asset_ai_analysis_integrate_db_data_and_management_reports():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    try:
        async with factory() as db:
            user = User(email="ai@test.local", hashed_password="x", name="AI", is_active=True)
            db.add(user)
            await db.flush()
            portfolio = Portfolio(user_id=user.id, name="Carteira Ativa Real", is_active=True)
            db.add(portfolio)
            await db.flush()

            hglg = Asset(
                ticker="HGLG11",
                name="CSHG Logística FII",
                asset_type="FII",
                currency="BRL",
                last_price=Decimal("154.50"),
            )
            db.add(hglg)
            await db.flush()
            db.add_all([
                AssetPrice(
                    asset_id=hglg.id,
                    timestamp=datetime(2026, 9, 1, 18, 0, tzinfo=timezone.utc),
                    close=Decimal("150.00"),
                    source="b3",
                ),
                AssetPrice(
                    asset_id=hglg.id,
                    timestamp=datetime(2026, 12, 1, 18, 0, tzinfo=timezone.utc),
                    close=Decimal("154.50"),
                    source="b3",
                ),
                AssetDividend(
                    asset_id=hglg.id,
                    record_date=date(2026, 11, 1),
                    ex_date=date(2026, 11, 2),
                    payment_date=date(2026, 11, 15),
                    dividend_type="RENDIMENTO",
                    value_per_unit=Decimal("1.10"),
                    source="b3",
                ),
            ])
            await db.commit()

            real_groups = [
                {
                    "label": "FIIs",
                    "total_value": 20000.0,
                    "total_invested": 18000.0,
                    "positions": [
                        {
                            "ticker": "HGLG11",
                            "asset_type": "FII",
                            "asset_label": "CSHG Logística FII",
                            "quantity": 129.45,
                            "average_price": 139.05,
                            "average_price_brl": 139.05,
                            "current_price": 154.50,
                            "current_price_brl": 154.50,
                            "current_value": 20000.0,
                            "invested_value": 18000.0,
                            "variation_percent": 11.11,
                            "proventos": 1800.0,
                            "currency": "BRL",
                            "quote_updated_at": "2026-12-01T18:00:00Z",
                        }
                    ],
                }
            ]
            fake_enrichment = {
                "fii_indicators": {
                    "pvp": 0.96,
                    "nav_per_share": 161.0,
                    "dividend_yield": 8.6,
                    "physical_vacancy": 3.2,
                    "properties_count": 21,
                    "segment": "Logística",
                }
            }
            fake_reports = {
                "reports": [
                    {
                        "title": "Relatório Gerencial — Novembro 2026",
                        "reference_date": "2026-11-30",
                        "delivery_date": "2026-12-01",
                        "url": "https://fnet.bmfbovespa.com.br/fnet/publico/exibirDocumento?id=999",
                        "is_management_report": True,
                    }
                ],
                "latest_report_excerpt": {
                    "title": "Relatório Gerencial — Novembro 2026",
                    "reference_date": "2026-11-30",
                    "delivery_date": "2026-12-01",
                    "url": "https://fnet.bmfbovespa.com.br/fnet/publico/exibirDocumento?id=999",
                    "pages_count": 4,
                    "excerpt": "Vacância física encerrou o mês em 3,2% com resultado recorrente de R$ 1,10 por cota.",
                },
                "news": [{"title": "HGLG11 mantém distribuição de R$ 1,10", "source": "InfoMoney"}],
            }

            service = PortfolioAiAnalysisService(db)
            service.analysis_service.get_portfolio_analysis = AsyncMock(return_value=_sample_analysis())

            with patch(
                "app.services.portfolio_ai_analysis_service.get_canonical_portfolio_positions",
                AsyncMock(return_value=real_groups),
            ), patch(
                "app.services.portfolio_ai_analysis_service.asset_enrichment_service.get_cached_asset_enrichment",
                AsyncMock(return_value=fake_enrichment),
            ), patch(
                "app.services.portfolio_ai_analysis_service.asset_reports_and_news_service.get_cached_reports_and_news",
                AsyncMock(return_value=fake_reports),
            ):
                class_res = await service.get_class_ai_analysis(portfolio.id, user.id, "FII")
                assert class_res.asset_type == "FII"
                assert len(class_res.assets) == 1
                assert class_res.assets[0].ticker == "HGLG11"
                assert class_res.assets[0].current_price_brl == 154.50
                assert class_res.assets[0].has_management_report is True
                assert any("P/VP" in h for h in class_res.assets[0].fundamentals_highlights)

                asset_res = await service.get_asset_ai_analysis(portfolio.id, user.id, "HGLG11")
                assert asset_res.ticker == "HGLG11"
                assert asset_res.position.current_price_brl == 154.50
                assert asset_res.reports_count == 1
                assert asset_res.latest_report_referenced is not None
                assert "Relatório Gerencial" in asset_res.latest_report_referenced["title"]
                assert any("Relatório Gerencial" in item for item in asset_res.report_confrontation)
                assert "HGLG11" in asset_res.portfolio_fit_analysis
    finally:
        await engine.dispose()
