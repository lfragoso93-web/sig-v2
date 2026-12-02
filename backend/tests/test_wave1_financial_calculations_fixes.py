"""Testes de regressão da Onda 1 — Integridade financeira crítica (custo em aberto, patrimônio, TWR, RF, proventos, Tesouro e metas)."""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.database import Base
from app.models.asset import Asset
from app.models.asset_dividend import AssetDividend
from app.models.asset_price import AssetPrice
from app.models.corporate_event import CorporateEvent
from app.models.fx_rate import FxRate
from app.models.portfolio import Portfolio
from app.models.portfolio_snapshot import PortfolioSnapshot
from app.models.transaction import OperationType, Transaction
from app.models.user import User
from app.services import fixed_income_valuation_service as fi_service
from app.services.benchmark_rate_service import BenchmarkCoverageStatus
from app.services.canonical_dividend_entitlement import EntitlementReason
from app.services.canonical_dividend_entitlement_reader import (
    load_portfolio_dividend_entitlements,
)
from app.services.goals_service import _get_rentabilidade_atual
from app.services.irpf_bens_direitos_service import calc_bens_direitos
from app.services.portfolio_canonical_valuation_service import (
    calculate_canonical_portfolio_totals,
)
from app.services.realized_pnl_service import get_realized_pnl
from app.services.treasury_service import list_treasury


async def _make_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    return engine, factory


@pytest.mark.asyncio
async def test_usd_transaction_without_saved_fx_uses_historical_fx_in_snapshot_and_realized_pnl():
    engine, factory = await _make_db()
    try:
        async with factory() as db:
            user = User(email="fx@test.local", hashed_password="x", name="FX", is_active=True)
            db.add(user)
            await db.flush()
            portfolio = Portfolio(user_id=user.id, name="USD", is_active=True)
            db.add(portfolio)
            await db.flush()

            aapl = Asset(ticker="AAPL", name="Apple", asset_type="STOCK", currency="USD", last_price=Decimal("120.00"))
            db.add(aapl)
            await db.flush()

            db.add_all([
                FxRate(pair="USD-BRL", rate_date=date(2026, 1, 2), rate=Decimal("5.50")),
                FxRate(pair="USD-BRL", rate_date=date(2026, 1, 10), rate=Decimal("6.00")),
                AssetPrice(
                    asset_id=aapl.id,
                    timestamp=datetime(2026, 1, 10, 18, 0, tzinfo=timezone.utc),
                    close=Decimal("120.00"),
                    source="test",
                ),
                # fx_rate deliberately omitted (NULL) as in legacy production rows
                Transaction(
                    portfolio_id=portfolio.id,
                    ticker="AAPL",
                    asset_type="STOCK",
                    operation=OperationType.buy,
                    quantity=Decimal("10"),
                    price=Decimal("100.00"),
                    fees=Decimal("0"),
                    date=date(2026, 1, 2),
                    currency="USD",
                ),
                Transaction(
                    portfolio_id=portfolio.id,
                    ticker="AAPL",
                    asset_type="STOCK",
                    operation=OperationType.sell,
                    quantity=Decimal("5"),
                    price=Decimal("120.00"),
                    fees=Decimal("0"),
                    date=date(2026, 1, 10),
                    currency="USD",
                ),
            ])
            await db.commit()

            totals = await calculate_canonical_portfolio_totals(db, portfolio.id, date(2026, 1, 10))
            # Remaining 5 shares cost: 5 * 100 * 5.50 = 2750.00 BRL
            assert totals["cost_basis"] == Decimal("2750.00")
            # Remaining 5 shares market: 5 * 120 * 6.00 = 3600.00 BRL
            assert totals["market_value"] == Decimal("3600.00")
            # Realized PnL: 5 * 120 * 6.00 - 2750.00 = +850.00 BRL
            assert totals["realized_pnl"] == Decimal("850.00")

            realized = await get_realized_pnl(db, portfolio.id)
            assert realized == 850.00

            bens = await calc_bens_direitos(db, portfolio.id, 2026)
            assert len(bens) == 1
            assert bens[0].custo_total == 2750.00
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_pre_listing_usd_asset_does_not_double_multiply_fx():
    engine, factory = await _make_db()
    try:
        async with factory() as db:
            user = User(email="pre@test.local", hashed_password="x", name="Pre", is_active=True)
            db.add(user)
            await db.flush()
            portfolio = Portfolio(user_id=user.id, name="PreUSD", is_active=True)
            db.add(portfolio)
            await db.flush()

            nvda = Asset(ticker="NVDA", name="NVIDIA", asset_type="STOCK", currency="USD")
            db.add(nvda)
            await db.flush()

            db.add_all([
                FxRate(pair="USD-BRL", rate_date=date(2026, 1, 2), rate=Decimal("5.50")),
                # First persisted price is AFTER 2026-01-02 -> pre_listing on 2026-01-02
                AssetPrice(
                    asset_id=nvda.id,
                    timestamp=datetime(2026, 2, 1, 18, 0, tzinfo=timezone.utc),
                    close=Decimal("100.00"),
                    source="test",
                ),
                Transaction(
                    portfolio_id=portfolio.id,
                    ticker="NVDA",
                    asset_type="STOCK",
                    operation=OperationType.buy,
                    quantity=Decimal("10"),
                    price=Decimal("100.00"),
                    fx_rate=Decimal("5.50"),
                    price_brl=Decimal("550.00"),
                    fees=Decimal("0"),
                    date=date(2026, 1, 2),
                    currency="USD",
                ),
            ])
            await db.commit()

            totals = await calculate_canonical_portfolio_totals(db, portfolio.id, date(2026, 1, 2))
            assert totals["cost_basis"] == Decimal("5500.00")
            # Must stay 5500.00, NOT 5500 * 5.50 = 30250.00
            assert totals["market_value"] == Decimal("5500.00")
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_fixed_income_redemption_with_free_text_notes_and_snapshot_sign_and_irpf():
    engine, factory = await _make_db()
    try:
        async with factory() as db:
            user = User(email="rf@test.local", hashed_password="x", name="RF", is_active=True)
            db.add(user)
            await db.flush()
            portfolio = Portfolio(user_id=user.id, name="RF", is_active=True)
            db.add(portfolio)
            await db.flush()

            db.add_all([
                Transaction(
                    portfolio_id=portfolio.id,
                    ticker="CDB-BANCO-X",
                    asset_type="RENDA_FIXA",
                    operation=OperationType.buy,
                    quantity=Decimal("1"),
                    price=Decimal("10000.00"),
                    fees=Decimal("0"),
                    date=date(2026, 1, 2),
                    currency="BRL",
                    notes="Indexador: PREFIXADO | Taxa: 12% | Vencimento: 2027-01-02",
                ),
                Transaction(
                    portfolio_id=portfolio.id,
                    ticker="CDB-BANCO-X",
                    asset_type="RENDA_FIXA",
                    operation=OperationType.sell,
                    quantity=Decimal("1"),
                    price=Decimal("4000.00"),
                    fees=Decimal("0"),
                    date=date(2026, 1, 10),
                    currency="BRL",
                    notes="Resgate parcial para emergencia",
                ),
            ])
            await db.commit()

            totals = await calculate_canonical_portfolio_totals(db, portfolio.id, date(2026, 1, 10))
            assert totals["cost_basis"] == Decimal("6000.00")
            assert totals["market_value"] > Decimal("6000.00")
            # Must NOT be -12000.00!
            assert totals["realized_pnl"] == Decimal("0.00")

            bens = await calc_bens_direitos(db, portfolio.id, 2026)
            assert len(bens) == 1
            assert bens[0].custo_total == 6000.00
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_fixed_income_coverage_fallback_keeps_recent_deposit(monkeypatch):
    txs = [
        Transaction(
            id=1,
            portfolio_id=1,
            ticker="CDB-DI",
            asset_type="RENDA_FIXA",
            operation=OperationType.buy,
            quantity=Decimal("1"),
            price=Decimal("1000.00"),
            fees=Decimal("0"),
            date=date(2026, 8, 1),
            currency="BRL",
            notes="Indexador: CDI | Taxa: 100%",
        ),
        # New deposit AFTER latest covered CDI date (2026-09-10)
        Transaction(
            id=2,
            portfolio_id=1,
            ticker="CDB-DI",
            asset_type="RENDA_FIXA",
            operation=OperationType.buy,
            quantity=Decimal("1"),
            price=Decimal("500.00"),
            fees=Decimal("0"),
            date=date(2026, 9, 11),
            currency="BRL",
            notes="Indexador: CDI | Taxa: 100%",
        ),
    ]

    async def fake_coverage(_db, _ind, start, target, **_kw):
        if target > date(2026, 9, 10):
            return BenchmarkCoverageStatus.ABSENT
        return BenchmarkCoverageStatus.COMPLETE

    async def fake_latest(_db, _ind, _start, _target, **_kw):
        return date(2026, 9, 10)

    async def fake_factor(_db, _ind, start, target, **_kw):
        if start == date(2026, 8, 1) and target == date(2026, 9, 10):
            return Decimal("1.0100")
        return Decimal("1")

    monkeypatch.setattr(fi_service, "benchmark_coverage_status", fake_coverage)
    monkeypatch.setattr(fi_service, "latest_covered_rate_date", fake_latest)
    monkeypatch.setattr(fi_service, "benchmark_factor", fake_factor)

    totals, effective_date = await fi_service.get_fixed_income_totals_with_coverage_fallback(
        object(),
        1,
        date(2026, 9, 11),
        transactions=txs,
    )
    assert effective_date == date(2026, 9, 10)
    # Must include BOTH 1000 + 500 = 1500 invested, and 1010 + 500 = 1510 current!
    assert totals["invested_amount"] == Decimal("1500.00")
    assert totals["current_value"] == Decimal("1510.00")


@pytest.mark.asyncio
async def test_dividends_apply_corporate_split_and_post_split_sell():
    engine, factory = await _make_db()
    try:
        async with factory() as db:
            user = User(email="div@test.local", hashed_password="x", name="Div", is_active=True)
            db.add(user)
            await db.flush()
            portfolio = Portfolio(user_id=user.id, name="Divs", is_active=True)
            db.add(portfolio)
            await db.flush()

            petr = Asset(ticker="PETR4", name="Petrobras", asset_type="ACAO", currency="BRL")
            db.add(petr)
            await db.flush()

            db.add_all([
                # Buy 100 -> 2:1 split (=200) -> sell 150 (=50 remaining)
                Transaction(
                    portfolio_id=portfolio.id,
                    ticker="PETR4",
                    asset_type="ACAO",
                    operation=OperationType.buy,
                    quantity=Decimal("100"),
                    price=Decimal("20.00"),
                    fees=Decimal("0"),
                    date=date(2026, 1, 2),
                    currency="BRL",
                ),
                CorporateEvent(
                    asset_id=petr.id,
                    ticker="PETR4",
                    event_type="DESDOBRAMENTO",
                    status="APPLIED",
                    reconciliation_status="MATCHED",
                    effective_date=date(2026, 2, 1),
                    quantity_factor=Decimal("2"),
                ),
                Transaction(
                    portfolio_id=portfolio.id,
                    ticker="PETR4",
                    asset_type="ACAO",
                    operation=OperationType.sell,
                    quantity=Decimal("150"),
                    price=Decimal("12.00"),
                    fees=Decimal("0"),
                    date=date(2026, 3, 1),
                    currency="BRL",
                ),
                AssetDividend(
                    asset_id=petr.id,
                    record_date=date(2026, 2, 15),
                    ex_date=date(2026, 2, 16),
                    payment_date=date(2026, 2, 25),
                    dividend_type="DIVIDENDO",
                    value_per_unit=Decimal("1.00"),
                    source="b3",
                ),
                AssetDividend(
                    asset_id=petr.id,
                    record_date=date(2026, 3, 15),
                    ex_date=date(2026, 3, 16),
                    payment_date=date(2026, 3, 25),
                    dividend_type="DIVIDENDO",
                    value_per_unit=Decimal("1.00"),
                    source="b3",
                ),
            ])
            await db.commit()

            entitlements = await load_portfolio_dividend_entitlements(db, portfolio.id)
            by_pay = {item.event.payment_date: item.entitlement for item in entitlements}
            assert by_pay[date(2026, 2, 25)].reason is EntitlementReason.ELIGIBLE
            assert by_pay[date(2026, 2, 25)].eligible_quantity == Decimal("200")
            assert by_pay[date(2026, 2, 25)].net_amount == Decimal("200.00")

            assert by_pay[date(2026, 3, 25)].reason is EntitlementReason.ELIGIBLE
            assert by_pay[date(2026, 3, 25)].eligible_quantity == Decimal("50")
            assert by_pay[date(2026, 3, 25)].net_amount == Decimal("50.00")
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_treasury_service_subtracts_sells_fifo_and_includes_fees():
    engine, factory = await _make_db()
    try:
        async with factory() as db:
            user = User(email="td@test.local", hashed_password="x", name="TD", is_active=True)
            db.add(user)
            await db.flush()
            portfolio = Portfolio(user_id=user.id, name="TD", is_active=True)
            db.add(portfolio)
            await db.flush()

            td = Asset(
                ticker="TESOURO-SELIC-2029",
                name="Tesouro Selic 2029",
                asset_type="TESOURO_DIRETO",
                currency="BRL",
                last_price=Decimal("16000.00"),
            )
            db.add(td)
            await db.flush()

            db.add_all([
                Transaction(
                    portfolio_id=portfolio.id,
                    ticker="TESOURO-SELIC-2029",
                    asset_type="TESOURO_DIRETO",
                    operation=OperationType.buy,
                    quantity=Decimal("1.0"),
                    price=Decimal("15000.00"),
                    fees=Decimal("10.00"),
                    date=date(2026, 1, 5),
                    currency="BRL",
                ),
                Transaction(
                    portfolio_id=portfolio.id,
                    ticker="TESOURO-SELIC-2029",
                    asset_type="TESOURO_DIRETO",
                    operation=OperationType.sell,
                    quantity=Decimal("0.4"),
                    price=Decimal("15500.00"),
                    fees=Decimal("0"),
                    date=date(2026, 2, 5),
                    currency="BRL",
                ),
            ])
            await db.commit()

            items = await list_treasury(db, portfolio.id, user.id, only_active=True)
            assert len(items) == 1
            assert items[0]["is_active"] is True
            assert items[0]["quantity"] == pytest.approx(0.6)
            # 0.6 * 15000 + 0.6 * 10 = 9006.00
            assert items[0]["invested_value"] == 9006.00
            # 0.6 * 16000 = 9600.00
            assert items[0]["valor_atual"] == 9600.00
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_goals_get_rentabilidade_atual_reads_snapshot_date_and_accumulated_return():
    engine, factory = await _make_db()
    try:
        async with factory() as db:
            user = User(email="goal@test.local", hashed_password="x", name="Goal", is_active=True)
            db.add(user)
            await db.flush()
            portfolio = Portfolio(user_id=user.id, name="Goals", is_active=True)
            db.add(portfolio)
            await db.flush()

            db.add_all([
                PortfolioSnapshot(
                    portfolio_id=portfolio.id,
                    snapshot_date=date(2026, 3, 1),
                    market_value=Decimal("10500.00"),
                    cost_basis=Decimal("10000.00"),
                    invested_total=Decimal("10000.00"),
                    realized_pnl=Decimal("0"),
                    unrealized_pnl=Decimal("500.00"),
                    total_pnl=Decimal("500.00"),
                    return_pct=Decimal("5.0"),
                    daily_return_pct=Decimal("0.5"),
                    accumulated_return_pct=Decimal("5.0"),
                ),
                PortfolioSnapshot(
                    portfolio_id=portfolio.id,
                    snapshot_date=date(2026, 3, 2),
                    market_value=Decimal("11250.00"),
                    cost_basis=Decimal("10000.00"),
                    invested_total=Decimal("10000.00"),
                    realized_pnl=Decimal("0"),
                    unrealized_pnl=Decimal("1250.00"),
                    total_pnl=Decimal("1250.00"),
                    return_pct=Decimal("12.5"),
                    daily_return_pct=Decimal("7.1429"),
                    accumulated_return_pct=Decimal("12.5"),
                ),
            ])
            await db.commit()

            ret = await _get_rentabilidade_atual(db, portfolio.id)
            assert ret == pytest.approx(12.5)
    finally:
        await engine.dispose()
