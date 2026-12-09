from __future__ import annotations

from typing import Any
from pydantic import BaseModel, ConfigDict, Field


class AiExplanationMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str
    model: str
    is_mock_or_deterministic: bool = True
    execution_time_ms: float = 0.0
    disclaimer: str = (
        "Análise gerada por inteligência artificial baseada estritamente nas métricas "
        "determinísticas calculadas da carteira, dados de ativos no banco e relatórios públicos. "
        "Não constitui recomendação de investimento."
    )


class ContributionScenarioDto(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: float
    description: str
    priority_class: str
    estimated_gap_reduction: str


class PortfolioAiAnalysisResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    portfolio_id: int
    portfolio_name: str
    reference_date: str
    overall_health_score: int = Field(ge=0, le=100)
    posture_label: str
    posture_summary: str
    executive_summary: str
    key_strengths: list[str] = Field(default_factory=list)
    attention_points: list[str] = Field(default_factory=list)
    rebalancing_strategy: str
    contribution_scenarios: list[ContributionScenarioDto] = Field(default_factory=list)
    metadata: AiExplanationMetadata


class ContributionSimulationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contribution_amount: float = Field(gt=0, description="Valor do aporte em reais (BRL)")
    strategy: str = Field(
        default="patrimonio",
        description="Estratégia do aporte: 'patrimonio' (Acúmulo de Patrimônio), 'proventos' (Renda Passiva) ou 'performance' (Valorização)",
    )


class ClassContributionAllocation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asset_type: str
    label: str
    current_value: float
    current_weight_pct: float
    target_weight_pct: float | None = None
    allocated_amount: float
    projected_value: float
    projected_weight_pct: float
    action_explanation: str


class AssetContributionAllocation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticker: str
    name: str
    asset_type: str
    current_quantity: float = 0.0
    current_price: float = 0.0
    current_value: float = 0.0
    suggested_amount: float
    suggested_quantity: float
    reason: str
    price_source: str = "portfolio_position"
    price_updated_at: str | None = None
    is_held_in_portfolio: bool = False
    currency: str = "BRL"


class ContributionSimulationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    portfolio_id: int
    contribution_amount: float
    strategy: str = "patrimonio"
    current_total_value: float
    projected_total_value: float
    suggested_allocations: list[ClassContributionAllocation]
    suggested_assets: list[AssetContributionAllocation] = Field(default_factory=list)
    overall_impact_summary: str
    metadata: AiExplanationMetadata


class AiQuestionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=3, max_length=500)
    context_preset: str | None = None
    history: list[dict[str, str]] = Field(default_factory=list, max_length=6)


class PortfolioIrpfAiBriefResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    portfolio_id: int
    ano: int
    executive_summary: str
    darf_highlights: list[str] = Field(default_factory=list)
    filing_checklist: list[str] = Field(default_factory=list)
    attention_points: list[str] = Field(default_factory=list)
    metadata: AiExplanationMetadata


class AiQuestionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    portfolio_id: int
    question: str
    answer: str
    key_metrics_referenced: list[str] = Field(default_factory=list)
    metadata: AiExplanationMetadata


class PortfolioClassAssetSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticker: str
    name: str
    asset_type: str
    currency: str = "BRL"
    quantity: float = 0.0
    average_price_brl: float = 0.0
    current_price_brl: float | None = None
    current_price_native: float | None = None
    quote_updated_at: str | None = None
    invested_value: float = 0.0
    current_value: float = 0.0
    variation_pct: float | None = None
    weight_in_class_pct: float = 0.0
    weight_in_portfolio_pct: float = 0.0
    dividends_received: float = 0.0
    fundamentals_highlights: list[str] = Field(default_factory=list)
    has_management_report: bool = False
    latest_report_title: str | None = None
    latest_report_date: str | None = None


class PortfolioClassAiAnalysisResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    portfolio_id: int
    portfolio_name: str
    asset_type: str
    label: str
    reference_date: str
    health_score: int = Field(ge=0, le=100)
    current_value: float
    current_weight_pct: float
    target_weight_pct: float | None = None
    gap_weight_pct: float | None = None
    rebalance_action: str
    executive_summary: str
    key_strengths: list[str] = Field(default_factory=list)
    attention_points: list[str] = Field(default_factory=list)
    action_plan: str
    reports_coverage_summary: str
    assets: list[PortfolioClassAssetSnapshot] = Field(default_factory=list)
    metadata: AiExplanationMetadata


class PortfolioAssetPositionSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_held: bool = True
    quantity: float = 0.0
    average_price_brl: float = 0.0
    current_price_brl: float | None = None
    current_price_native: float | None = None
    currency: str = "BRL"
    quote_updated_at: str | None = None
    invested_value: float = 0.0
    current_value: float = 0.0
    variation_value: float = 0.0
    variation_pct: float | None = None
    dividends_received: float = 0.0
    weight_in_class_pct: float = 0.0
    weight_in_portfolio_pct: float = 0.0
    class_label: str = ""
    class_current_weight_pct: float = 0.0
    class_target_weight_pct: float | None = None


class PortfolioAssetAiAnalysisResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    portfolio_id: int
    portfolio_name: str
    ticker: str
    name: str
    asset_type: str
    currency: str = "BRL"
    reference_date: str
    score: int = Field(ge=0, le=100)
    verdict_label: str
    position: PortfolioAssetPositionSummary
    executive_summary: str
    portfolio_fit_analysis: str
    strengths: list[str] = Field(default_factory=list)
    attention_points: list[str] = Field(default_factory=list)
    report_confrontation: list[str] = Field(default_factory=list)
    fundamentals_highlights: list[str] = Field(default_factory=list)
    price_trend: dict[str, Any] = Field(default_factory=dict)
    dividend_outlook: dict[str, Any] = Field(default_factory=dict)
    latest_report_referenced: dict[str, Any] | None = None
    reports_count: int = 0
    news_count: int = 0
    reports_refresh_pending: bool = False
    metadata: AiExplanationMetadata
