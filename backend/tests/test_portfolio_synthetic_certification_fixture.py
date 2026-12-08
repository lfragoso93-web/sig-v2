import csv
import json
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession

from app.routers.portfolios import import_portfolio_csv
from app.services.rentabilidade_reconciliation_service import (
    reconcile_rentabilidade_page,
)
from app.services.csv_import_service import (
    CSV_TEMPLATE_HEADERS,
    PRICE_HISTORY_REQUIRED_TYPES,
    import_csv_transactions,
    import_transactions_csv,
    parse_csv_content,
)


FIXTURE_PATH = (
    Path(__file__).resolve().parents[1]
    / "app"
    / "certification"
    / "fixtures"
    / "portfolio_synthetic_certification_v1.json"
)
CENT = Decimal("0.01")
QTY = Decimal("0.00000001")
_TREASURY_SYMBOL = "tesouro-selic-2029"


class FakeUpload:
    def __init__(self, content: bytes):
        self._content = content

    async def read(self) -> bytes:
        return self._content


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _quantity(value: Decimal) -> Decimal:
    return value.quantize(QTY)


def _load_fixture() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def _to_csv(transactions: list[dict[str, str]]) -> str:
    output = StringIO()
    writer = csv.DictWriter(output, fieldnames=CSV_TEMPLATE_HEADERS)
    writer.writeheader()
    writer.writerows(transactions)
    return output.getvalue()


def _price_coverage_result(fixture: dict) -> MagicMock:
    seen: set[tuple[str, str]] = set()
    rows = []
    for transaction in fixture["transactions"]:
        ticker = transaction["ticker"].strip().upper()
        asset_type = transaction["asset_type"].strip().upper()
        key = (ticker, asset_type)
        if asset_type not in PRICE_HISTORY_REQUIRED_TYPES or key in seen:
            continue
        seen.add(key)
        rows.append(
            SimpleNamespace(
                ticker=ticker,
                asset_type=asset_type,
                last_price=Decimal(fixture["market_prices"]["prices"][ticker]),
                price_rows=1,
            )
        )
    result = MagicMock()
    result.all.return_value = rows
    return result


def _expected_classes(fixture: dict) -> dict[str, dict[str, str]]:
    ticker_classes = {
        row["ticker"]: row["asset_type"]
        for row in fixture["transactions"]
    }
    return {
        ticker_classes[ticker]: values
        for ticker, values in fixture["expected"]["holdings"].items()
    }


def _reconcile(
    transactions: list[dict[str, str]],
    prices: dict[str, str],
) -> dict:
    positions: dict[str, tuple[Decimal, Decimal]] = defaultdict(
        lambda: (Decimal("0"), Decimal("0"))
    )
    realized: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))

    for tx in sorted(transactions, key=lambda row: row["date"]):
        ticker = tx["ticker"]
        quantity = Decimal(tx["quantity"])
        price = Decimal(tx["price"])
        fees = Decimal(tx["fees"])

        if tx["operation"] == "buy":
            held_quantity, held_cost = positions[ticker]
            positions[ticker] = (
                held_quantity + quantity,
                held_cost + quantity * price + fees,
            )
            continue

        held_quantity, held_cost = positions[ticker]
        average_cost = held_cost / held_quantity if held_quantity > 0 else Decimal("0")
        proceeds = quantity * price - fees
        cost_released = quantity * average_cost
        realized[ticker] += proceeds - cost_released
        remaining_quantity = held_quantity - quantity
        positions[ticker] = (
            max(remaining_quantity, Decimal("0")),
            max(held_cost - cost_released, Decimal("0")),
        )

    holdings = {}
    for ticker, (quantity, remaining_cost) in positions.items():
        if quantity <= 0:
            continue
        market_value = quantity * Decimal(prices[ticker])
        holdings[ticker] = {
            "quantity": f"{_quantity(quantity):.8f}",
            "remaining_cost": f"{_money(remaining_cost):.2f}",
            "realized_pnl": f"{_money(realized[ticker]):.2f}",
            "market_value": f"{_money(market_value):.2f}",
        }

    totals = {
        "remaining_cost": sum(
            Decimal(item["remaining_cost"]) for item in holdings.values()
        ),
        "market_value": sum(
            Decimal(item["market_value"]) for item in holdings.values()
        ),
        "realized_pnl": sum(
            Decimal(item["realized_pnl"]) for item in holdings.values()
        ),
    }
    totals["income"] = Decimal("20.00")
    totals["open_pnl"] = totals["market_value"] - totals["remaining_cost"]
    totals["total_pnl"] = (
        totals["open_pnl"] + totals["realized_pnl"] + totals["income"]
    )

    return {
        "holdings": holdings,
        "totals": {
            key: f"{_money(value):.2f}" for key, value in totals.items()
        },
    }


def test_portfolio_synthetic_fixture_contract_is_explicit() -> None:
    fixture = _load_fixture()
    transactions = fixture["transactions"]

    assert fixture["schema_version"] == "portfolio-synthetic-certification.v1"
    assert fixture["issue"] == 303
    assert fixture["environment"] == {
        "test_ready": True,
        "ready_for_real_data": False,
        "real_data_allowed": False,
    }
    assert {row["asset_type"] for row in transactions} == {
        "ACAO",
        "FII",
        "ETF_NACIONAL",
        "BDR",
        "CRIPTO",
        "TESOURO_DIRETO",
        "RENDA_FIXA",
    }
    assert any(row["operation"] == "sell" for row in transactions)
    assert any(Decimal(row["fees"]) > 0 for row in transactions)
    assert fixture["market_prices"]["missing_coverage"] == ["BDR-COVERAGE-GAP"]


def test_portfolio_synthetic_fixture_covers_required_cases() -> None:
    fixture = _load_fixture()
    transactions = fixture["transactions"]

    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for transaction in transactions:
        grouped[transaction["ticker"]].append(transaction)

    assert sum(1 for row in grouped["PETR4"] if row["operation"] == "buy") >= 2
    assert any(row["operation"] == "sell" for row in grouped["PETR4"])
    assert grouped["BOVA11"][0]["operation"] == "buy"
    assert grouped["BOVA11"][1]["operation"] == "sell"
    assert grouped["BOVA11"][2]["operation"] == "buy"
    assert Decimal(grouped["BOVA11"][1]["quantity"]) == Decimal("20")
    assert Decimal(grouped["BOVA11"][2]["quantity"]) > 0
    income_tickers = {event["ticker"] for event in fixture["income_events"]}

    assert income_tickers == {"MXRF11"}
    assert "AAPL34" not in income_tickers


@pytest.mark.asyncio
async def test_portfolio_synthetic_fixture_is_valid_csv_contract() -> None:
    fixture = _load_fixture()

    with patch(
        "app.services.csv_import_service.resolve_treasury_symbol",
        new=AsyncMock(return_value=_TREASURY_SYMBOL),
    ):
        rows, global_errors = await parse_csv_content(
            _to_csv(fixture["transactions"]),
            portfolio_id=303,
            db=AsyncMock(spec=AsyncSession),
        )

    assert global_errors == []
    assert len(rows) == len(fixture["transactions"])
    assert all(row.is_valid() for row in rows)
    assert all(row.warnings == [] for row in rows)


@pytest.mark.asyncio
async def test_synthetic_fixture_upload_dry_run_is_read_only() -> None:
    fixture = _load_fixture()
    db = AsyncMock(spec=AsyncSession)
    portfolio_result = MagicMock()
    portfolio_result.scalar_one_or_none.return_value = SimpleNamespace(
        id=303,
        user_id=303,
    )
    execute_results = [portfolio_result]
    for _transaction in fixture["transactions"]:
        duplicate_result = MagicMock()
        duplicate_result.scalar_one_or_none.return_value = None
        execute_results.append(duplicate_result)
    execute_results.append(_price_coverage_result(fixture))
    db.execute = AsyncMock(side_effect=execute_results)

    with (
        patch(
            "app.services.csv_import_service.resolve_treasury_symbol",
            new=AsyncMock(return_value=_TREASURY_SYMBOL),
        ),
        patch(
            "app.services.csv_import_service.require_catalog_crypto_asset",
            new=AsyncMock(),
        ),
    ):
        result = await import_transactions_csv(
            db=db,
            portfolio_id=303,
            user_id=303,
            file=FakeUpload(_to_csv(fixture["transactions"]).encode("utf-8")),
            dry_run=True,
        )

    assert result["success"] is True
    assert result["imported_count"] == 0
    assert result["skipped_count"] == 0
    assert result["error_count"] == 0
    assert len(result["rows"]) == len(fixture["transactions"])
    assert all(row["status"] == "valid" for row in result["rows"])
    db.add.assert_not_called()
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_synthetic_fixture_effective_import_commits_once() -> None:
    fixture = _load_fixture()
    db = AsyncMock(spec=AsyncSession)
    portfolio_result = MagicMock()
    portfolio_result.scalar_one_or_none.return_value = SimpleNamespace(
        id=303,
        user_id=303,
    )
    assets_seen: set[tuple[str, str]] = set()
    transactions = fixture["transactions"]
    execute_results = [portfolio_result]
    prior_transactions: list[dict[str, str]] = []

    for _transaction in transactions:
        duplicate_result = MagicMock()
        duplicate_result.scalar_one_or_none.return_value = None
        execute_results.append(duplicate_result)

    execute_results.append(_price_coverage_result(fixture))

    for transaction in transactions:
        # The canonical transaction writer validates ownership for each row.
        execute_results.append(portfolio_result)

        if transaction["asset_type"] != "TESOURO_DIRETO":
            alias_result = MagicMock()
            alias_result.scalar_one_or_none.return_value = None
            execute_results.append(alias_result)

        if transaction["operation"] == "sell":
            quantity_result = MagicMock()
            quantity_result.all.return_value = [
                (row["operation"], float(row["quantity"]))
                for row in prior_transactions
                if row["ticker"] == transaction["ticker"]
                and row["asset_type"] == transaction["asset_type"]
            ]
            execute_results.append(quantity_result)

        asset_key = (transaction["ticker"], transaction["asset_type"])
        if transaction["asset_type"] != "CRIPTO":
            asset_result = MagicMock()
            asset_result.scalar_one_or_none.return_value = (
                SimpleNamespace(ticker=transaction["ticker"])
                if asset_key in assets_seen
                else None
            )
            execute_results.append(asset_result)
            assets_seen.add(asset_key)

        prior_transactions.append(transaction)

    db.execute = AsyncMock(side_effect=execute_results)
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.commit = AsyncMock()

    with (
        patch(
            "app.services.csv_import_service.resolve_treasury_symbol",
            new=AsyncMock(return_value=_TREASURY_SYMBOL),
        ),
        patch(
            "app.services.csv_import_service.require_catalog_crypto_asset",
            new=AsyncMock(),
        ),
        patch(
            "app.services.transaction_write_service.resolve_treasury_symbol",
            new=AsyncMock(return_value=_TREASURY_SYMBOL),
        ),
        patch(
            "app.services.transaction_write_service."
            "require_catalog_crypto_asset",
            new=AsyncMock(),
        ),
        patch(
            "app.services.asset_provider_verification_service."
            "verify_market_asset_exists",
            new=AsyncMock(side_effect=lambda ticker, _asset_type: (True, ticker)),
        ),
        patch(
            "app.services.transaction_write_service."
            "load_global_corporate_actions_by_ticker",
            new=AsyncMock(return_value={}),
        ),
        patch(
            "app.services.csv_import_service.invalidate_portfolio_cache",
            new=AsyncMock(),
        ) as invalidate_cache,
    ):
        result = await import_csv_transactions(
            content=_to_csv(transactions),
            portfolio_id=303,
            user_id=303,
            db=db,
        )

    assert result["success"] is True
    assert result["imported_count"] == len(transactions)
    assert result["skipped_count"] == 0
    assert result["error_count"] == 0
    assert all(row["status"] == "imported" for row in result["rows"])
    assert db.add.call_count == len(transactions) + len(assets_seen)
    assert db.flush.await_count == len(transactions) + len(assets_seen)
    db.commit.assert_awaited_once()
    db.rollback.assert_not_awaited()
    invalidate_cache.assert_awaited_once_with(303)


@pytest.mark.asyncio
async def test_synthetic_fixture_repeat_import_skips_duplicates() -> None:
    fixture = _load_fixture()
    db = AsyncMock(spec=AsyncSession)
    portfolio_result = MagicMock()
    portfolio_result.scalar_one_or_none.return_value = SimpleNamespace(
        id=303,
        user_id=303,
    )
    execute_results = [portfolio_result]

    for _transaction in fixture["transactions"]:
        duplicate_result = MagicMock()
        duplicate_result.scalar_one_or_none.return_value = object()
        execute_results.append(duplicate_result)

    db.execute = AsyncMock(side_effect=execute_results)
    db.add = MagicMock()
    db.commit = AsyncMock()

    with patch(
        "app.services.csv_import_service.resolve_treasury_symbol",
        new=AsyncMock(return_value=_TREASURY_SYMBOL),
    ):
        result = await import_csv_transactions(
            content=_to_csv(fixture["transactions"]),
            portfolio_id=303,
            user_id=303,
            db=db,
        )

    assert result["success"] is True
    assert result["imported_count"] == 0
    assert result["skipped_count"] == len(fixture["transactions"])
    assert result["error_count"] == 0
    assert all(row["status"] == "skipped" for row in result["rows"])
    assert all(
        row["warnings"] == ["duplicate transaction skipped"]
        for row in result["rows"]
    )
    db.add.assert_not_called()
    db.commit.assert_not_awaited()
    db.rollback.assert_not_awaited()


@pytest.mark.asyncio
async def test_synthetic_fixture_invalid_row_blocks_persistence() -> None:
    fixture = _load_fixture()
    transactions = [dict(row) for row in fixture["transactions"]]
    transactions[1]["quantity"] = "invalid"
    db = AsyncMock(spec=AsyncSession)
    portfolio_result = MagicMock()
    portfolio_result.scalar_one_or_none.return_value = SimpleNamespace(
        id=303,
        user_id=303,
    )
    db.execute.return_value = portfolio_result
    db.add = MagicMock()
    db.commit = AsyncMock()

    with patch(
        "app.services.csv_import_service.resolve_treasury_symbol",
        new=AsyncMock(return_value=_TREASURY_SYMBOL),
    ):
        result = await import_csv_transactions(
            content=_to_csv(transactions),
            portfolio_id=303,
            user_id=303,
            db=db,
        )

    assert result["success"] is False
    assert result["imported_count"] == 0
    assert result["skipped_count"] == 0
    assert result["error_count"] == 1
    assert result["rows"][1]["status"] == "error"
    assert "quantity" in result["rows"][1]["errors"][0]
    db.add.assert_not_called()
    db.commit.assert_not_awaited()
    db.rollback.assert_not_awaited()


@pytest.mark.asyncio
async def test_synthetic_upload_schedules_snapshot_rebuild() -> None:
    fixture = _load_fixture()
    transactions = fixture["transactions"]
    db = AsyncMock(spec=AsyncSession)
    current_user = SimpleNamespace(id=303)
    background_tasks = BackgroundTasks()
    service_result = {
        "success": True,
        "imported_count": len(transactions),
        "skipped_count": 0,
        "error_count": 0,
        "rows": [
            {
                "row_num": index,
                "errors": [],
                "warnings": [],
                "status": "imported",
            }
            for index, _transaction in enumerate(transactions, start=2)
        ],
        "global_errors": [],
    }

    with (
        patch(
            "app.routers.portfolios.authorize_portfolio_access",
            new_callable=AsyncMock,
        ) as authorize_access,
        patch(
            "app.routers.portfolios."
            "csv_import_service.import_transactions_csv",
            new_callable=AsyncMock,
            return_value=service_result,
        ) as import_csv,
        patch(
            "app.routers.portfolios.invalidate_portfolio_cache",
            new_callable=AsyncMock,
        ) as invalidate_cache,
        patch(
            "app.routers.portfolios.invalidate_rentabilidade_cache",
            new_callable=AsyncMock,
        ) as invalidate_rentabilidade,
    ):
        result = await import_portfolio_csv(
            portfolio_id=303,
            file=FakeUpload(_to_csv(transactions).encode("utf-8")),
            dry_run=False,
            background_tasks=background_tasks,
            db=db,
            current_user=current_user,
        )

    authorize_access.assert_awaited_once()
    access = authorize_access.await_args.args[1]
    assert access.portfolio_id == 303
    assert access.user_id == 303
    import_csv.assert_awaited_once()
    assert import_csv.await_args.kwargs["dry_run"] is False
    invalidate_cache.assert_awaited_once_with(303)
    invalidate_rentabilidade.assert_awaited_once_with(303)
    assert len(background_tasks.tasks) == 1
    assert background_tasks.tasks[0].args == (303,)
    assert result["imported_count"] == len(transactions)


def test_portfolio_synthetic_fixture_reconciles_independently() -> None:
    fixture = _load_fixture()

    actual = _reconcile(
        fixture["transactions"],
        fixture["market_prices"]["prices"],
    )

    assert actual == fixture["expected"]


@pytest.mark.asyncio
async def test_synthetic_fixture_surfaces_partial_twr_by_design() -> None:
    fixture = _load_fixture()
    expected = fixture["expected"]["totals"]
    classes = [
        {
            "asset_type": asset_type,
            "current_value": float(row["market_value"]),
            "cost_basis": float(row["remaining_cost"]),
            "dedicated_history_required": asset_type
            in {"TESOURO_DIRETO", "RENDA_FIXA"},
            "twr_available": asset_type != "TESOURO_DIRETO",
        }
        for asset_type, row in _expected_classes(fixture).items()
    ]
    summary = {
        "total_patrimonio": float(expected["market_value"]),
        "total_investido": float(expected["remaining_cost"]),
        "ganho_nao_realizado": float(expected["open_pnl"]),
        "ganho_realizado": float(expected["realized_pnl"]),
        "lucro_total": float(expected["total_pnl"]),
        "total_proventos": float(expected["income"]),
    }
    kpis = {
        "patrimonio_atual": float(expected["market_value"]),
        "custo_posicoes_abertas": float(expected["remaining_cost"]),
        "resultado_nao_realizado": float(expected["open_pnl"]),
        "resultado_realizado": float(expected["realized_pnl"]),
        "resultado_total": float(expected["total_pnl"]),
        "proventos_total": float(expected["income"]),
        "performance_as_of": fixture["market_prices"]["as_of"],
    }

    with (
        patch(
            "app.services.rentabilidade_reconciliation_service."
            "get_canonical_portfolio_summary",
            new=AsyncMock(return_value=summary),
        ),
        patch(
            "app.services.rentabilidade_reconciliation_service."
            "get_rentabilidade_kpis",
            new=AsyncMock(return_value=kpis),
        ),
        patch(
            "app.services.rentabilidade_reconciliation_service."
            "get_canonical_class_performance",
            new=AsyncMock(return_value=classes),
        ),
    ):
        result = await reconcile_rentabilidade_page(AsyncMock(), 303, 303)

    assert result["is_reconciled"] is True
    assert result["unsupported_class_twr"] == [
        "TESOURO_DIRETO",
    ]
    assert result["twr_comparability_status"] == "partial_by_design"
