"""Rota Open Finance (Investimentos) do SGI — reutiliza a conexão Meu Pluggy do SGF via ponte segura."""

from __future__ import annotations

from datetime import date as DateType
from decimal import Decimal
import re
from typing import Any, Optional, cast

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
from app.models.transaction import OperationType, Transaction
from app.models.user import User
from app.repositories.portfolio_access_repository import get_accessible_portfolio
from app.routers.transactions import _run_snapshot_backfill
from app.schemas.fixed_income_contract import (
    FixedIncomeContractCreate,
    Indexer,
    ProductType,
    RateUnit,
)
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
    "LIG",
    "RDB",
    "COE",
}

_PLUGGY_PRODUCT_TYPE_MAP: dict[str, ProductType] = {
    "CDB": "CDB",
    "RDB": "RDB",
    "LCI": "LCI",
    "LCA": "LCA",
    "LC": "LC",
    "LIG": "LIG",
    "CRI": "CRI",
    "CRA": "CRA",
    "DEBENTURE": "DEBENTURE",
    "LF": "LETRA_FINANCEIRA",
    "LETRA_FINANCEIRA": "LETRA_FINANCEIRA",
}

_PLUGGY_INDEXER_MAP: dict[str, tuple[Indexer, RateUnit]] = {
    "CDI": ("CDI", "PERCENT_OF_INDEXER"),
    "SELIC": ("SELIC", "PERCENT_OF_INDEXER"),
    "IPCA": ("IPCA_PLUS", "ANNUAL_SPREAD_PERCENT"),
    "IPCA_PLUS": ("IPCA_PLUS", "ANNUAL_SPREAD_PERCENT"),
    "IGPM": ("IGPM_PLUS", "ANNUAL_SPREAD_PERCENT"),
    "IGP-M": ("IGPM_PLUS", "ANNUAL_SPREAD_PERCENT"),
    "PRE": ("PREFIXADO", "ANNUAL_PERCENT"),
    "PREFIXADO": ("PREFIXADO", "ANNUAL_PERCENT"),
    "FIXED": ("PREFIXADO", "ANNUAL_PERCENT"),
}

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


def _build_fixed_income_contract(
    *,
    name: str,
    subtype: Optional[str],
    institution: Optional[str],
    rate: Optional[float],
    rate_type: Optional[str],
    due_date: Optional[str],
) -> FixedIncomeContractCreate:
    """Constrói metadados estruturados de Renda Fixa para o motor canônico do SGI."""
    st = (subtype or "").strip().upper()
    product_type: ProductType = _PLUGGY_PRODUCT_TYPE_MAP.get(st, "OUTRO")

    rt_key = (rate_type or "").strip().upper()
    indexer: Indexer | None = None
    rate_unit: RateUnit | None = None
    rate_value: Decimal | None = None

    if rt_key in _PLUGGY_INDEXER_MAP:
        indexer, rate_unit = _PLUGGY_INDEXER_MAP[rt_key]
        if rate is not None and rate >= 0:
            rate_value = Decimal(str(round(float(rate), 6)))
        else:
            rate_unit = None

    maturity = _parse_iso_date(due_date)
    issuer_clean = (institution or "").strip()[:150] or None

    return FixedIncomeContractCreate(
        display_name=(name or "Renda Fixa").strip()[:255],
        product_type=product_type,
        issuer=issuer_clean,
        indexer=indexer,
        rate_value=rate_value,
        rate_unit=rate_unit,
        maturity_date=maturity,
        liquidity_type="UNKNOWN",
        currency="BRL",
    )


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
    import_delta_only: bool = False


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
    """Busca investimentos do usuário via ponte interna do SGF (Meu Pluggy) com conciliação de saldo/qtd."""
    if not current_user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Conta inativa não pode consultar o Open Finance.",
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

    # Quantidades líquidas atuais e marcadores [OpenFinance:<id>] na carteira alvo
    tx_stmt = (
        select(Transaction.ticker, Transaction.operation, Transaction.quantity, Transaction.notes)
        .join(Portfolio, Portfolio.id == Transaction.portfolio_id)
        .where(Portfolio.user_id == current_user.id, Portfolio.is_active.is_(True))
    )
    if portfolio_id is not None:
        tx_stmt = tx_stmt.where(Portfolio.id == portfolio_id)
    sgi_rows = (await db.execute(tx_stmt)).all()

    sgi_qty_by_ticker: dict[str, float] = {}
    imported_external_ids: set[str] = set()
    for raw_ticker, raw_op, raw_qty, note in sgi_rows:
        t_key = str(raw_ticker or "").strip().upper()
        if t_key:
            op_val = raw_op.value if isinstance(raw_op, OperationType) else str(raw_op).lower()
            qty_val = float(raw_qty or 0.0)
            if op_val == OperationType.buy.value:
                sgi_qty_by_ticker[t_key] = sgi_qty_by_ticker.get(t_key, 0.0) + qty_val
            elif op_val == OperationType.sell.value:
                sgi_qty_by_ticker[t_key] = sgi_qty_by_ticker.get(t_key, 0.0) - qty_val
        if note and "[OpenFinance:" in note:
            for m in re.findall(r"\[OpenFinance:([^\]]+)\]", note):
                imported_external_ids.add(m.strip())

    # Zera quantidades negativas por segurança numérica
    for k in list(sgi_qty_by_ticker.keys()):
        if sgi_qty_by_ticker[k] <= 1e-6:
            sgi_qty_by_ticker[k] = 0.0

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

        match_key = (canonical_td or resolved_ticker).strip().upper()
        sgi_quantity = round(
            sgi_qty_by_ticker.get(match_key, sgi_qty_by_ticker.get(code, 0.0)),
            6,
        )
        pluggy_qty = float(inv.get("quantity") or 0.0)
        has_marker = inv_id in imported_external_ids
        in_sgi = bool(sgi_quantity > 1e-6 or has_marker)

        quantity_delta = 0.0
        if not is_active:
            reconciliation_status = "INACTIVE"
        elif asset_type == "RENDA_FIXA" or pluggy_qty <= 0:
            reconciliation_status = "MATCHED" if in_sgi else "NEW"
        elif not in_sgi:
            reconciliation_status = "NEW"
            quantity_delta = round(pluggy_qty, 6)
        else:
            quantity_delta = round(pluggy_qty - sgi_quantity, 6)
            if quantity_delta > 0.0001:
                reconciliation_status = "DELTA_BUY"
            elif quantity_delta < -0.0001:
                reconciliation_status = "DELTA_SELL"
            else:
                reconciliation_status = "MATCHED"
                quantity_delta = 0.0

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
                "quantity": pluggy_qty,
                "sgi_quantity": sgi_quantity,
                "quantity_delta": quantity_delta,
                "reconciliation_status": reconciliation_status,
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
    """Importa posições novas ou aportes adicionais (delta) do Open Finance pelo writer canônico do SGI."""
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

    # Carrega marcadores e quantidades atuais da carteira autorizada
    existing_rows = (
        await db.execute(
            select(
                Transaction.ticker,
                Transaction.operation,
                Transaction.quantity,
                Transaction.notes,
            ).where(Transaction.portfolio_id == payload.portfolio_id)
        )
    ).all()

    existing_markers: set[str] = set()
    existing_delta_markers: set[str] = set()
    sgi_qty_by_ticker: dict[str, float] = {}
    for raw_ticker, raw_op, raw_qty, note in existing_rows:
        t_key = str(raw_ticker or "").strip().upper()
        if t_key:
            op_val = raw_op.value if isinstance(raw_op, OperationType) else str(raw_op).lower()
            qty_val = float(raw_qty or 0.0)
            if op_val == OperationType.buy.value:
                sgi_qty_by_ticker[t_key] = sgi_qty_by_ticker.get(t_key, 0.0) + qty_val
            elif op_val == OperationType.sell.value:
                sgi_qty_by_ticker[t_key] = sgi_qty_by_ticker.get(t_key, 0.0) - qty_val
        if note and "[OpenFinance:" in note:
            for m in re.findall(r"\[OpenFinance:([^\]]+)\]", note):
                existing_markers.add(m.strip())
        if note and "[OpenFinanceDelta:" in note:
            for m in re.findall(r"\[OpenFinanceDelta:([^\]]+)\]", note):
                existing_delta_markers.add(m.strip())

    imported_count = 0
    skipped_count = 0
    errors: list[dict[str, str]] = []
    earliest_date: Optional[DateType] = None

    for item in payload.items:
        marker_id = item.external_id.strip()
        if not item.import_delta_only and marker_id in existing_markers:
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
        canonical_td = (
            await resolve_treasury_symbol(db, ticker)
            if asset_type == "TESOURO_DIRETO"
            else None
        )
        match_key = (canonical_td or ticker).strip().upper()

        fi_contract: FixedIncomeContractCreate | None = None
        if item.import_delta_only:
            current_sgi_qty = max(0.0, sgi_qty_by_ticker.get(match_key, 0.0))
            delta_qty = round(item.quantity - current_sgi_qty, 6)
            if delta_qty <= 0.0001 or item.quantity <= 0:
                skipped_count += 1
                continue
            tx_date = DateType.today()
            delta_key = f"{marker_id}:{tx_date.isoformat()}:{delta_qty}"
            if delta_key in existing_delta_markers:
                skipped_count += 1
                continue
            quantity = delta_qty
            unit_basis = item.balance if item.balance > 0 else item.amount
            price = round(unit_basis / item.quantity, 6) if unit_basis > 0 else 0.0
            notes = (
                f"Aporte adicional via Open Finance (+{delta_qty:g}) "
                f"[OpenFinanceDelta:{delta_key}]"
            )
        else:
            used_principal = item.amount > 0
            total_value = item.amount if used_principal else item.balance
            if asset_type == "RENDA_FIXA":
                quantity = 1.0
                price = round(total_value, 2)
                fi_contract = _build_fixed_income_contract(
                    name=item.name,
                    subtype=item.subtype,
                    institution=item.institution,
                    rate=item.rate,
                    rate_type=item.rate_type,
                    due_date=item.due_date,
                )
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

            tx_date = (
                _parse_iso_date(item.issue_date) if used_principal else None
            ) or DateType.today()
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

        if quantity <= 0 or price <= 0:
            errors.append(
                {
                    "name": item.name,
                    "detail": "Posição com saldo/quantidade zerados não pode ser importada.",
                }
            )
            continue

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
            fixed_income_contract=fi_contract,
        )

        try:
            await create_transaction_record(
                db,
                portfolio_id=payload.portfolio_id,
                access=access,
                payload=tx_create,
            )
            if item.import_delta_only:
                existing_delta_markers.add(cast(str, f"{marker_id}:{tx_date.isoformat()}:{quantity}"))
            else:
                existing_markers.add(marker_id)
            sgi_qty_by_ticker[match_key] = sgi_qty_by_ticker.get(match_key, 0.0) + quantity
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
