"""Testes unitários da rota Open Finance do SGI (mapeamento, ticker e importação canônica)."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import BackgroundTasks

from app.routers.open_finance import (
    OpenFinanceImportItem,
    OpenFinanceImportRequest,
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


@pytest.mark.asyncio
async def test_import_open_finance_investments_deduplicates_and_uses_canonical_writer():
    fake_user = SimpleNamespace(id=7, email="user@example.com")
    fake_result = MagicMock()
    fake_result.scalars.return_value.all.return_value = [
        "Importado via Open Finance [OpenFinance:already-imported-id]"
    ]
    fake_db = MagicMock()
    fake_db.execute = AsyncMock(return_value=fake_result)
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
                external_id="zero-item-id",
                name="CDB ZERADO",
                type="FIXED_INCOME",
                subtype="CDB",
                quantity=0,
                balance=0.0,
                amount=0.0,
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

    assert resp["imported_count"] == 1
    assert resp["skipped_count"] == 1
    assert len(resp["errors"]) == 1
    assert mock_writer.await_count == 1

    call_kwargs = mock_writer.await_args.kwargs
    assert call_kwargs["portfolio_id"] == 10
    tx_payload = call_kwargs["payload"]
    assert tx_payload.asset_type == "RENDA_FIXA"
    assert tx_payload.quantity == 1.0
    assert tx_payload.price == 1400.0
    assert tx_payload.date == date(2026, 1, 15)
    assert "[OpenFinance:new-cdb-id]" in (tx_payload.notes or "")
    assert len(bg.tasks) == 2
