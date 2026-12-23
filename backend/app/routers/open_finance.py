"""Rota Open Finance (Investimentos) do SGI — reutiliza a conexão Meu Pluggy do SGF via ponte segura."""

from __future__ import annotations

from datetime import date as DateType
import re
from typing import Any, Optional

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access_context import PortfolioAccessContext, PortfolioAccessDenied
from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.asset import Asset
from app.models.portfolio import Portfolio
from app.models.transaction import Transaction
from app.models.user import User
from app.repositories.portfolio_access_repository import get_accessible_portfolio
from app.routers.transactions import _run_snapshot_backfill
from app.schemas.transaction import TransactionCreate
from app.services.portfolio_service import invalidate_portfolio_cache
from app.services.transaction_write_service import (
    TransactionWriteError,
    WRITE_PORTFOLIO_TRANSACTIONS,
    create_transaction_record,
)
from app.services.treasury_catalog_service import resolve_treasury_symbol

router = APIRouter()

_FIXED_INCOME_SUBTYPES = {
    "CDB",
    "LCI",
    "LCA",
    "CRI",
    "CRA",
    "DEBENTURE",
    "LC",
    "LF",
    "RDB",
    "COE",
}


def _map_pluggy_asset_type(inv_type: str, subtype: Optional[str], name: str) -> str:
    t = (inv_type or "").strip().upper()
    st = (subtype or "").strip().upper()
    upper_name = (name or "").strip().upper()

    if st == "REAL_ESTATE_FUND":
        return "FII"
    if st == "BDR":
        return "BDR"
    if st == "ETF" or t == "ETF":
        return "ETF_NACIONAL"
    if st == "STOCK" or t == "EQUITY":
        return "ACAO"
    if st == "TREASURY" or "TESOURO" in upper_name:
        return "TESOURO_DIRETO"
    if t == "FIXED_INCOME" or st in _FIXED_INCOME_SUBTYPES:
        return "RENDA_FIXA"
    return "OUTRO"


_CATALOG_TYPE_PRIORITY = {
    "ETF_NACIONAL": 1,
    "FII": 2,
    "BDR": 3,
    "ETF_INTERNACIONAL": 4,
    "STOCK": 5,
    "ACAO": 6,
    "TESOURO_DIRETO": 7,
    "RENDA_FIXA": 8,
}


async def _refine_asset_type_with_catalog(
    db: AsyncSession,
    *,
    ticker: str,
    mapped_type: str,
) -> str:
    """Usa o catálogo canônico do SGI para corrigir classificações genéricas do Pluggy (ex.: ETFs como STOCK)."""
    if mapped_type not in {"ACAO", "FII", "BDR", "ETF_NACIONAL", "OUTRO"} or not ticker:
        return mapped_type
    rows = (
        await db.execute(
            select(Asset.asset_type).where(Asset.ticker.ilike(ticker.strip().upper()))
        )
    ).scalars().all()
    if not rows:
        return mapped_type
    types = [str(r).upper() for r in rows if r]
    if mapped_type == "ACAO":
        for preferred in ("ETF_NACIONAL", "FII", "BDR"):
            if preferred in types:
                return preferred
    if mapped_type in types:
        return mapped_type
    types.sort(key=lambda t: _CATALOG_TYPE_PRIORITY.get(t, 99))
    return types[0]


def _resolve_import_ticker(
    *,
    code: Optional[str],
    name: str,
    asset_type: str,
    due_date: Optional[str],
) -> str:
    cleaned_name = re.sub(r"\s+", " ", (name or "").strip().upper())
    # No Open Finance (Pluggy), Tesouro Direto traz o ISIN (ex.: BRSTNCNAP0E3) em `code`.
    # O catálogo canônico do SGI resolve Tesouro Direto pelo nome do título, nunca pelo ISIN.
    if asset_type == "TESOURO_DIRETO":
        return cleaned_name[:80] or "TESOURO DIRETO"
    cleaned_code = (code or "").strip().upper()
    if cleaned_code:
        return cleaned_code[:40]
    safe = re.sub(r"[^A-Z0-9\s\-]", "", cleaned_name).strip()
    if due_date and len(due_date) >= 4:
        suffix = f" {due_date[:4]}"
        return f"{safe[: max(1, 40 - len(suffix))]}{suffix}".strip()
    return (safe or "RENDA FIXA")[:40]


def _parse_iso_date(raw: Optional[str]) -> Optional[DateType]:
    if not raw:
        return None
    try:
        return DateType.fromisoformat(str(raw)[:10])
    except ValueError:
        return None


class OpenFinanceImportItem(BaseModel):
    external_id: str = Field(..., min_length=1, max_length=160)
    name: str = Field(..., min_length=1, max_length=200)
    code: Optional[str] = None
    type: str = "OTHER"
    subtype: Optional[str] = None
    institution: Optional[str] = None
    quantity: float = 0.0
    balance: float = 0.0
    amount: float = 0.0
    issue_date: Optional[str] = None
    due_date: Optional[str] = None
    rate: Optional[float] = None
    rate_type: Optional[str] = None


class OpenFinanceImportRequest(BaseModel):
    portfolio_id: int = Field(..., gt=0)
    items: list[OpenFinanceImportItem] = Field(..., min_length=1, max_length=200)


@router.get("/investments")
async def list_open_finance_investments(
    include_inactive: bool = Query(False),
    portfolio_id: Optional[int] = Query(None, gt=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Busca investimentos do usuário via ponte interna do SGF (Meu Pluggy)."""
    if not getattr(current_user, "email_verified", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Verifique seu e-mail antes de consultar o Open Finance.",
        )

    bridge_secret = (settings.CONSOLE_BRIDGE_SECRET or "").strip()
    if not bridge_secret:
        return {
            "configured": False,
            "total_balance": 0.0,
            "active_count": 0,
            "inactive_count": 0,
            "by_type": {},
            "items": [],
        }

    try:
        async with httpx.AsyncClient(timeout=25.0) as client:
            res = await client.get(
                f"{settings.SGF_INTERNAL_URL.rstrip('/')}/api/v1/open-finance/internal/investments",
                params={"email": current_user.email},
                headers={"X-Console-Bridge-Secret": bridge_secret},
            )
            if not res.is_success:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Não foi possível consultar a conexão Open Finance no momento.",
                )
            payload = res.json()
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Serviço Open Finance temporariamente indisponível.",
        ) from exc

    if not payload.get("configured"):
        return {
            "configured": False,
            "total_balance": 0.0,
            "active_count": 0,
            "inactive_count": 0,
            "by_type": {},
            "items": [],
        }

    # Tickers e marcadores [OpenFinance:<id>] já presentes na carteira alvo (ou em todas ativas)
    tx_stmt = (
        select(Transaction.ticker, Transaction.notes)
        .join(Portfolio, Portfolio.id == Transaction.portfolio_id)
        .where(Portfolio.user_id == current_user.id, Portfolio.is_active.is_(True))
    )
    if portfolio_id is not None:
        tx_stmt = tx_stmt.where(Portfolio.id == portfolio_id)
    sgi_rows = (await db.execute(tx_stmt)).all()
    sgi_tickers = {str(r[0]).strip().upper() for r in sgi_rows if r[0]}
    imported_external_ids: set[str] = set()
    for _, note in sgi_rows:
        if note and "[OpenFinance:" in note:
            for m in re.findall(r"\[OpenFinance:([^\]]+)\]", note):
                imported_external_ids.add(m.strip())

    raw_items = list(payload.get("investments") or [])
    items: list[dict[str, Any]] = []
    by_type: dict[str, float] = {}
    total_balance = 0.0
    active_count = 0
    inactive_count = 0

    for inv in raw_items:
        inv_status = str(inv.get("status") or "").upper()
        balance = float(inv.get("balance") or 0.0)
        is_active = inv_status == "ACTIVE" or balance > 0.0

        if is_active:
            active_count += 1
        else:
            inactive_count += 1
            if not include_inactive:
                continue

        inv_type = str(inv.get("type") or "OTHER").upper()
        subtype = inv.get("subtype")
        code = str(inv.get("code") or "").strip().upper()
        name = str(inv.get("name") or code or "Investimento").strip()
        inv_id = str(inv.get("id") or f"{code}-{name}")
        inst = inv.get("institution")
        inst_name = inst.get("name") if isinstance(inst, dict) else None
        asset_type = _map_pluggy_asset_type(inv_type, subtype, name)
        resolved_ticker = _resolve_import_ticker(
            code=code or None,
            name=name,
            asset_type=asset_type,
            due_date=str(inv.get("dueDate"))[:10] if inv.get("dueDate") else None,
        )
        asset_type = await _refine_asset_type_with_catalog(
            db, ticker=resolved_ticker, mapped_type=asset_type
        )
        canonical_td = (
            await resolve_treasury_symbol(db, resolved_ticker)
            if asset_type == "TESOURO_DIRETO"
            else None
        )
        in_sgi = bool(
            (code and code in sgi_tickers)
            or (canonical_td and canonical_td.strip().upper() in sgi_tickers)
            or inv_id in imported_external_ids
        )

        if is_active:
            total_balance += balance
            by_type[inv_type] = round(by_type.get(inv_type, 0.0) + balance, 2)

        issue_raw = inv.get("issueDate") or inv.get("date")
        items.append(
            {
                "id": inv_id,
                "name": name,
                "code": code or None,
                "type": inv_type,
                "subtype": subtype,
                "sgi_asset_type": asset_type,
                "status": inv_status or ("ACTIVE" if is_active else "INACTIVE"),
                "is_active": is_active,
                "institution": inst_name,
                "quantity": float(inv.get("quantity") or 0.0),
                "balance": round(balance, 2),
                "amount": round(float(inv.get("amount") or 0.0), 2),
                "issue_date": str(issue_raw)[:10] if issue_raw else None,
                "due_date": str(inv.get("dueDate"))[:10] if inv.get("dueDate") else None,
                "rate": inv.get("rate"),
                "rate_type": inv.get("rateType"),
                "in_sgi_portfolio": in_sgi,
            }
        )

    items.sort(key=lambda x: (0 if x["is_active"] else 1, -x["balance"], x["name"]))

    return {
        "configured": True,
        "total_balance": round(total_balance, 2),
        "active_count": active_count,
        "inactive_count": inactive_count,
        "by_type": by_type,
        "items": items,
    }


@router.post("/import")
async def import_open_finance_investments(
    payload: OpenFinanceImportRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Importa posições selecionadas do Open Finance usando o writer canônico do SGI."""
    access = PortfolioAccessContext.for_user(
        user_id=current_user.id,
        portfolio_id=payload.portfolio_id,
        permissions=frozenset({WRITE_PORTFOLIO_TRANSACTIONS}),
    )
    try:
        await get_accessible_portfolio(
            db,
            access,
            required_permission=WRITE_PORTFOLIO_TRANSACTIONS,
        )
    except PortfolioAccessDenied as exc:
        raise HTTPException(status_code=404, detail="Carteira não encontrada.") from exc

    # Deduplicação por [OpenFinance:<external_id>] já gravado na carteira autorizada
    existing_notes_rows = (
        await db.execute(
            select(Transaction.notes).where(
                Transaction.portfolio_id == payload.portfolio_id,
                Transaction.notes.is_not(None),
            )
        )
    ).scalars().all()
    existing_markers: set[str] = set()
    for note in existing_notes_rows:
        if note and "[OpenFinance:" in note:
            for m in re.findall(r"\[OpenFinance:([^\]]+)\]", note):
                existing_markers.add(m.strip())

    imported_count = 0
    skipped_count = 0
    errors: list[dict[str, str]] = []
    earliest_date: Optional[DateType] = None

    for item in payload.items:
        marker_id = item.external_id.strip()
        if marker_id in existing_markers:
            skipped_count += 1
            continue

        asset_type = _map_pluggy_asset_type(item.type, item.subtype, item.name)
        ticker = _resolve_import_ticker(
            code=item.code,
            name=item.name,
            asset_type=asset_type,
            due_date=item.due_date,
        )
        asset_type = await _refine_asset_type_with_catalog(
            db, ticker=ticker, mapped_type=asset_type
        )

        used_principal = item.amount > 0
        total_value = item.amount if used_principal else item.balance
        if asset_type == "RENDA_FIXA":
            quantity = 1.0
            price = round(total_value, 2)
        elif item.quantity > 0:
            quantity = float(item.quantity)
            price = round(total_value / quantity, 6) if total_value > 0 else 0.0
        else:
            errors.append(
                {
                    "name": item.name,
                    "detail": "Quantidade ausente para ativo negociado por cota/unidade.",
                }
            )
            continue

        if quantity <= 0 or price <= 0:
            errors.append(
                {
                    "name": item.name,
                    "detail": "Posição com saldo/quantidade zerados não pode ser importada.",
                }
            )
            continue

        # Evita retroagir saldo atual (já rentabilizado) para uma data histórica de emissão
        tx_date = (_parse_iso_date(item.issue_date) if used_principal else None) or DateType.today()
        inst_part = f" ({item.institution})" if item.institution else ""
        rate_part = (
            f" · {item.rate}% {item.rate_type or ''}".strip()
            if item.rate is not None
            else ""
        )
        due_part = f" · Venc. {item.due_date}" if item.due_date else ""
        notes = (
            f"Importado via Open Finance{inst_part}{rate_part}{due_part} "
            f"[OpenFinance:{marker_id}]"
        )

        tx_create = TransactionCreate(
            ticker=ticker,
            asset_type=asset_type,
            operation="buy",
            quantity=quantity,
            price=price,
            fees=0.0,
            date=tx_date,
            currency="BRL",
            notes=notes,
        )

        try:
            await create_transaction_record(
                db,
                portfolio_id=payload.portfolio_id,
                access=access,
                payload=tx_create,
            )
            existing_markers.add(marker_id)
            imported_count += 1
            if earliest_date is None or tx_date < earliest_date:
                earliest_date = tx_date
        except PortfolioAccessDenied as exc:
            raise HTTPException(status_code=404, detail="Carteira não encontrada.") from exc
        except TransactionWriteError:
            await db.rollback()
            errors.append(
                {
                    "name": item.name,
                    "detail": "Não foi possível importar este ativo (verifique o catálogo ou os dados do título).",
                }
            )

    if imported_count > 0 and earliest_date is not None:
        background_tasks.add_task(
            _run_snapshot_backfill,
            portfolio_id=payload.portfolio_id,
            tx_date=earliest_date,
        )
        background_tasks.add_task(
            invalidate_portfolio_cache,
            portfolio_id=payload.portfolio_id,
        )

    return {
        "imported_count": imported_count,
        "skipped_count": skipped_count,
        "errors": errors,
    }
