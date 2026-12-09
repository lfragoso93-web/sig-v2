"""Auditoria read-only de integridade para lançamentos simbólicos de eventos corporativos."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.portfolio import Portfolio
from app.models.transaction import Transaction


@dataclass(frozen=True)
class SymbolicCorporateEventFinding:
    portfolio_id: int
    portfolio_name: str
    transaction_id: int
    date: date
    ticker: str
    operation: str
    quantity: Decimal
    price: Decimal
    notes: str
    suspected_category: str


def _classify_symbolic_finding(notes: str, operation: str) -> str:
    lowered = notes.lower()
    if "atualização" in lowered or "atualizacao" in lowered:
        return "SUSPECTED_INCORPORATION_OR_CUSTODY_UPDATE"
    if "fração" in lowered or "fracao" in lowered:
        return "FRACTION_SETTLEMENT_SYMBOLIC_PRICE"
    if "desdobro" in lowered or "desdobramento" in lowered:
        return "SPLIT_IMPORTED_AS_TRANSACTION"
    if "bonificação" in lowered or "bonificacao" in lowered:
        return "BONUS_IMPORTED_AS_TRANSACTION"
    if "transferência" in lowered or "transferencia" in lowered:
        return "TRANSFER_SYMBOLIC_PRICE"
    return f"SYMBOLIC_PRICE_{operation.upper()}"


async def audit_symbolic_corporate_action_transactions(
    db: AsyncSession,
    *,
    portfolio_id: int | None = None,
) -> list[SymbolicCorporateEventFinding]:
    """Identifica transações com preço <= R$ 0,01 ou notas de evento corporativo B3.

    Operação estritamente read-only para detectar corrupção de preço médio causada
    por eventos corporativos importados como transações sintéticas.
    """

    stmt = (
        select(Transaction, Portfolio.name)
        .join(Portfolio, Portfolio.id == Transaction.portfolio_id)
        .where(
            or_(
                Transaction.price <= Decimal("0.01"),
                Transaction.notes.ilike("%Evento Corporativo%"),
                Transaction.notes.ilike("%Atualização%"),
                Transaction.notes.ilike("%Fração em Ativos%"),
            )
        )
        .order_by(Transaction.portfolio_id.asc(), Transaction.date.asc(), Transaction.id.asc())
    )
    if portfolio_id is not None:
        stmt = stmt.where(Transaction.portfolio_id == portfolio_id)

    result = await db.execute(stmt)
    findings: list[SymbolicCorporateEventFinding] = []
    for tx, portfolio_name in result.all():
        notes = str(tx.notes or "")
        op = str(getattr(tx.operation, "value", tx.operation) or "")
        findings.append(
            SymbolicCorporateEventFinding(
                portfolio_id=int(tx.portfolio_id),
                portfolio_name=str(portfolio_name or ""),
                transaction_id=int(tx.id),
                date=tx.date,
                ticker=str(tx.ticker).strip().upper(),
                operation=op,
                quantity=Decimal(str(tx.quantity)),
                price=Decimal(str(tx.price)),
                notes=notes,
                suspected_category=_classify_symbolic_finding(notes, op),
            )
        )
    return findings


def summarize_symbolic_findings(
    findings: list[SymbolicCorporateEventFinding],
) -> dict[str, Any]:
    by_category: dict[str, int] = {}
    affected_portfolios: set[int] = set()
    affected_tickers: set[str] = set()
    for item in findings:
        by_category[item.suspected_category] = (
            by_category.get(item.suspected_category, 0) + 1
        )
        affected_portfolios.add(item.portfolio_id)
        affected_tickers.add(item.ticker)
    return {
        "total_findings": len(findings),
        "affected_portfolio_ids": sorted(affected_portfolios),
        "affected_tickers": sorted(affected_tickers),
        "by_category": by_category,
    }
