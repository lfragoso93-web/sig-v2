"""Endpoints públicos read-only para consulta básica de ativos (sem IA e sem autenticação).

Princípios:
- DB-first: lê exclusivamente tabelas canônicas já persistidas (assets, asset_prices,
  asset_dividends, corporate_events, asset_enrichment). Nunca dispara chamadas externas.
- Sem IA / LLM: entrega apenas dados objetivos para análise própria do visitante.
- Sem metadados internos de provedores.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cache_get, cache_set
from app.core.database import get_db
from app.core.limiter import limiter
from app.models.asset import Asset
from app.models.asset_dividend import AssetDividend
from app.models.asset_price import AssetPrice
from app.models.corporate_event import CorporateEvent

router = APIRouter()

_ALLOWED_PUBLIC_ASSET_TYPES = {
    "ACAO",
    "FII",
    "ETF_NACIONAL",
    "BDR",
    "STOCK",
    "ETF_INTERNACIONAL",
    "CRIPTO",
    "TESOURO_DIRETO",
}


def _asset_type_str(value: object) -> str:
    return str(getattr(value, "value", value) or "").upper()


@router.get("/search")
@limiter.limit("60/minute")
async def public_search_assets(
    request: Request,
    q: str = Query("", max_length=60),
    asset_type: str | None = Query(None, max_length=30),
    limit: int = Query(15, ge=1, le=30),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """Busca pública de ativos no catálogo canônico (sem IA)."""
    q_clean = q.strip()
    type_clean = asset_type.strip().upper() if asset_type else None
    if type_clean and type_clean not in _ALLOWED_PUBLIC_ASSET_TYPES:
        raise HTTPException(status_code=400, detail="Classe de ativo inválida.")

    cache_key = f"sgi:pub:assets:search:{q_clean.lower()}:{type_clean or 'all'}:{limit}"
    cached = await cache_get(cache_key)
    if isinstance(cached, dict) and isinstance(cached.get("items"), list):
        return cached["items"]

    stmt = select(Asset).where(Asset.asset_type.in_(sorted(_ALLOWED_PUBLIC_ASSET_TYPES)))
    if type_clean:
        stmt = stmt.where(Asset.asset_type == type_clean)
    if q_clean:
        pattern = f"%{q_clean}%"
        stmt = stmt.where(
            or_(
                Asset.ticker.ilike(pattern),
                Asset.name.ilike(pattern),
            )
        )
        # Prioriza correspondência exata / prefixo no ticker
        stmt = stmt.order_by(
            func.lower(Asset.ticker) == q_clean.lower(),
            Asset.ticker.ilike(f"{q_clean}%").desc(),
            Asset.ticker.asc(),
        )
    else:
        stmt = stmt.order_by(Asset.ticker.asc())

    result = await db.execute(stmt.limit(limit))
    items = [
        {
            "id": int(a.id),
            "ticker": str(a.ticker).upper(),
            "name": str(a.name or a.ticker),
            "asset_type": _asset_type_str(a.asset_type),
            "sector": getattr(a, "sector", None),
            "currency": str(getattr(a, "currency", "BRL") or "BRL").upper(),
        }
        for a in result.scalars().all()
    ]
    await cache_set(cache_key, {"items": items}, ttl=120)
    return items


@router.get("/{ticker}")
@limiter.limit("60/minute")
async def public_asset_overview(
    request: Request,
    ticker: str,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Visão pública básica de um ativo (preço, gráfico, fundamentos, proventos e eventos; sem IA)."""
    normalized = ticker.strip().upper()
    if not normalized or len(normalized) > 40:
        raise HTTPException(status_code=400, detail="Ticker inválido.")

    cache_key = f"sgi:pub:assets:detail:{normalized}"
    cached = await cache_get(cache_key)
    if isinstance(cached, dict) and cached.get("asset"):
        return cached

    asset_res = await db.execute(
        select(Asset).where(func.upper(func.trim(Asset.ticker)) == normalized).limit(1)
    )
    asset = asset_res.scalar_one_or_none()
    if asset is None:
        raise HTTPException(status_code=404, detail=f"Ativo '{normalized}' não encontrado.")

    # Histórico de preços (últimos 252 dias úteis, deduplicado por data)
    price_res = await db.execute(
        select(AssetPrice.timestamp, AssetPrice.close)
        .where(AssetPrice.asset_id == asset.id, AssetPrice.close.is_not(None))
        .order_by(desc(AssetPrice.timestamp))
        .limit(400)
    )
    by_day: dict[str, float] = {}
    for row in price_res.all():
        if row.timestamp is None or row.close is None:
            continue
        day_iso = row.timestamp.date().isoformat()
        if day_iso not in by_day:
            by_day[day_iso] = float(row.close)
    price_history = [
        {"date": d, "close": by_day[d]}
        for d in sorted(by_day.keys())[-252:]
    ]

    latest_price = price_history[-1]["close"] if price_history else None
    latest_date = price_history[-1]["date"] if price_history else None
    change_1y_pct: float | None = None
    change_30d_pct: float | None = None
    min_52w: float | None = None
    max_52w: float | None = None
    if price_history:
        closes = [p["close"] for p in price_history]
        min_52w = round(min(closes), 2)
        max_52w = round(max(closes), 2)
    if len(price_history) >= 2 and price_history[0]["close"] > 0:
        change_1y_pct = round(
            ((price_history[-1]["close"] - price_history[0]["close"]) / price_history[0]["close"])
            * 100.0,
            2,
        )
    if len(price_history) >= 22 and price_history[-22]["close"] > 0:
        change_30d_pct = round(
            ((price_history[-1]["close"] - price_history[-22]["close"]) / price_history[-22]["close"])
            * 100.0,
            2,
        )

    # Últimos 24 proventos
    div_res = await db.execute(
        select(AssetDividend)
        .where(AssetDividend.asset_id == asset.id)
        .order_by(desc(AssetDividend.ex_date), desc(AssetDividend.payment_date))
        .limit(24)
    )
    div_rows = list(div_res.scalars().all())
    dividends = [
        {
            "ex_date": d.ex_date.isoformat() if d.ex_date else None,
            "payment_date": d.payment_date.isoformat() if d.payment_date else None,
            "amount_per_share": float(d.value_per_unit) if d.value_per_unit is not None else None,
            "dividend_type": str(getattr(d.dividend_type, "value", d.dividend_type) or ""),
        }
        for d in div_rows
    ]

    # Dividend Yield 12 meses estimado direto do banco canônico
    dy_12m_est: float | None = None
    if latest_price and latest_price > 0 and div_rows:
        from datetime import date as _date, timedelta as _timedelta

        cutoff_12m = _date.today() - _timedelta(days=365)
        total_div_12m = sum(
            float(d.value_per_unit)
            for d in div_rows
            if d.value_per_unit is not None
            and (d.payment_date or d.ex_date) is not None
            and (d.payment_date or d.ex_date) >= cutoff_12m
        )
        if total_div_12m > 0:
            dy_12m_est = round((total_div_12m / latest_price) * 100.0, 2)

    # Eventos corporativos confirmados (globais)
    ev_res = await db.execute(
        select(CorporateEvent)
        .where(
            CorporateEvent.portfolio_id.is_(None),
            CorporateEvent.is_canonical.is_(True),
            CorporateEvent.reconciliation_status == "MATCHED",
            or_(
                CorporateEvent.asset_id == asset.id,
                CorporateEvent.destination_asset_id == asset.id,
            ),
        )
        .order_by(desc(CorporateEvent.effective_date), desc(CorporateEvent.id))
        .limit(15)
    )
    corporate_events = [
        {
            "event_type": str(ev.event_type),
            "effective_date": ev.effective_date.isoformat() if ev.effective_date else None,
            "quantity_factor": float(ev.quantity_factor) if ev.quantity_factor is not None else None,
            "description": ev.description,
        }
        for ev in ev_res.scalars().all()
    ]

    # Fundamentos completos (filtrados de metadados internos de provedor)
    fundamentals: dict[str, Any] = {}
    _INTERNAL_KEYS = {
        "provider",
        "source",
        "provider_status",
        "capabilities",
        "coverage_status",
        "updated_at",
        "fetched_at",
        "ticker",
        "symbol",
        "error",
        "status",
    }
    try:
        from app.services.asset_enrichment_service import asset_enrichment_service

        asset_type_val = _asset_type_str(asset.asset_type)
        enrichment = await asset_enrichment_service.get_cached_asset_enrichment(
            asset.ticker, asset_type=asset_type_val
        )
        indicator_buckets = (
            "stock_fundamentals",
            "fii_indicators",
            "etf_indicators",
            "bdr_indicators",
            "crypto_indicators",
            "treasury_indicators",
            "international_profile",
            "dividend_metrics",
        )
        has_cached = isinstance(enrichment, dict) and any(
            isinstance(enrichment.get(b), dict) and enrichment.get(b)
            for b in indicator_buckets
        )
        if not has_cached:
            enrichment = await asset_enrichment_service.get_asset_enrichment(
                asset.ticker, asset_type=asset_type_val, db=db
            )
        if isinstance(enrichment, dict):
            for bucket in indicator_buckets:
                block = enrichment.get(bucket)
                if not isinstance(block, dict):
                    continue
                for key, val in block.items():
                    if key.lower() in _INTERNAL_KEYS or key.startswith("_") or key.startswith("raw_"):
                        continue
                    if val is None or val == "" or isinstance(val, (list, dict)):
                        continue
                    if key not in fundamentals:
                        fundamentals[key] = val
    except Exception:
        pass

    if dy_12m_est is not None and "dy_12m" not in fundamentals and "dividend_yield" not in fundamentals:
        fundamentals["dy_12m"] = dy_12m_est

    payload: dict[str, Any] = {
        "asset": {
            "id": int(asset.id),
            "ticker": str(asset.ticker).upper(),
            "name": str(asset.name or asset.ticker),
            "asset_type": _asset_type_str(asset.asset_type),
            "sector": getattr(asset, "sector", None),
            "currency": str(getattr(asset, "currency", "BRL") or "BRL").upper(),
        },
        "quote": {
            "price": latest_price,
            "date": latest_date,
            "change_1y_pct": change_1y_pct,
            "change_30d_pct": change_30d_pct,
            "min_52w": min_52w,
            "max_52w": max_52w,
            "dy_12m_est": dy_12m_est,
        },
        "fundamentals": fundamentals,
        "price_history": price_history,
        "dividends": dividends,
        "corporate_events": corporate_events,
    }
    await cache_set(cache_key, payload, ttl=300)
    return payload
