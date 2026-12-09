"""Reconciliação dry-run-first da incorporação oficial RBRF11 -> RBRX11 (Nov/2025).

Uso:
  python -m scripts.reconcile_rbrf11_rbrx11_incorporation --portfolio-id 66
  python -m scripts.reconcile_rbrf11_rbrx11_incorporation --portfolio-id 66 --execute --clean-synthetic-b3

Por padrão executa em DRY-RUN (rollback ao final), provando identidade do alvo,
contagens de escrita e projeção antes/depois para RBRF11 e RBRX11.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal
from app.models.asset import Asset
from app.models.corporate_event import (
    CorporateEvent,
    CorporateEventDestinationLeg,
    CorporateEventStatus,
    CorporateEventType,
)
from app.models.corporate_event_reconciliation_evidence import (
    CorporateEventReconciliationEvidence,
)
from app.models.transaction import Transaction
from app.services.corporate_action_position_reader import (
    load_global_corporate_actions_by_ticker,
)
from app.services.snapshot_position_projection import project_transaction_timelines

SOURCE_PROVIDER = "issuer_official"
SOURCE_EVENT_ID = "b3-rbrf11-rbrx11-incorporacao-2025-11-26"
SOURCE_TICKER = "RBRF11"
DEST_TICKER = "RBRX11"
SOURCE_ISIN = "BRRBRFCTF006"
DEST_ISIN = "BRRBRXCTF007"
EFFECTIVE_DATE = date(2025, 11, 26)
RECORD_DATE = date(2025, 10, 31)
CONVERSION_FACTOR = Decimal("0.854379124850")
FRACTION_AUCTION_PRICE_BRL = Decimal("8.397881618")
EVIDENCE_REF = (
    "Fato Relevante BTG Pactual / RBR Asset (Nov/2025) - Incorporacao RBRF11 em RBRX11 "
    "(fator 0.85437912485, leilao fracoes R$ 8.397881618/cota)"
)


async def _project_pair(
    db: AsyncSession, portfolio_id: int
) -> dict[str, dict[str, str]]:
    tx_res = await db.execute(
        select(Transaction)
        .where(
            Transaction.portfolio_id == portfolio_id,
            Transaction.ticker.in_([SOURCE_TICKER, DEST_TICKER]),
        )
        .order_by(Transaction.date.asc(), Transaction.id.asc())
    )
    txs = list(tx_res.scalars().all())
    actions = await load_global_corporate_actions_by_ticker(
        db, [SOURCE_TICKER, DEST_TICKER]
    )
    timelines = project_transaction_timelines(
        transactions=txs,
        actions_by_ticker=actions,
        target_date=date(2026, 12, 31),
    )
    out: dict[str, dict[str, str]] = {}
    for ticker in (SOURCE_TICKER, DEST_TICKER):
        if ticker in timelines:
            proj = timelines[ticker][0]
            out[ticker] = {
                "quantity": str(proj.quantity),
                "total_cost": str(proj.total_cost),
                "average_price": str(proj.average_price),
                "realized_pnl": str(proj.realized_pnl),
                "applied_event_ids": ",".join(proj.applied_event_ids),
                "cash_flows": str(len(proj.corporate_action_cash_flows)),
            }
    return out


async def reconcile(
    db: AsyncSession,
    *,
    portfolio_id: int | None,
    clean_synthetic_b3: bool,
    execute: bool,
) -> dict[str, Any]:
    db_ident = (
        await db.execute(text("SELECT current_database(), inet_server_addr()::text"))
    ).one()

    assets_res = await db.execute(
        select(Asset).where(Asset.ticker.in_([SOURCE_TICKER, DEST_TICKER]))
    )
    assets_by_ticker = {a.ticker.upper(): a for a in assets_res.scalars().all()}
    if SOURCE_TICKER not in assets_by_ticker or DEST_TICKER not in assets_by_ticker:
        raise RuntimeError("Ativos RBRF11 e/ou RBRX11 nao encontrados em assets.")

    source_asset = assets_by_ticker[SOURCE_TICKER]
    dest_asset = assets_by_ticker[DEST_TICKER]
    source_isin = (getattr(source_asset, "isin_code", None) or SOURCE_ISIN).strip().upper()
    dest_isin = (getattr(dest_asset, "isin_code", None) or DEST_ISIN).strip().upper()

    before_projection = (
        await _project_pair(db, portfolio_id) if portfolio_id is not None else {}
    )

    writes = {
        "corporate_events_upserted": 0,
        "destination_legs_upserted": 0,
        "evidences_upserted": 0,
        "synthetic_transactions_deleted": 0,
        "synthetic_transaction_ids": [],
    }

    existing_ev_res = await db.execute(
        select(CorporateEvent).where(
            CorporateEvent.source_provider == SOURCE_PROVIDER,
            CorporateEvent.source_event_id == SOURCE_EVENT_ID,
        )
    )
    event = existing_ev_res.scalar_one_or_none()
    now_utc = datetime.now(timezone.utc)

    if event is None:
        event = CorporateEvent(
            asset_id=source_asset.id,
            ticker=SOURCE_TICKER,
            event_type=CorporateEventType.INCORPORACAO.value,
            status=CorporateEventStatus.APLICADO.value,
            description=(
                "Incorporação do RBRF11 pelo RBRX11 (fator 0,85437912485 cota RBRX11 por cota RBRF11; "
                "leilão de frações a R$ 8,397881618/cota)."
            ),
            portfolio_id=None,
            destination_asset_id=dest_asset.id,
            destination_ticker=DEST_TICKER,
            isin_code=source_isin,
            destination_isin_code=dest_isin,
            reconciliation_status="MATCHED",
            requires_review=False,
            is_canonical=True,
            source_provider=SOURCE_PROVIDER,
            source_event_id=SOURCE_EVENT_ID,
            record_date=RECORD_DATE,
            effective_date=EFFECTIVE_DATE,
            quantity_factor=CONVERSION_FACTOR,
            destination_cost_allocation=Decimal("1"),
            source_quantity_factor=Decimal("0"),
            source_cost_allocation=Decimal("0"),
            fractional_settlement_price=FRACTION_AUCTION_PRICE_BRL,
            cash_treatment="ISSUER_AUCTION_SETTLEMENT",
            currency="BRL",
            reconciled_at=now_utc,
            reviewed_at=now_utc,
            review_note=EVIDENCE_REF,
        )
        db.add(event)
        await db.flush()
        writes["corporate_events_upserted"] = 1
    else:
        event.reconciliation_status = "MATCHED"
        event.requires_review = False
        event.is_canonical = True
        event.effective_date = EFFECTIVE_DATE
        event.isin_code = source_isin
        event.destination_isin_code = dest_isin
        event.source_quantity_factor = Decimal("0")
        event.source_cost_allocation = Decimal("0")
        event.quantity_factor = CONVERSION_FACTOR
        event.destination_cost_allocation = Decimal("1")
        event.fractional_settlement_price = FRACTION_AUCTION_PRICE_BRL
        event.cash_treatment = "ISSUER_AUCTION_SETTLEMENT"
        await db.flush()

    leg_res = await db.execute(
        select(CorporateEventDestinationLeg).where(
            CorporateEventDestinationLeg.corporate_event_id == event.id,
            CorporateEventDestinationLeg.destination_isin_code == dest_isin,
        )
    )
    leg = leg_res.scalar_one_or_none()
    if leg is None:
        leg = CorporateEventDestinationLeg(
            corporate_event_id=event.id,
            destination_asset_id=dest_asset.id,
            destination_ticker=DEST_TICKER,
            destination_isin_code=dest_isin,
            quantity_factor=CONVERSION_FACTOR,
            cost_allocation=Decimal("1"),
            evidence_reference=EVIDENCE_REF,
        )
        db.add(leg)
        await db.flush()
        writes["destination_legs_upserted"] = 1

    evid_res = await db.execute(
        select(CorporateEventReconciliationEvidence).where(
            CorporateEventReconciliationEvidence.corporate_event_id == event.id
        )
    )
    evidence = evid_res.scalar_one_or_none()
    if evidence is None:
        evidence = CorporateEventReconciliationEvidence(
            corporate_event_id=event.id,
            decision="MATCHED",
            evidence_type="OFFICIAL_ISSUER_DOCUMENT",
            evidence_reference=EVIDENCE_REF,
            fractional_policy="CASH_SETTLEMENT",
            fractional_settlement_price=FRACTION_AUCTION_PRICE_BRL,
            cash_treatment="ISSUER_AUCTION_SETTLEMENT",
            notes="Incorporação oficial RBRF11 -> RBRX11 validada com Fato Relevante BTG/RBR.",
        )
        db.add(evidence)
        await db.flush()
        writes["evidences_upserted"] = 1

    if portfolio_id is not None and clean_synthetic_b3:
        tx_res = await db.execute(
            select(Transaction).where(
                Transaction.portfolio_id == portfolio_id,
                Transaction.ticker.in_([SOURCE_TICKER, DEST_TICKER]),
            )
        )
        for tx in tx_res.scalars().all():
            notes = str(tx.notes or "")
            is_rbrx_atualizacao = (
                tx.ticker == DEST_TICKER
                and Decimal(str(tx.price)) <= Decimal("0.01")
                and ("Atualização" in notes or "Fração em Ativos" in notes)
            )
            is_rbrf_liquidation_resgate = (
                tx.ticker == SOURCE_TICKER
                and str(getattr(tx.operation, "value", tx.operation)) == "sell"
                and tx.date == date(2025, 12, 1)
                and Decimal(str(tx.price)) <= Decimal("0.50")
            )
            if is_rbrx_atualizacao or is_rbrf_liquidation_resgate:
                writes["synthetic_transaction_ids"].append(int(tx.id))
                await db.delete(tx)
        writes["synthetic_transactions_deleted"] = len(
            writes["synthetic_transaction_ids"]
        )
        await db.flush()

    after_projection = (
        await _project_pair(db, portfolio_id) if portfolio_id is not None else {}
    )

    if execute:
        await db.commit()
    else:
        await db.rollback()

    return {
        "mode": "EXECUTE" if execute else "DRY_RUN",
        "database": db_ident[0],
        "server_addr": db_ident[1],
        "portfolio_id": portfolio_id,
        "writes": writes,
        "before_projection": before_projection,
        "after_projection": after_projection,
    }


async def _main() -> None:
    parser = argparse.ArgumentParser(
        description="Reconcilia incorporacao RBRF11 -> RBRX11 (dry-run por padrao)."
    )
    parser.add_argument("--portfolio-id", type=int, default=None)
    parser.add_argument("--clean-synthetic-b3", action="store_true")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()

    async with AsyncSessionLocal() as db:
        report = await reconcile(
            db,
            portfolio_id=args.portfolio_id,
            clean_synthetic_b3=args.clean_synthetic_b3,
            execute=args.execute,
        )
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(_main())
