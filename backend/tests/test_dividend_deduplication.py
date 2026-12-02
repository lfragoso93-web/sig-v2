"""Testes da normalização, ingestão idempotente e deduplicação canônica de proventos."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.b3_listed_companies import B3ListedCompaniesClient
from app.models.asset import Asset
from app.models.asset_dividend import AssetDividend
from app.models.dividend_enums import DividendType
from app.models.portfolio import Portfolio
from app.models.transaction import OperationType, Transaction
from app.models.user import User
from app.services.canonical_dividend_aggregation_service import (
    aggregate_received_entitlements,
    group_received_entitlements_by_day,
)
from app.services.canonical_dividend_entitlement_reader import (
    load_portfolio_dividend_entitlements,
)
from app.services.dividend_deduplication_service import (
    audit_duplicate_dividends,
    cleanup_duplicate_dividends,
)
from app.services.dividend_type_service import normalize_dividend_type
from app.services.pre_prod_dividends_seed_providers import (
    StrictB3DividendProvider,
    expected_b3_share_classes,
)
from app.services.system_bootstrap_dividends_stage import _upsert_parsed_events


def test_normalize_dividend_type_handles_b3_jcp_variants() -> None:
    assert normalize_dividend_type("JRS CAP PROPRIO") is DividendType.JCP
    assert normalize_dividend_type("JSCP") is DividendType.JCP
    assert normalize_dividend_type("JUROS S CAP PROPRIO") is DividendType.JCP
    assert normalize_dividend_type("DIVIDENDO") is DividendType.DIVIDENDO


def test_expected_b3_share_classes_handles_units_and_standard_shares() -> None:
    assert expected_b3_share_classes("WEGE3", "ACAO") == frozenset({"ON"})
    assert expected_b3_share_classes("PETR4", "ACAO") == frozenset({"PN"})
    assert expected_b3_share_classes("TAEE11", "ACAO") == frozenset({"UNT", "UNIT"})
    assert expected_b3_share_classes("KLBN11", "ACAO") == frozenset({"UNT", "UNIT"})
    assert expected_b3_share_classes("MXRF11", "FII") is None


@pytest.mark.asyncio
async def test_b3_provider_filters_units_only_and_joins_jcp_payment_date() -> None:
    supplement_payload = [
        {
            "code": "TAEE",
            "tradingName": "TAESA",
            "cashDividends": [
                {
                    "label": "JCP",
                    "rate": "0.75000000",
                    "lastDatePrior": "05/12/2026",
                    "paymentDate": "05/28/2026",
                    "isinCode": "BRTAEECDAM10",
                }
            ],
            "stockDividends": [],
            "subscriptions": [],
        }
    ]
    dividends_payload = {
        "page": {"pageNumber": 1, "pageSize": 120, "totalPages": 1},
        "results": [
            {
                "typeStock": "ON",
                "corporateAction": "JRS CAP PROPRIO",
                "valueCash": "0.25000000",
                "lastDatePriorEx": "05/12/2026",
                "dateApproval": "05/08/2026",
            },
            {
                "typeStock": "PN",
                "corporateAction": "JRS CAP PROPRIO",
                "valueCash": "0.25000000",
                "lastDatePriorEx": "05/12/2026",
                "dateApproval": "05/08/2026",
            },
            {
                "typeStock": "UNT",
                "corporateAction": "JRS CAP PROPRIO",
                "valueCash": "0.75000000",
                "lastDatePriorEx": "05/12/2026",
                "dateApproval": "05/08/2026",
            },
        ],
    }

    async def handler(request: httpx.Request) -> httpx.Response:
        if "GetListedSupplementCompany" in request.url.path:
            return httpx.Response(200, json=supplement_payload)
        return httpx.Response(200, json=dividends_payload)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        provider = StrictB3DividendProvider(client=B3ListedCompaniesClient(client=http))
        result = await provider("TAEE11", "ACAO")

    assert len(result.rows) == 1
    assert result.rows[0]["typeStock"] == "UNT"
    assert result.rows[0]["paymentDate"] == "2026-05-28"
    assert normalize_dividend_type(result.rows[0]["label"]) is DividendType.JCP


@pytest.mark.asyncio
async def test_deduplication_cleans_real_patterns_and_preserves_legitimate_events(
    db: AsyncSession,
) -> None:
    user = User(
        name="Investidor Teste",
        email="dedup-test@example.com",
        hashed_password="hash",
        is_active=True,
    )
    db.add(user)
    await db.flush()

    portfolio = Portfolio(user_id=user.id, name="Carteira Principal")
    db.add(portfolio)
    await db.flush()

    wege = Asset(ticker="WEGE3", name="WEG", asset_type="ACAO", currency="BRL")
    mtre = Asset(ticker="MTRE3", name="Mitre", asset_type="ACAO", currency="BRL")
    taee = Asset(ticker="TAEE11", name="Taesa", asset_type="ACAO", currency="BRL")
    petr = Asset(ticker="PETR4", name="Petrobras", asset_type="ACAO", currency="BRL")
    db.add_all([wege, mtre, taee, petr])
    await db.flush()

    for tk in ("WEGE3", "MTRE3", "TAEE11", "PETR4"):
        db.add(
            Transaction(
                portfolio_id=portfolio.id,
                ticker=tk,
                asset_type="ACAO",
                operation=OperationType.buy,
                quantity=Decimal("100"),
                price=Decimal("20"),
                date=date(2025, 1, 10),
            )
        )

    # 1. WEGE3:
    #    - Duplicata B3 (8 casas, payment_date=None) vs BRAPI (6 casas, payment_date real)
    #    - Duplicata B3 JRS CAP PROPRIO salvo como OUTROS vs BRAPI JCP
    #    - Linha Yahoo Finance sobreposta ao dividendo oficial
    db.add_all(
        [
            AssetDividend(
                asset_id=wege.id,
                record_date=date(2025, 3, 14),
                ex_date=date(2025, 3, 17),
                payment_date=date(2025, 3, 28),
                dividend_type=DividendType.DIVIDENDO,
                value_per_unit=Decimal("0.30363000"),
                source="brapi",
            ),
            AssetDividend(
                asset_id=wege.id,
                record_date=date(2025, 3, 14),
                ex_date=date(2025, 3, 17),
                payment_date=None,
                dividend_type=DividendType.DIVIDENDO,
                value_per_unit=Decimal("0.30363042"),
                source="b3",
            ),
            AssetDividend(
                asset_id=wege.id,
                record_date=None,
                ex_date=date(2025, 3, 17),
                payment_date=date(2025, 3, 17),
                dividend_type=DividendType.DIVIDENDO,
                value_per_unit=Decimal("0.30363000"),
                source="yfinance_history",
            ),
            AssetDividend(
                asset_id=wege.id,
                record_date=date(2025, 6, 20),
                ex_date=date(2025, 6, 23),
                payment_date=date(2025, 8, 13),
                dividend_type=DividendType.JCP,
                value_per_unit=Decimal("0.08235294"),
                source="brapi",
            ),
            AssetDividend(
                asset_id=wege.id,
                record_date=date(2025, 6, 20),
                ex_date=date(2025, 6, 23),
                payment_date=date(2025, 8, 13),
                dividend_type=DividendType.OUTROS,
                value_per_unit=Decimal("0.08235300"),
                source="b3",
                raw_payload={"corporateAction": "JRS CAP PROPRIO"},
            ),
        ]
    )

    # 2. MTRE3:
    #    - Atualização Selic na mesma fonte (mesma payment_date, +1.1% no valor)
    db.add_all(
        [
            AssetDividend(
                asset_id=mtre.id,
                record_date=date(2025, 4, 22),
                ex_date=date(2025, 4, 23),
                payment_date=date(2025, 5, 5),
                approved_on=date(2025, 4, 15),
                dividend_type=DividendType.DIVIDENDO,
                value_per_unit=Decimal("0.04000000"),
                source="brapi",
            ),
            AssetDividend(
                asset_id=mtre.id,
                record_date=date(2025, 4, 22),
                ex_date=date(2025, 4, 23),
                payment_date=date(2025, 5, 5),
                approved_on=date(2025, 4, 15),
                dividend_type=DividendType.DIVIDENDO,
                value_per_unit=Decimal("0.04045000"),
                source="brapi",
            ),
        ]
    )

    # 3. TAEE11 (Unit):
    #    - B3 gravou ON + PN + UNT incorretamente -> deve manter SOMENTE UNT
    db.add_all(
        [
            AssetDividend(
                asset_id=taee.id,
                record_date=date(2025, 5, 12),
                ex_date=date(2025, 5, 13),
                payment_date=date(2025, 5, 28),
                dividend_type=DividendType.DIVIDENDO,
                value_per_unit=Decimal("0.25000000"),
                source="b3",
                raw_payload={"typeStock": "ON"},
            ),
            AssetDividend(
                asset_id=taee.id,
                record_date=date(2025, 5, 12),
                ex_date=date(2025, 5, 13),
                payment_date=date(2025, 5, 28),
                dividend_type=DividendType.DIVIDENDO,
                value_per_unit=Decimal("0.25000001"),
                source="b3",
                raw_payload={"typeStock": "PN"},
            ),
            AssetDividend(
                asset_id=taee.id,
                record_date=date(2025, 5, 12),
                ex_date=date(2025, 5, 13),
                payment_date=date(2025, 5, 28),
                dividend_type=DividendType.DIVIDENDO,
                value_per_unit=Decimal("0.75000000"),
                source="b3",
                raw_payload={"typeStock": "UNT"},
            ),
        ]
    )

    # 4. PETR4 (CONTROLE NEGATIVO — TODOS LEGÍTIMOS, ZERO REMOÇÕES!):
    #    - Parcela 1 (maio) + Parcela 2 (junho) na mesma data-ex
    #    - JCP na mesma data-ex do Dividendo
    #    - Ordinário R$ 0.02 + Extraordinário R$ 0.50 no mesmo dia
    db.add_all(
        [
            AssetDividend(
                asset_id=petr.id,
                record_date=date(2025, 4, 16),
                ex_date=date(2025, 4, 17),
                payment_date=date(2025, 5, 20),
                dividend_type=DividendType.DIVIDENDO,
                value_per_unit=Decimal("0.55000000"),
                source="b3",
            ),
            AssetDividend(
                asset_id=petr.id,
                record_date=date(2025, 4, 16),
                ex_date=date(2025, 4, 17),
                payment_date=date(2025, 6, 20),
                dividend_type=DividendType.DIVIDENDO,
                value_per_unit=Decimal("0.55000000"),
                source="b3",
            ),
            AssetDividend(
                asset_id=petr.id,
                record_date=date(2025, 4, 16),
                ex_date=date(2025, 4, 17),
                payment_date=date(2025, 5, 20),
                dividend_type=DividendType.JCP,
                value_per_unit=Decimal("0.32000000"),
                source="b3",
            ),
            AssetDividend(
                asset_id=petr.id,
                record_date=date(2025, 8, 10),
                ex_date=date(2025, 8, 11),
                payment_date=date(2025, 8, 25),
                dividend_type=DividendType.DIVIDENDO,
                value_per_unit=Decimal("0.02000000"),
                source="b3",
            ),
            AssetDividend(
                asset_id=petr.id,
                record_date=date(2025, 8, 10),
                ex_date=date(2025, 8, 11),
                payment_date=date(2025, 8, 25),
                dividend_type=DividendType.DIVIDENDO,
                value_per_unit=Decimal("0.50000000"),
                source="b3",
            ),
        ]
    )
    await db.commit()

    # 1) Dry-run não modifica o banco
    dry_report = await audit_duplicate_dividends(db)
    assert dry_report["dry_run"] is True
    assert dry_report["rows_to_delete"] == 6
    assert dry_report["affected_portfolio_ids"] == [portfolio.id]
    affected_tickers = {item["ticker"] for item in dry_report["per_ticker"]}
    assert affected_tickers == {"WEGE3", "MTRE3", "TAEE11"}
    assert "PETR4" not in affected_tickers

    # 2) Execução real remove exatamente as 6 duplicatas e preserva integralmente PETR4
    clean_report = await cleanup_duplicate_dividends(db, dry_run=False)
    assert clean_report["dry_run"] is False
    assert clean_report["rows_deleted"] == 6

    wege_rows = (
        await db.execute(
            select(AssetDividend)
            .where(AssetDividend.asset_id == wege.id)
            .order_by(AssetDividend.ex_date.asc())
        )
    ).scalars().all()
    assert len(wege_rows) == 2
    assert wege_rows[0].dividend_type is DividendType.DIVIDENDO
    assert wege_rows[0].source == "b3"
    assert wege_rows[0].payment_date == date(2025, 3, 28)
    assert Decimal(str(wege_rows[0].value_per_unit)) == Decimal("0.30363042")
    assert wege_rows[1].dividend_type is DividendType.JCP

    mtre_rows = (
        await db.execute(select(AssetDividend).where(AssetDividend.asset_id == mtre.id))
    ).scalars().all()
    assert len(mtre_rows) == 1
    assert Decimal(str(mtre_rows[0].value_per_unit)) == Decimal("0.04045000")

    taee_rows = (
        await db.execute(select(AssetDividend).where(AssetDividend.asset_id == taee.id))
    ).scalars().all()
    assert len(taee_rows) == 1
    assert Decimal(str(taee_rows[0].value_per_unit)) == Decimal("0.75000000")

    petr_rows = (
        await db.execute(select(AssetDividend).where(AssetDividend.asset_id == petr.id))
    ).scalars().all()
    assert len(petr_rows) == 5

    # 3) Nova auditoria após limpeza deve retornar 0 duplicatas
    post_audit = await audit_duplicate_dividends(db)
    assert post_audit["rows_to_delete"] == 0
    assert post_audit["rows_to_reclassify"] == 0

    # 4) Contratos downstream (Proventos, Resumo e Snapshots/TWR) refletem valores exatos
    entitlements = await load_portfolio_dividend_entitlements(db, portfolio.id)
    taee_total = aggregate_received_entitlements(
        entitlements, as_of=date(2025, 12, 31), tickers=("TAEE11",)
    )
    assert taee_total == Decimal("75.00")

    mtre_total = aggregate_received_entitlements(
        entitlements, as_of=date(2025, 12, 31), tickers=("MTRE3",)
    )
    assert mtre_total == Decimal("4.05")

    by_day, _acc = group_received_entitlements_by_day(entitlements)
    # Yahoo fake payment_date (2025-03-17) foi removido; pagamento real em 2025-03-28 preservado
    assert date(2025, 3, 17) not in by_day
    assert by_day[date(2025, 3, 28)] == Decimal("30.36")


@pytest.mark.asyncio
async def test_upsert_parsed_events_reconciles_b3_brapi_and_replaces_yahoo(
    db: AsyncSession,
) -> None:
    alos = Asset(ticker="ALOS3", name="Allos", asset_type="ACAO", currency="BRL")
    db.add(alos)
    await db.commit()

    # Simula linha legada do Yahoo Finance existente antes da chegada de B3/BRAPI
    db.add(
        AssetDividend(
            asset_id=alos.id,
            record_date=None,
            ex_date=date(2026, 3, 16),
            payment_date=date(2026, 3, 16),
            dividend_type=DividendType.DIVIDENDO,
            value_per_unit=Decimal("0.10000000"),
            source="yfinance_history",
        )
    )
    await db.commit()

    # 1. Chega evento oficial B3 sem paymentDate e com 8 casas decimais
    c1, u1, _ = await _upsert_parsed_events(
        db,
        asset_id=alos.id,
        asset_type="ACAO",
        source="b3",
        raw_rows=(
            {
                "lastDatePrior": "2026-03-13",
                "rate": "0.10123456",
                "label": "DIVIDENDO",
                "eventCategory": "cash",
            },
        ),
        start_date=date(2026, 1, 1),
        end_date=date(2026, 12, 31),
    )
    assert c1 == 1
    assert u1 == 0

    # 2. Chega evento BRAPI do mesmo dividendo com paymentDate real e 6 casas decimais
    c2, u2, _ = await _upsert_parsed_events(
        db,
        asset_id=alos.id,
        asset_type="ACAO",
        source="brapi",
        raw_rows=(
            {
                "lastDatePrior": "2026-03-13",
                "paymentDate": "2026-03-25",
                "rate": "0.101235",
                "label": "DIVIDENDO",
                "eventCategory": "cash",
            },
        ),
        start_date=date(2026, 1, 1),
        end_date=date(2026, 12, 31),
    )
    assert c2 == 0
    assert u2 == 1

    rows = (
        await db.execute(select(AssetDividend).where(AssetDividend.asset_id == alos.id))
    ).scalars().all()
    assert len(rows) == 1
    assert rows[0].source == "b3"
    assert rows[0].payment_date == date(2026, 3, 25)
    assert Decimal(str(rows[0].value_per_unit)) == Decimal("0.10123456")


@pytest.mark.asyncio
async def test_undated_b3_row_never_merges_two_distinct_dated_installments(
    db: AsyncSession,
) -> None:
    petr = Asset(ticker="PETR4", name="Petrobras", asset_type="ACAO", currency="BRL")
    db.add(petr)
    await db.flush()

    db.add_all(
        [
            AssetDividend(
                asset_id=petr.id,
                record_date=date(2025, 4, 16),
                ex_date=date(2025, 4, 17),
                payment_date=date(2025, 5, 20),
                dividend_type=DividendType.DIVIDENDO,
                value_per_unit=Decimal("0.55000000"),
                source="brapi",
            ),
            AssetDividend(
                asset_id=petr.id,
                record_date=date(2025, 4, 16),
                ex_date=date(2025, 4, 17),
                payment_date=date(2025, 6, 20),
                dividend_type=DividendType.DIVIDENDO,
                value_per_unit=Decimal("0.55000000"),
                source="brapi",
            ),
            AssetDividend(
                asset_id=petr.id,
                record_date=date(2025, 4, 16),
                ex_date=date(2025, 4, 17),
                payment_date=None,
                dividend_type=DividendType.DIVIDENDO,
                value_per_unit=Decimal("0.55000000"),
                source="b3",
            ),
        ]
    )
    await db.commit()

    report = await cleanup_duplicate_dividends(db, dry_run=False)
    assert report["rows_deleted"] == 1

    remaining = (
        await db.execute(
            select(AssetDividend)
            .where(AssetDividend.asset_id == petr.id)
            .order_by(AssetDividend.payment_date.asc())
        )
    ).scalars().all()
    assert len(remaining) == 2
    assert [r.payment_date for r in remaining] == [date(2025, 5, 20), date(2025, 6, 20)]


@pytest.mark.asyncio
async def test_brapi_does_not_overwrite_official_b3_amount_even_with_more_decimals(
    db: AsyncSession,
) -> None:
    vale = Asset(ticker="VALE3", name="Vale", asset_type="ACAO", currency="BRL")
    db.add(vale)
    await db.commit()

    await _upsert_parsed_events(
        db,
        asset_id=vale.id,
        asset_type="ACAO",
        source="b3",
        raw_rows=(
            {
                "lastDatePrior": "2026-04-10",
                "rate": "0.12",
                "label": "DIVIDENDO",
                "eventCategory": "cash",
            },
        ),
        start_date=date(2026, 1, 1),
        end_date=date(2026, 12, 31),
    )

    await _upsert_parsed_events(
        db,
        asset_id=vale.id,
        asset_type="ACAO",
        source="brapi",
        raw_rows=(
            {
                "lastDatePrior": "2026-04-10",
                "paymentDate": "2026-04-28",
                "rate": "0.123456",
                "label": "DIVIDENDO",
                "eventCategory": "cash",
            },
        ),
        start_date=date(2026, 1, 1),
        end_date=date(2026, 12, 31),
    )

    rows = (
        await db.execute(select(AssetDividend).where(AssetDividend.asset_id == vale.id))
    ).scalars().all()
    assert len(rows) == 1
    assert rows[0].source == "b3"
    assert rows[0].payment_date == date(2026, 4, 28)
    assert Decimal(str(rows[0].value_per_unit)) == Decimal("0.12000000")


@pytest.mark.asyncio
async def test_same_source_distinct_approval_dates_are_not_merged_when_one_is_undated(
    db: AsyncSession,
) -> None:
    itub = Asset(ticker="ITUB4", name="Itau", asset_type="ACAO", currency="BRL")
    db.add(itub)
    await db.flush()

    db.add_all(
        [
            AssetDividend(
                asset_id=itub.id,
                record_date=date(2025, 7, 10),
                ex_date=date(2025, 7, 11),
                payment_date=None,
                approved_on=date(2025, 6, 1),
                dividend_type=DividendType.DIVIDENDO,
                value_per_unit=Decimal("0.12000000"),
                source="b3",
            ),
            AssetDividend(
                asset_id=itub.id,
                record_date=date(2025, 7, 10),
                ex_date=date(2025, 7, 11),
                payment_date=date(2025, 8, 1),
                approved_on=date(2025, 7, 1),
                dividend_type=DividendType.DIVIDENDO,
                value_per_unit=Decimal("0.12300000"),
                source="b3",
            ),
        ]
    )
    await db.commit()

    report = await cleanup_duplicate_dividends(db, dry_run=False)
    assert report["rows_deleted"] == 0

    remaining = (
        await db.execute(select(AssetDividend).where(AssetDividend.asset_id == itub.id))
    ).scalars().all()
    assert len(remaining) == 2


@pytest.mark.asyncio
async def test_noncash_authoritative_event_does_not_shadow_yahoo_cash_dividend(
    db: AsyncSession,
) -> None:
    bbdc = Asset(ticker="BBDC4", name="Bradesco", asset_type="ACAO", currency="BRL")
    db.add(bbdc)
    await db.flush()

    db.add_all(
        [
            AssetDividend(
                asset_id=bbdc.id,
                record_date=None,
                ex_date=date(2025, 4, 2),
                payment_date=date(2025, 4, 2),
                dividend_type=DividendType.DIVIDENDO,
                value_per_unit=Decimal("0.01897481"),
                source="yfinance_history",
            ),
            AssetDividend(
                asset_id=bbdc.id,
                record_date=date(2025, 4, 1),
                ex_date=date(2025, 4, 2),
                payment_date=None,
                dividend_type=DividendType.BONIFICACAO,
                value_per_unit=Decimal("0"),
                factor=Decimal("0.10"),
                source="brapi",
            ),
        ]
    )
    await db.commit()

    report = await cleanup_duplicate_dividends(db, dry_run=False)
    assert report["rows_deleted"] == 0

    remaining = (
        await db.execute(select(AssetDividend).where(AssetDividend.asset_id == bbdc.id))
    ).scalars().all()
    assert len(remaining) == 2


@pytest.mark.asyncio
async def test_collapsed_aggregate_protects_similar_sibling_components_from_merging(
    db: AsyncSession,
) -> None:
    bbas = Asset(ticker="BBAS3", name="Banco do Brasil", asset_type="ACAO", currency="BRL")
    db.add(bbas)
    await db.flush()

    db.add_all(
        [
            AssetDividend(
                asset_id=bbas.id,
                record_date=date(2025, 9, 10),
                ex_date=date(2025, 9, 11),
                payment_date=date(2025, 9, 25),
                approved_on=date(2025, 9, 1),
                dividend_type=DividendType.DIVIDENDO,
                value_per_unit=Decimal("0.10000000"),
                source="b3",
            ),
            AssetDividend(
                asset_id=bbas.id,
                record_date=date(2025, 9, 10),
                ex_date=date(2025, 9, 11),
                payment_date=date(2025, 9, 25),
                approved_on=date(2025, 9, 1),
                dividend_type=DividendType.DIVIDENDO,
                value_per_unit=Decimal("0.10400000"),
                source="b3",
            ),
            AssetDividend(
                asset_id=bbas.id,
                record_date=date(2025, 9, 10),
                ex_date=date(2025, 9, 11),
                payment_date=date(2025, 9, 25),
                approved_on=None,
                dividend_type=DividendType.DIVIDENDO,
                value_per_unit=Decimal("0.20400000"),
                source="b3",
            ),
        ]
    )
    await db.commit()

    report = await cleanup_duplicate_dividends(db, dry_run=False)
    assert report["rows_deleted"] == 1

    remaining = (
        await db.execute(
            select(AssetDividend)
            .where(AssetDividend.asset_id == bbas.id)
            .order_by(AssetDividend.value_per_unit.asc())
        )
    ).scalars().all()
    assert len(remaining) == 2
    assert [Decimal(str(r.value_per_unit)) for r in remaining] == [
        Decimal("0.10000000"),
        Decimal("0.10400000"),
    ]

    # Segunda execução consecutiva deve ser 100% idempotente (0 remoções)
    second_report = await cleanup_duplicate_dividends(db, dry_run=False)
    assert second_report["rows_deleted"] == 0
    remaining_after = (
        await db.execute(
            select(AssetDividend)
            .where(AssetDividend.asset_id == bbas.id)
            .order_by(AssetDividend.value_per_unit.asc())
        )
    ).scalars().all()
    assert len(remaining_after) == 2


@pytest.mark.asyncio
async def test_incremental_upsert_drops_aggregate_and_preserves_both_similar_components(
    db: AsyncSession,
) -> None:
    sanb = Asset(ticker="SANB11", name="Santander", asset_type="ACAO", currency="BRL")
    db.add(sanb)
    await db.commit()

    created, updated, unchanged = await _upsert_parsed_events(
        db,
        asset_id=sanb.id,
        asset_type="ACAO",
        source="b3",
        raw_rows=(
            {
                "lastDatePrior": "2026-09-10",
                "paymentDate": "2026-09-25",
                "approvedOn": "2026-09-01",
                "rate": "0.10000000",
                "label": "DIVIDENDO",
                "eventCategory": "cash",
            },
            {
                "lastDatePrior": "2026-09-10",
                "paymentDate": "2026-09-25",
                "approvedOn": "2026-09-01",
                "rate": "0.10400000",
                "label": "DIVIDENDO",
                "eventCategory": "cash",
            },
            {
                "lastDatePrior": "2026-09-10",
                "paymentDate": "2026-09-25",
                "rate": "0.20400000",
                "label": "DIVIDENDO",
                "eventCategory": "cash",
            },
        ),
        start_date=date(2026, 1, 1),
        end_date=date(2026, 12, 31),
    )
    assert created == 2
    assert updated == 0
    assert unchanged == 1

    rows = (
        await db.execute(
            select(AssetDividend)
            .where(AssetDividend.asset_id == sanb.id)
            .order_by(AssetDividend.value_per_unit.asc())
        )
    ).scalars().all()
    assert [Decimal(str(r.value_per_unit)) for r in rows] == [
        Decimal("0.10000000"),
        Decimal("0.10400000"),
    ]

    # Revisão subsequente de um dos componentes (0.100 -> 0.101, agregado 0.205)
    # deve atualizar o slot correspondente sem inserir um terceiro registro
    c2, u2, unch2 = await _upsert_parsed_events(
        db,
        asset_id=sanb.id,
        asset_type="ACAO",
        source="b3",
        raw_rows=(
            {
                "lastDatePrior": "2026-09-10",
                "paymentDate": "2026-09-25",
                "approvedOn": "2026-09-01",
                "rate": "0.10100000",
                "label": "DIVIDENDO",
                "eventCategory": "cash",
            },
            {
                "lastDatePrior": "2026-09-10",
                "paymentDate": "2026-09-25",
                "approvedOn": "2026-09-01",
                "rate": "0.10400000",
                "label": "DIVIDENDO",
                "eventCategory": "cash",
            },
            {
                "lastDatePrior": "2026-09-10",
                "paymentDate": "2026-09-25",
                "rate": "0.20500000",
                "label": "DIVIDENDO",
                "eventCategory": "cash",
            },
        ),
        start_date=date(2026, 1, 1),
        end_date=date(2026, 12, 31),
    )
    assert c2 == 0
    assert u2 == 1
    assert unch2 == 2

    rows_after = (
        await db.execute(
            select(AssetDividend)
            .where(AssetDividend.asset_id == sanb.id)
            .order_by(AssetDividend.value_per_unit.asc())
        )
    ).scalars().all()
    assert [Decimal(str(r.value_per_unit)) for r in rows_after] == [
        Decimal("0.10100000"),
        Decimal("0.10400000"),
    ]
