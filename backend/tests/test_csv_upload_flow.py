from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from app.routers.portfolios import (
    _localize_csv_message,
    export_portfolio_csv,
    export_portfolio_positions_csv,
    import_portfolio_csv,
)
from app.services.csv_import_service import import_transactions_csv
from fastapi import BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession


class FakeUpload:
    def __init__(self, content: bytes):
        self._content = content

    async def read(self) -> bytes:
        return self._content


@pytest.mark.asyncio
async def test_import_upload_rejects_empty_file():
    db = AsyncMock(spec=AsyncSession)

    result = await import_transactions_csv(
        db=db,
        portfolio_id=1,
        user_id=1,
        file=FakeUpload(b""),
        dry_run=True,
    )

    assert result["success"] is False
    assert result["error_count"] == 1
    assert result["global_errors"] == ["O arquivo CSV está vazio"]


@pytest.mark.asyncio
async def test_import_upload_dry_run_validates_without_persisting():
    db = AsyncMock(spec=AsyncSession)
    portfolio_result = MagicMock()
    portfolio_result.scalar_one_or_none.return_value = SimpleNamespace(id=1, user_id=7)
    duplicate_result = MagicMock()
    duplicate_result.scalar_one_or_none.return_value = None
    coverage_result = MagicMock()
    coverage_result.all.return_value = [
        SimpleNamespace(
            ticker="PETR4",
            asset_type="ACAO",
            last_price=30.0,
            price_rows=1,
        )
    ]
    db.execute.side_effect = [portfolio_result, duplicate_result, coverage_result]

    csv = (
        "ticker,asset_type,operation,quantity,price,date,fees,currency,notes\n"
        "PETR4,ACAO,buy,10,30.00,2024-01-10,0,BRL,teste\n"
    ).encode("utf-8")

    with patch(
        "app.services.csv_import_service.import_csv_transactions",
        new_callable=AsyncMock,
    ) as persist:
        result = await import_transactions_csv(
            db=db,
            portfolio_id=1,
            user_id=7,
            file=FakeUpload(csv),
            dry_run=True,
        )

    assert result["success"] is True
    assert result["imported_count"] == 0
    assert result["error_count"] == 0
    assert result["rows"][0]["status"] == "valid"
    persist.assert_not_awaited()


@pytest.mark.asyncio
async def test_import_upload_delegates_when_not_dry_run():
    db = AsyncMock(spec=AsyncSession)
    csv = (
        "ticker,asset_type,operation,quantity,price,date,fees,currency,notes\n"
        "PETR4,ACAO,buy,10,30.00,2024-01-10,0,BRL,teste\n"
    ).encode("utf-8")
    expected = {
        "success": True,
        "imported_count": 1,
        "skipped_count": 0,
        "error_count": 0,
        "rows": [],
        "global_errors": [],
    }

    with patch(
        "app.services.csv_import_service.import_csv_transactions",
        new_callable=AsyncMock,
        return_value=expected,
    ) as persist:
        result = await import_transactions_csv(
            db=db,
            portfolio_id=3,
            user_id=9,
            file=FakeUpload(csv),
            dry_run=False,
        )

    assert result == expected
    persist.assert_awaited_once()
    kwargs = persist.await_args.kwargs
    assert kwargs["portfolio_id"] == 3
    assert kwargs["user_id"] == 9
    assert "PETR4" in kwargs["content"]


def test_csv_messages_are_localized():
    assert _localize_csv_message("ticker is required") == "O campo ticker é obrigatório"
    assert _localize_csv_message(
        "Missing required headers: price, date"
    ) == "Colunas obrigatórias ausentes: price, date"
    assert "não suportado" in _localize_csv_message(
        "asset_type 'INVALIDO' not supported. Valid: ACAO, FII"
    )


@pytest.mark.asyncio
async def test_router_refreshes_caches_after_real_import():
    db = AsyncMock(spec=AsyncSession)
    current_user = SimpleNamespace(id=11)
    background_tasks = BackgroundTasks()
    service_result = {
        "success": True,
        "imported_count": 2,
        "skipped_count": 0,
        "error_count": 0,
        "rows": [],
        "global_errors": [],
    }

    with patch(
        "app.routers.portfolios.authorize_portfolio_access",
        new_callable=AsyncMock,
    ) as authorize_access, patch(
        "app.routers.portfolios.csv_import_service.import_transactions_csv",
        new_callable=AsyncMock,
        return_value=service_result,
    ), patch(
        "app.routers.portfolios.invalidate_portfolio_cache",
        new_callable=AsyncMock,
    ) as invalidate, patch(
        "app.routers.portfolios.invalidate_rentabilidade_cache",
        new_callable=AsyncMock,
    ) as invalidate_rentabilidade:
        result = await import_portfolio_csv(
            portfolio_id=5,
            file=FakeUpload(b"csv"),
            dry_run=False,
            background_tasks=background_tasks,
            db=db,
            current_user=current_user,
        )

    authorize_access.assert_awaited_once()
    access = authorize_access.await_args.args[1]
    assert access.portfolio_id == 5
    assert access.user_id == 11
    invalidate.assert_awaited_once_with(5)
    invalidate_rentabilidade.assert_awaited_once_with(5)
    assert len(background_tasks.tasks) == 1
    assert background_tasks.tasks[0].args == (5,)
    assert result["imported_count"] == 2


@pytest.mark.asyncio
async def test_router_skips_refresh_and_rebuild_when_import_only_skips_rows():
    db = AsyncMock(spec=AsyncSession)
    current_user = SimpleNamespace(id=11)
    background_tasks = BackgroundTasks()
    service_result = {
        "success": True,
        "imported_count": 0,
        "skipped_count": 2,
        "error_count": 0,
        "rows": [
            {
                "row_num": 2,
                "errors": [],
                "warnings": ["duplicate transaction skipped"],
                "status": "skipped",
            }
        ],
        "global_errors": [],
    }

    with patch(
        "app.routers.portfolios.authorize_portfolio_access",
        new_callable=AsyncMock,
    ) as authorize_access, patch(
        "app.routers.portfolios.csv_import_service.import_transactions_csv",
        new_callable=AsyncMock,
        return_value=service_result,
    ), patch(
        "app.routers.portfolios.invalidate_portfolio_cache",
        new_callable=AsyncMock,
    ) as invalidate, patch(
        "app.routers.portfolios.invalidate_rentabilidade_cache",
        new_callable=AsyncMock,
    ) as invalidate_rentabilidade:
        result = await import_portfolio_csv(
            portfolio_id=5,
            file=FakeUpload(b"csv"),
            dry_run=False,
            background_tasks=background_tasks,
            db=db,
            current_user=current_user,
        )

    authorize_access.assert_awaited_once()
    access = authorize_access.await_args.args[1]
    assert access.portfolio_id == 5
    assert access.user_id == 11
    invalidate.assert_not_awaited()
    invalidate_rentabilidade.assert_not_awaited()
    assert background_tasks.tasks == []
    assert result["imported_count"] == 0
    assert result["skipped_count"] == 2


@pytest.mark.asyncio
async def test_router_skips_refresh_and_rebuild_when_import_failed():
    db = AsyncMock(spec=AsyncSession)
    current_user = SimpleNamespace(id=11)
    background_tasks = BackgroundTasks()
    service_result = {
        "success": False,
        "imported_count": 1,
        "skipped_count": 0,
        "error_count": 1,
        "rows": [],
        "global_errors": ["synthetic persistence failure"],
    }

    with patch(
        "app.routers.portfolios.authorize_portfolio_access",
        new_callable=AsyncMock,
    ), patch(
        "app.routers.portfolios.csv_import_service.import_transactions_csv",
        new_callable=AsyncMock,
        return_value=service_result,
    ), patch(
        "app.routers.portfolios.invalidate_portfolio_cache",
        new_callable=AsyncMock,
    ) as invalidate, patch(
        "app.routers.portfolios.invalidate_rentabilidade_cache",
        new_callable=AsyncMock,
    ) as invalidate_rentabilidade:
        result = await import_portfolio_csv(
            portfolio_id=5,
            file=FakeUpload(b"csv"),
            dry_run=False,
            background_tasks=background_tasks,
            db=db,
            current_user=current_user,
        )

    invalidate.assert_not_awaited()
    invalidate_rentabilidade.assert_not_awaited()
    assert background_tasks.tasks == []
    assert result["success"] is False
    assert result["imported_count"] == 1


@pytest.mark.asyncio
async def test_export_router_checks_portfolio_access_and_returns_download():
    db = AsyncMock(spec=AsyncSession)
    user = SimpleNamespace(id=11)
    with patch(
        "app.routers.portfolios.authorize_portfolio_access",
        new_callable=AsyncMock,
    ) as authorize_access, patch(
        "app.routers.portfolios.csv_import_service.export_transactions_csv",
        new_callable=AsyncMock,
        return_value="ticker,asset_type\nCDB A,RENDA_FIXA\n",
    ) as export_csv:
        response = await export_portfolio_csv(
            portfolio_id=5,
            db=db,
            current_user=user,
        )

    authorize_access.assert_awaited_once()
    access = authorize_access.await_args.args[1]
    assert access.portfolio_id == 5
    assert access.user_id == 11
    export_csv.assert_awaited_once_with(db, 5)
    assert response.media_type.startswith("text/csv")
    assert response.body == b"ticker,asset_type\nCDB A,RENDA_FIXA\n"
    assert response.headers["content-disposition"] == (
        'attachment; filename="portfolio_5_transactions.csv"'
    )


@pytest.mark.asyncio
async def test_export_positions_router_checks_portfolio_access_and_returns_download():
    db = AsyncMock(spec=AsyncSession)
    user = SimpleNamespace(id=11)
    mock_groups = [{"label": "Ações", "positions": []}]
    with patch(
        "app.routers.portfolios.get_authorized_canonical_positions",
        new_callable=AsyncMock,
        return_value=mock_groups,
    ) as get_positions, patch(
        "app.routers.portfolios.export_canonical_positions_csv",
        return_value="classe,ticker\n",
    ) as export_csv:
        response = await export_portfolio_positions_csv(
            portfolio_id=5,
            db=db,
            current_user=user,
        )

    access = get_positions.await_args.args[1]
    assert access.portfolio_id == 5
    assert access.user_id == 11
    export_csv.assert_called_once_with(mock_groups)
    assert response.media_type.startswith("text/csv")
    assert response.body == b"classe,ticker\n"
    assert response.headers["content-disposition"] == (
        'attachment; filename="portfolio_5_positions.csv"'
    )
