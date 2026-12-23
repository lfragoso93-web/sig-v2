"""Rota Open Finance (Investimentos) do SGI — reutiliza a conexão Meu Pluggy do SGF via ponte segura."""

from __future__ import annotations

from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.asset import Asset
from app.models.portfolio import Portfolio
from app.models.transaction import Transaction
from app.models.user import User

router = APIRouter()


@router.get("/investments")
async def list_open_finance_investments(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Busca apenas investimentos ativos do usuário via ponte interna do SGF (Meu Pluggy)."""
    bridge_secret = (settings.CONSOLE_BRIDGE_SECRET or "").strip()
    if not bridge_secret:
        return {
            "configured": False,
            "total_balance": 0.0,
            "active_count": 0,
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
            "by_type": {},
            "items": [],
        }

    # Tickers já presentes nas carteiras ativas do usuário no SGI (para conciliação)
    sgi_tickers_rows = (
        await db.execute(
            select(Asset.ticker)
            .join(Transaction, Transaction.asset_id == Asset.id)
            .join(Portfolio, Portfolio.id == Transaction.portfolio_id)
            .where(Portfolio.user_id == current_user.id, Portfolio.is_active.is_(True))
            .distinct()
        )
    ).scalars().all()
    sgi_tickers = {str(t).strip().upper() for t in sgi_tickers_rows if t}

    raw_items = list(payload.get("investments") or [])
    items: list[dict[str, Any]] = []
    by_type: dict[str, float] = {}
    total_balance = 0.0

    for inv in raw_items:
        inv_status = str(inv.get("status") or "").upper()
        balance = float(inv.get("balance") or 0.0)
        # Apenas investimentos ativos (ignora títulos resgatados / TOTAL_WITHDRAWAL)
        if inv_status != "ACTIVE" and balance <= 0.0:
            continue

        inv_type = str(inv.get("type") or "OTHER").upper()
        code = str(inv.get("code") or "").strip().upper()
        name = str(inv.get("name") or code or "Investimento").strip()
        inst = inv.get("institution")
        inst_name = inst.get("name") if isinstance(inst, dict) else None
        in_sgi = bool(code and code in sgi_tickers)

        total_balance += balance
        by_type[inv_type] = round(by_type.get(inv_type, 0.0) + balance, 2)

        items.append(
            {
                "id": str(inv.get("id") or f"{code}-{name}"),
                "name": name,
                "code": code or None,
                "type": inv_type,
                "subtype": inv.get("subtype"),
                "institution": inst_name,
                "quantity": float(inv.get("quantity") or 0.0),
                "balance": round(balance, 2),
                "amount": round(float(inv.get("amount") or 0.0), 2),
                "due_date": str(inv.get("dueDate"))[:10] if inv.get("dueDate") else None,
                "rate": inv.get("rate"),
                "rate_type": inv.get("rateType"),
                "in_sgi_portfolio": in_sgi,
            }
        )

    items.sort(key=lambda x: x["balance"], reverse=True)

    return {
        "configured": True,
        "total_balance": round(total_balance, 2),
        "active_count": len(items),
        "by_type": by_type,
        "items": items,
    }
