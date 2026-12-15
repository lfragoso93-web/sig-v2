"""Contratos publicos do Simulador de Rebalanceamento Tributariamente Inteligente."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class TaxRebalanceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contribution_amount: float = Field(0.0, ge=0, le=100_000_000)
    allow_sales: bool = True
    respect_tax_exemptions: bool = True
    target_overrides: dict[str, float] | None = None


class RebalanceClassPlanResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asset_type: str
    label: str
    current_value: float = Field(ge=0)
    current_pct: float = Field(ge=0)
    target_pct: float = Field(ge=0)
    projected_value: float = Field(ge=0)
    projected_pct: float = Field(ge=0)
    suggested_buy: float = Field(ge=0)
    suggested_sell: float = Field(ge=0)
    estimated_tax: float = Field(ge=0)


class RebalanceActionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["BUY", "SELL"]
    asset_type: str
    label: str
    ticker: str | None = None
    suggested_amount: float = Field(gt=0)
    estimated_quantity: float | None = None
    estimated_gain: float = 0.0
    estimated_tax: float = Field(0.0, ge=0)
    tax_status: Literal[
        "APORTE_COMPRA",
        "PREJUIZO_ZERO_IR",
        "ISENTO_ATE_20K",
        "ISENTO_ATE_35K",
        "ISENTO_RENDA_FIXA",
        "TRIBUTAVEL_15",
        "TRIBUTAVEL_20",
    ]
    reason: str


class RebalanceTaxSummaryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    acao_exemption_limit: float
    acao_sales_used_month: float = Field(ge=0)
    acao_sales_suggested: float = Field(ge=0)
    acao_exemption_remaining: float = Field(ge=0)
    cripto_exemption_limit: float
    cripto_sales_used_month: float = Field(ge=0)
    cripto_sales_suggested: float = Field(ge=0)
    cripto_exemption_remaining: float = Field(ge=0)
    total_estimated_tax: float = Field(ge=0)
    estimated_tax_saved: float = Field(ge=0)


class TaxRebalanceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reference_date: date
    current_total_value: float = Field(ge=0)
    contribution_amount: float = Field(ge=0)
    projected_total_value: float = Field(ge=0)
    total_buy_suggested: float = Field(ge=0)
    total_sell_suggested: float = Field(ge=0)
    drift_before_pct: float = Field(ge=0)
    drift_after_pct: float = Field(ge=0)
    targets_sum_pct: float = Field(ge=0)
    tax_summary: RebalanceTaxSummaryResponse
    classes: list[RebalanceClassPlanResponse]
    actions: list[RebalanceActionResponse]
    warnings: list[str]
