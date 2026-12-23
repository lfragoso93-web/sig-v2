"""Testes unitários da rota Open Finance do SGI (mapeamento, contrato RF, delta e importação canônica)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import BackgroundTasks

from app.routers.open_finance import (
    OpenFinanceImportItem,
    OpenFinanceImportRequest,
    _build_fixed_income_contract,
    _map_pluggy_asset_type,
    _resolve_import_ticker,
    import_open_finance_investments,
)


def test_map_pluggy_asset_type():
    assert _map_pluggy_asset_type("EQUITY", "STOCK", "PETROBRAS") == "ACAO"
    assert _map_pluggy_asset_type("EQUITY", "REAL_ESTATE_FUND", "VALORA") == "FII"
    assert _map_pluggy_asset_type("EQUITY", "BDR", "NVIDIA CORP") == "BDR"
    assert _map_pluggy_asset_type("ETF", "ETF", "BOVA11") == "ETF_NACIONAL"
    assert _map_pluggy_asset_type("FIXED_INCOME", "TREASURY", "Tesouro Renda+ 2065") == "TESOURO_DIRETO"
    assert _map_pluggy_asset_type("FIXED_INCOME", "CDB", "CDB - BANCO INTER S.A") == "RENDA_FIXA"
    assert _map_pluggy_asset_type("OTHER", None, "Outro") == "OUTRO"


def test_resolve_import_ticker():
    assert _resolve_import_ticker(code="pomo4 ", name="Marcopolo", asset_type="ACAO", due_date=None) == "POMO4"
    assert (
        _resolve_import_ticker(
            code="BRSTNCNAP088",
            name="Tesouro Renda+ Aposentadoria Extra 2065",
            asset_type="TESOURO_DIRETO",
            due_date="2084-12-15",
        )
        == "TESOURO RENDA+ APOSENTADORIA EXTRA 2065"
    )
    assert (
        _resolve_import_ticker(
            code=None,
            name="CDB - BANCO INTER S.A",
            asset_type="RENDA_FIXA",
            due_date="2027-06-01",
        )
        == "CDB - BANCO INTER SA 2027"
    )


def test_build_fixed_income_contract():
    cdb = _build_fixed_income_contract(
        name="CDB Banco Inter 102% CDI",
        subtype="CDB",
        institution="Banco Inter",
        rate=102.0,
        rate_type="CDI",
        due_date="2028-01-15",
    )
    assert cdb.product_type == "CDB"
    assert cdb.indexer == "CDI"
    assert cdb.rate_unit == "PERCENT_OF_INDEXER"
    assert cdb.rate_value == Decimal("102.0")
    assert cdb.maturity_date == date(2028, 1, 15)
    assert cdb.tax_exempt is False

    lci = _build_fixed_income_contract(
        name="LCI IPCA+ 6%",
        subtype="LCI",
        institution="Banco Inter",
        rate=6.0,
        rate_type="IPCA",
        due_date="2029-05-01",
    )
    assert lci.product_type == "LCI"
    assert lci.indexer == "IPCA_PLUS"
    assert lci.rate_unit == "ANNUAL_SPREAD_PERCENT"
    assert lci.tax_exempt is True


@pytest.mark.asyncio
async def test_import_open_finance_investments_deduplicates_builds_fi_contract_and_imports_delta():
    fake_user = SimpleNamespace(id=7, email="user@example.com", is_active=True)
    fake_existing_result = MagicMock()
    fake_existing_result.all.return_value = [
        ("VGIA11", "buy", Decimal("10"), "Importado via Open Finance [OpenFinance:already-imported-id]"),
        ("POMO4", "buy", Decimal("20"), "Compra manual"),
    ]
    fake_catalog_result = MagicMock()
    fake_catalog_result.scalars.return_value.all.return_value = []

    fake_db = MagicMock()
    fake_db.execute = AsyncMock(side_effect=[fake_existing_result, fake_catalog_result, fake_catalog_result])
    fake_db.rollback = AsyncMock()

    req = OpenFinanceImportRequest(
        portfolio_id=10,
        items=[
            OpenFinanceImportItem(
                external_id="already-imported-id",
                name="VGIA11",
                code="VGIA11",
                type="EQUITY",
                subtype="REAL_ESTATE_FUND",
                quantity=10,
                balance=95.0,
                amount=90.0,
            ),
            OpenFinanceImportItem(
                external_id="new-cdb-id",
                name="CDB - BANCO INTER S.A",
                code=None,
                type="FIXED_INCOME",
                subtype="CDB",
                institution="Banco Inter",
                quantity=0,
                balance=1500.0,
                amount=1400.0,
                issue_date="2026-01-15",
                due_date="2028-01-15",
                rate=102.0,
                rate_type="CDI",
            ),
            OpenFinanceImportItem(
                external_id="pomo4-delta-id",
                name="POMO4",
                code="POMO4",
                type="EQUITY",
                subtype="STOCK",
                quantity=30,
                balance=93.0,
                amount=93.0,
                import_delta_only=True,
            ),
        ],
    )

    bg = BackgroundTasks()
    with (
        patch(
            "app.routers.open_finance.get_accessible_portfolio",
            new_callable=AsyncMock,
            return_value=SimpleNamespace(id=10),
        ),
        patch(
            "app.routers.open_finance.create_transaction_record",
            new_callable=AsyncMock,
        ) as mock_writer,
    ):
        resp = await import_open_finance_investments(
            payload=req,
            background_tasks=bg,
            current_user=fake_user,
            db=fake_db,
        )

    assert resp["imported_count"] == 2
    assert resp["skipped_count"] == 1
    assert resp["errors"] == []
    assert mock_writer.await_count == 2

    # 1st call: CDB with structured FixedIncomeContractCreate
    cdb_tx = mock_writer.await_args_list[0].kwargs["payload"]
    assert cdb_tx.asset_type == "RENDA_FIXA"
    assert cdb_tx.quantity == 1.0
    assert cdb_tx.price == 1400.0
    assert cdb_tx.fixed_income_contract is not None
    assert cdb_tx.fixed_income_contract.product_type == "CDB"
    assert cdb_tx.fixed_income_contract.indexer == "CDI"
    assert cdb_tx.fixed_income_contract.rate_value == Decimal("102.0")

    # 2nd call: POMO4 delta (+10 shares at 93/30 = 3.10)
    delta_tx = mock_writer.await_args_list[1].kwargs["payload"]
    assert delta_tx.ticker == "POMO4"
    assert delta_tx.quantity == 10.0
    assert delta_tx.price == 3.1
    assert "[OpenFinanceDelta:" in (delta_tx.notes or "")
    assert len(bg.tasks) == 2
