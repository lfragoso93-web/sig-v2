"""Testes dos envelopes públicos canônicos de Bens e Rendimentos."""

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from app.routers.irpf import (
    get_canonical_irpf_assets,
    get_canonical_irpf_income,
)
from app.schemas.irpf import BemDireito, JCPItem, RendimentoIsento


@pytest.mark.asyncio
async def test_canonical_assets_endpoint_returns_versioned_envelope() -> None:
    db = AsyncMock()
    user = SimpleNamespace(id=9)
    items = [
        BemDireito(
            ticker="ABCD3",
            nome="ABCD3",
            asset_type="ACAO",
            codigo_irpf="31",
            grupo_irpf="03 - Participacoes Societarias",
            quantidade=10,
            custo_medio=12.34,
            custo_total=123.40,
            moeda="BRL",
        )
    ]

    with (
        patch(
            "app.routers.irpf.read_irpf_assets",
            new=AsyncMock(return_value=items),
        ) as calculate,
    ):
        result = await get_canonical_irpf_assets(7, 2024, db, user)

    args, _ = calculate.await_args
    assert args[0] is db and args[1].user_id == 9 and args[2] == 2024
    assert result.schema_version == "irpf-assets-assessment.v1"
    assert result.total_cost_brl == Decimal("123.40")
    assert result.items == items


@pytest.mark.asyncio
async def test_canonical_income_endpoint_returns_versioned_envelope() -> None:
    db = AsyncMock()
    user = SimpleNamespace(id=9)
    dividends = [
        RendimentoIsento(
            ticker="ABCD3",
            asset_type="ACAO",
            total_recebido=80.25,
            quantidade_pgtos=2,
        )
    ]
    jcp = [
        JCPItem(
            ticker="EFGH4",
            total_bruto=100,
            ir_retido=15,
            total_liquido=85,
        )
    ]

    bundle = SimpleNamespace(
        dividends=dividends,
        jcp=jcp,
        total_dividends_brl=Decimal("80.25"),
        total_jcp_gross_brl=Decimal("100.00"),
        total_jcp_withholding_brl=Decimal("15.00"),
        total_jcp_net_brl=Decimal("85.00"),
        dividendos_acoes_br=dividends,
        rendimentos_fii=[],
        amortizacoes_fii=[],
        lucro_isento_acoes_20k_brl=Decimal("0.00"),
        renda_fixa_isenta=[],
        renda_fixa_exclusiva=[],
        dividendos_exterior=[],
        total_renda_fixa_isenta_brl=Decimal("0.00"),
        total_renda_fixa_exclusiva_brl=Decimal("0.00"),
        total_dividendos_exterior_brl=Decimal("0.00"),
    )

    with patch(
        "app.routers.irpf.read_irpf_income_bundle",
        new=AsyncMock(return_value=bundle),
    ) as calculate:
        result = await get_canonical_irpf_income(7, 2024, db, user)

    args, _ = calculate.await_args
    assert args[0] is db and args[1].user_id == 9 and args[2] == 2024
    assert result.schema_version == "irpf-income-assessment.v1"
    assert result.total_dividends_brl == Decimal("80.25")
    assert result.total_jcp_gross_brl == Decimal("100.00")
    assert result.total_jcp_withholding_brl == Decimal("15.00")
    assert result.total_jcp_net_brl == Decimal("85.00")
    assert result.dividends == dividends
    assert result.jcp == jcp
    assert result.jcp[0].precisa_darf is False