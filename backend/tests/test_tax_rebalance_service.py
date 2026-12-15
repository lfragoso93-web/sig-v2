"""Testes unitarios do Simulador de Rebalanceamento Tributariamente Inteligente."""

from __future__ import annotations

from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.access_context import PortfolioAccessContext
from app.core.clock import FrozenClock
from app.models.transaction import OperationType
from app.services.tax_rebalance_service import (
    READ_PORTFOLIO_REBALANCE,
    simulate_tax_aware_rebalance,
)


def _make_position(
    *,
    ticker: str,
    asset_type: str,
    current_value: float,
    invested_value: float,
    current_price_brl: float = 10.0,
) -> dict:
    return {
        "ticker": ticker,
        "asset_type": asset_type,
        "current_value": current_value,
        "invested_value": invested_value,
        "current_price_brl": current_price_brl,
    }


@pytest.mark.asyncio
async def test_tax_aware_rebalance_respects_20k_acao_exemption_and_avoids_fii_tax(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = FrozenClock(datetime(2026, 6, 15, 14, 0, tzinfo=timezone.utc))
    portfolio = SimpleNamespace(id=9, user_id=1)
    access_mock = AsyncMock(return_value=portfolio)
    monkeypatch.setattr(
        "app.services.tax_rebalance_service.get_accessible_portfolio",
        access_mock,
    )

    # Carteira de R$ 100.000:
    # - ACAO: R$ 60.000 (lucro R$ 20.000) -> alvo 30% (excesso R$ 30.000)
    # - FII:  R$ 30.000 (lucro R$ 5.000)  -> alvo 20% (excesso R$ 10.000, tributavel 20%)
    # - RENDA_FIXA: R$ 10.000             -> alvo 50% (deficit R$ 40.000)
    groups = [
        {
            "positions": [
                _make_position(
                    ticker="PETR4",
                    asset_type="ACAO",
                    current_value=60000.0,
                    invested_value=40000.0,
                    current_price_brl=30.0,
                )
            ]
        },
        {
            "positions": [
                _make_position(
                    ticker="HGLG11",
                    asset_type="FII",
                    current_value=30000.0,
                    invested_value=25000.0,
                    current_price_brl=150.0,
                )
            ]
        },
        {
            "positions": [
                _make_position(
                    ticker="CDB-120",
                    asset_type="RENDA_FIXA",
                    current_value=10000.0,
                    invested_value=10000.0,
                    current_price_brl=1.0,
                )
            ]
        },
    ]
    monkeypatch.setattr(
        "app.services.tax_rebalance_service.get_authorized_canonical_positions",
        AsyncMock(return_value=groups),
    )
    monkeypatch.setattr(
        "app.services.tax_rebalance_service.get_targets_map",
        AsyncMock(return_value={"ACAO": 30.0, "FII": 20.0, "RENDA_FIXA": 50.0}),
    )

    # Usuario ja vendeu R$ 5.000 em acoes neste mes -> sobram R$ 15.000 isentos
    db = AsyncMock()
    tx_res = MagicMock()
    tx_res.all.return_value = [
        SimpleNamespace(
            ticker="VALE3",
            date=date(2026, 6, 5),
            operation=OperationType.sell,
            asset_type="ACAO",
            quantity=100,
            price=50.0,
            fx_rate=None,
            currency="BRL",
        )
    ]
    empty_res = MagicMock()
    empty_res.all.return_value = []
    db.execute.side_effect = [tx_res, empty_res]

    access = PortfolioAccessContext.for_user(
        user_id=1,
        portfolio_id=9,
        permissions=frozenset({READ_PORTFOLIO_REBALANCE}),
    )

    result = await simulate_tax_aware_rebalance(
        db,
        access,
        contribution_amount=5000.0,
        allow_sales=True,
        respect_tax_exemptions=True,
        clock=clock,
    )

    assert (
        access_mock.await_args.kwargs["required_permission"]
        == READ_PORTFOLIO_REBALANCE
    )
    # Deve sugerir venda de exatamente R$ 15.000 em PETR4 (margem restante de 20k)
    # e ZERO em HGLG11 (FII com lucro seria tributado em 20%)
    sell_actions = [a for a in result["actions"] if a["action"] == "SELL"]
    assert len(sell_actions) == 1
    assert sell_actions[0]["ticker"] == "PETR4"
    assert sell_actions[0]["suggested_amount"] == 15000.0
    assert sell_actions[0]["estimated_tax"] == 0.0
    assert sell_actions[0]["tax_status"] == "ISENTO_ATE_20K"

    # Total disponivel para compra = 5.000 (aporte) + 15.000 (venda) = 20.000 em RENDA_FIXA
    buy_actions = [a for a in result["actions"] if a["action"] == "BUY"]
    assert len(buy_actions) == 1
    assert buy_actions[0]["asset_type"] == "RENDA_FIXA"
    assert buy_actions[0]["suggested_amount"] == 20000.0

    # IR estimado = 0 e desvio reduzido
    assert result["tax_summary"]["total_estimated_tax"] == 0.0
    assert result["tax_summary"]["acao_sales_used_month"] == 5000.0
    assert result["tax_summary"]["acao_exemption_remaining"] == 0.0
    assert result["tax_summary"]["estimated_tax_saved"] > 0
    assert result["drift_after_pct"] < result["drift_before_pct"]
    assert result["reference_date"] == date(2026, 6, 15)


@pytest.mark.asyncio
async def test_tax_aware_rebalance_prioritizes_loss_position_with_zero_tax(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = FrozenClock(datetime(2026, 6, 15, 14, 0, tzinfo=timezone.utc))
    monkeypatch.setattr(
        "app.services.tax_rebalance_service.get_accessible_portfolio",
        AsyncMock(return_value=SimpleNamespace(id=9, user_id=1)),
    )
    # FII com prejuizo latente pode ser vendido mesmo com respect_tax_exemptions=True (IR = 0)
    groups = [
        {
            "positions": [
                _make_position(
                    ticker="XPLG11",
                    asset_type="FII",
                    current_value=60000.0,
                    invested_value=70000.0,
                    current_price_brl=100.0,
                )
            ]
        },
        {
            "positions": [
                _make_position(
                    ticker="TESOURO",
                    asset_type="TESOURO_DIRETO",
                    current_value=40000.0,
                    invested_value=40000.0,
                    current_price_brl=100.0,
                )
            ]
        },
    ]
    monkeypatch.setattr(
        "app.services.tax_rebalance_service.get_authorized_canonical_positions",
        AsyncMock(return_value=groups),
    )
    monkeypatch.setattr(
        "app.services.tax_rebalance_service.get_targets_map",
        AsyncMock(return_value={"FII": 50.0, "TESOURO_DIRETO": 50.0}),
    )

    db = AsyncMock()
    tx_res = MagicMock()
    tx_res.all.return_value = []
    empty_res = MagicMock()
    empty_res.all.return_value = []
    db.execute.side_effect = [tx_res, empty_res]

    access = PortfolioAccessContext.for_user(
        user_id=1,
        portfolio_id=9,
        permissions=frozenset({READ_PORTFOLIO_REBALANCE}),
    )
    result = await simulate_tax_aware_rebalance(
        db,
        access,
        contribution_amount=0.0,
        allow_sales=True,
        respect_tax_exemptions=True,
        clock=clock,
    )

    sell_actions = [a for a in result["actions"] if a["action"] == "SELL"]
    assert len(sell_actions) == 1
    assert sell_actions[0]["ticker"] == "XPLG11"
    assert sell_actions[0]["suggested_amount"] == 10000.0
    assert sell_actions[0]["tax_status"] == "PREJUIZO_ZERO_IR"
    assert sell_actions[0]["estimated_tax"] == 0.0
    assert result["drift_after_pct"] == 0.0
