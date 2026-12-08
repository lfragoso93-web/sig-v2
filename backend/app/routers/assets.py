import math
import re
from datetime import date as date_type
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.asset_display_names import format_asset_display_name
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.limiter import limiter
from app.models.asset import Asset, AssetType
from app.models.asset_price import AssetPrice
from app.models.asset_dividend import AssetDividend
from app.models.corporate_event import CorporateEvent
from app.models.user import User
from app.schemas.asset import AssetCreate, AssetResponse
from app.services import csv_import_service
from app.services.asset_catalog_query_service import (
    format_friendly_treasury_title,
    list_treasury_from_catalog,
    suggest_assets_from_catalog,
)
from app.services.asset_service import get_or_create_asset, search_assets
from app.services.persisted_current_price_query_service import (
    get_persisted_current_prices,
)
from app.services.persisted_price_query_service import (
    get_persisted_price_history,
    get_persisted_prices_at_date_batch,
)
from app.services.treasury_quote_query_service import load_treasury_rate_at_or_before

_SAFE_TICKER_RE = re.compile(r"^[A-Za-z0-9^.-]{1,32}\Z")
_SAFE_MACRO_RE = re.compile(r"^[A-Za-z0-9_.-]{1,32}\Z")

router = APIRouter()

_CRYPTO_NAME_TO_TICKER: dict[str, str] = {
    "BITCOIN": "BTC",
    "ETHEREUM": "ETH",
    "CARDANO": "ADA",
    "SOLANA": "SOL",
    "RIPPLE": "XRP",
    "DOGECOIN": "DOGE",
    "POLKADOT": "DOT",
    "LITECOIN": "LTC",
    "CHAINLINK": "LINK",
    "UNISWAP": "UNI",
    "AVALANCHE": "AVAX",
    "POLYGON": "MATIC",
    "BINANCECOIN": "BNB",
    "TETHER": "USDT",
    "USDCOIN": "USDC",
    "STELLAR": "XLM",
    "TRON": "TRX",
    "MONERO": "XMR",
    "COSMOS": "ATOM",
    "ALGORAND": "ALGO",
}


class TickerQuoteResponse(BaseModel):
    ticker: str
    name: Optional[str] = None
    price: Optional[float] = None
    currency: str = "BRL"
    asset_type: Optional[str] = None
    source: str = "asset_prices"
    price_date: Optional[str] = None


class TreasuryItem(BaseModel):
    name: str
    ticker: str
    slug: Optional[str] = None
    indexer: str
    rate: Optional[float] = None
    maturity_date: Optional[str] = None
    price: Optional[float] = None


class TreasuryPriceResponse(BaseModel):
    slug: str
    price: Optional[float]
    price_date: str
    source: str = "asset_prices"
    rate: Optional[float] = None


class TickerSuggestion(BaseModel):
    ticker: str
    name: str
    type: Optional[str] = None


class AssetListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ticker: str
    name: Optional[str] = None
    asset_type: str
    last_price: Optional[float] = None
    last_price_updated_at: Optional[str] = None


class AssetListResponse(BaseModel):
    items: list[AssetListItem]
    total: int
    page: int
    page_size: int
    pages: int


class PricePoint(BaseModel):
    date: str
    price: float


class AssetDetailResponse(BaseModel):
    id: int
    ticker: str
    name: Optional[str] = None
    asset_type: str
    last_price: Optional[float] = None
    last_price_updated_at: Optional[str] = None
    current_price: Optional[float] = None
    price_history: list[PricePoint] = []


class AssetComparisonRequest(BaseModel):
    asset_ids: list[int]


class AssetQuestionRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=500)


class AssetComparisonItem(BaseModel):
    id: int
    ticker: str
    name: Optional[str] = None
    asset_type: str
    currency: str
    last_price: Optional[float] = None
    last_price_updated_at: Optional[str] = None
    enrichment: dict


def _treasury_indexer(value: str) -> str:
    upper = value.upper()
    if "SELIC" in upper:
        return "SELIC"
    if "IPCA" in upper or "RENDA" in upper or "EDUCA" in upper:
        return "IPCA+"
    if "IGP" in upper:
        return "IGP-M"
    return "Prefixado"


def _treasury_maturity_from_ticker(ticker: str) -> Optional[str]:
    raw = (ticker or "").strip()
    if not raw:
        return None

    slash_match = re.search(r"\b(\d{1,2})/(\d{1,2})/(20\d{2})\b", raw)
    if slash_match:
        day, month, year = slash_match.groups()
        try:
            return date_type(int(year), int(month), int(day)).isoformat()
        except ValueError:
            return None

    iso_match = re.search(r"\b(20\d{2})-(\d{2})-(\d{2})\b", raw)
    if iso_match:
        year, month, day = iso_match.groups()
        try:
            return date_type(int(year), int(month), int(day)).isoformat()
        except ValueError:
            return None

    digits_match = re.search(r"(\d{2})(\d{2})(20\d{2})$", raw)
    if digits_match:
        day, month, year = digits_match.groups()
        try:
            return date_type(int(year), int(month), int(day)).isoformat()
        except ValueError:
            return None

    lower = raw.lower()
    if "renda" in lower:
        year_match = re.search(r"\b(20\d{2})\b", raw) or re.search(r"(20\d{2})", raw)
        if year_match:
            year = int(year_match.group(1))
            if year >= 2030 and year % 5 == 0:
                return date_type(year + 19, 12, 15).isoformat()
            if year >= 2049 and year % 5 == 4:
                return date_type(year, 12, 15).isoformat()
            return date_type(year + 19, 12, 15).isoformat()

    if "educa" in lower:
        year_match = re.search(r"\b(20\d{2})\b", raw) or re.search(r"(20\d{2})", raw)
        if year_match:
            year = int(year_match.group(1))
            if 2026 <= year <= 2043:
                return date_type(year + 4, 12, 15).isoformat()
            if 2043 < year <= 2055:
                return date_type(year, 12, 15).isoformat()
            return date_type(year + 4, 12, 15).isoformat()

    if "selic" in lower:
        year_match = re.search(r"\b(20\d{2})\b", raw) or re.search(r"(20\d{2})", raw)
        if year_match:
            year = int(year_match.group(1))
            return date_type(year, 3, 1).isoformat()

    if "prefixado" in lower:
        year_match = re.search(r"\b(20\d{2})\b", raw) or re.search(r"(20\d{2})", raw)
        if year_match:
            year = int(year_match.group(1))
            return date_type(year, 1, 1).isoformat()

    if "ipca" in lower:
        year_match = re.search(r"\b(20\d{2})\b", raw) or re.search(r"(20\d{2})", raw)
        if year_match:
            year = int(year_match.group(1))
            return date_type(year, 8, 15).isoformat()

    if "igpm" in lower or "igp-m" in lower:
        year_match = re.search(r"\b(20\d{2})\b", raw) or re.search(r"(20\d{2})", raw)
        if year_match:
            year = int(year_match.group(1))
            return date_type(year, 1, 1).isoformat()

    return None


def _crypto_candidate(ticker: str) -> str:
    normalized = ticker.strip().upper()
    return _CRYPTO_NAME_TO_TICKER.get(normalized, normalized)


async def _find_catalog_asset(
    db: AsyncSession,
    ticker: str,
    asset_type: Optional[str] = None,
) -> Optional[Asset]:
    from app.core.asset_types import normalize_b3_equity_ticker
    normalized = ticker.strip().upper()
    normalized_type = asset_type.strip().upper() if asset_type and asset_type.strip() else None
    candidates = {normalized}
    if normalized_type is None or normalized_type == AssetType.CRIPTO.value:
        candidates.add(_crypto_candidate(normalized))
    if normalized_type is None or normalized_type in {
        "ACAO",
        "FII",
        "ETF_NACIONAL",
        "BDR",
    }:
        candidates.add(normalize_b3_equity_ticker(normalized))
    candidates_lower = [c.lower() for c in candidates]
    stmt = select(Asset).where(func.lower(Asset.ticker).in_(candidates_lower))
    if normalized_type:
        stmt = stmt.where(Asset.asset_type == normalized_type)
    stmt = stmt.order_by(
        case((func.lower(Asset.ticker) == normalized.lower(), 0), else_=1),
        Asset.id,
    ).limit(1)
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


@router.get("/", response_model=AssetListResponse)
async def list_assets(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    asset_type: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
):
    stmt = select(Asset)
    if asset_type:
        stmt = stmt.where(Asset.asset_type == asset_type.upper())
    if q and q.strip():
        q_like = f"%{q.strip().upper()}%"
        stmt = stmt.where(
            or_(
                func.upper(Asset.ticker).like(q_like),
                func.upper(func.coalesce(Asset.name, "")).like(q_like),
            )
        )

    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    stmt = stmt.order_by(Asset.ticker).offset((page - 1) * page_size).limit(page_size)
    assets = (await db.execute(stmt)).scalars().all()
    return AssetListResponse(
        items=[
            AssetListItem(
                id=asset.id,
                ticker=asset.ticker,
                name=format_asset_display_name(asset.name, asset.ticker, str(asset.asset_type)),
                asset_type=str(asset.asset_type),
                last_price=float(asset.last_price) if asset.last_price else None,
                last_price_updated_at=(
                    asset.last_price_updated_at.isoformat()
                    if asset.last_price_updated_at
                    else None
                ),
            )
            for asset in assets
        ],
        total=total,
        page=page,
        page_size=page_size,
        pages=math.ceil(total / page_size) if total else 0,
    )


@router.get("/{ticker}/detail", response_model=AssetDetailResponse)
async def get_asset_detail(
    ticker: str,
    days: int = Query(90, ge=7, le=1825),
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
    asset_type: Optional[str] = Query(None),
):
    asset = await _find_catalog_asset(db, ticker, asset_type)
    if asset is None:
        raise HTTPException(status_code=404, detail=f"Ativo '{ticker.upper()}' nao encontrado no banco.")

    resolved_asset_type = AssetType(str(asset.asset_type))
    current_prices = await get_persisted_current_prices(db, [asset.ticker], asset_type=resolved_asset_type)
    current_price = current_prices.get(str(asset.ticker).strip().upper())
    history = await get_persisted_price_history(
        db,
        asset.ticker,
        days=days,
        asset_type=resolved_asset_type,
    )
    return AssetDetailResponse(
        id=asset.id,
        ticker=asset.ticker,
        name=format_asset_display_name(asset.name, asset.ticker, resolved_asset_type.value),
        asset_type=resolved_asset_type.value,
        last_price=float(asset.last_price) if asset.last_price else None,
        last_price_updated_at=(
            asset.last_price_updated_at.isoformat() if asset.last_price_updated_at else None
        ),
        current_price=current_price,
        price_history=[PricePoint(**point) for point in history],
    )


@router.get("/search", response_model=list[AssetResponse])
async def search_assets_endpoint(
    q: str = Query("", min_length=1),
    asset_type: Optional[AssetType] = Query(None),
    limit: int = Query(20, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
):
    return await search_assets(db, q, asset_type, limit)


@router.post("/comparison", response_model=list[AssetComparisonItem])
async def compare_assets(
    payload: AssetComparisonRequest,
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
):
    """Compara até 6 ativos do catálogo usando apenas fundamentos em cache."""
    if not 2 <= len(payload.asset_ids) <= 6:
        raise HTTPException(status_code=422, detail="Selecione de 2 a 6 ativos distintos")
    if len(set(payload.asset_ids)) != len(payload.asset_ids):
        raise HTTPException(status_code=422, detail="A lista contém ativos repetidos")

    result = await db.execute(select(Asset).where(Asset.id.in_(payload.asset_ids)))
    assets_by_id = {asset.id: asset for asset in result.scalars().all()}
    if len(assets_by_id) != len(payload.asset_ids):
        raise HTTPException(status_code=404, detail="Um ou mais ativos não estão no catálogo")

    from app.services.asset_enrichment_service import asset_enrichment_service

    comparisons: list[AssetComparisonItem] = []
    for asset_id in payload.asset_ids:
        asset = assets_by_id[asset_id]
        enrichment = await asset_enrichment_service.get_cached_asset_enrichment(
            asset.ticker, asset.asset_type
        )
        comparisons.append(AssetComparisonItem(
            id=asset.id,
            ticker=asset.ticker,
            name=format_asset_display_name(asset.name, asset.ticker, str(asset.asset_type)),
            asset_type=asset.asset_type,
            currency=asset.currency,
            last_price=float(asset.last_price) if asset.last_price is not None else None,
            last_price_updated_at=asset.last_price_updated_at.isoformat() if asset.last_price_updated_at else None,
            enrichment=enrichment,
        ))
    return comparisons


@router.post("/comparison/ai-analysis")
@limiter.limit("20/minute")
async def compare_assets_ai_analysis(
    request: Request,
    payload: AssetComparisonRequest,
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
):
    """Gera análise comparativa fundamentada por IA entre 2 e 6 ativos do catálogo (DB-first + cache)."""
    if not 2 <= len(payload.asset_ids) <= 6:
        raise HTTPException(status_code=422, detail="Selecione de 2 a 6 ativos distintos")
    if len(set(payload.asset_ids)) != len(payload.asset_ids):
        raise HTTPException(status_code=422, detail="A lista contém ativos repetidos")

    result = await db.execute(select(Asset).where(Asset.id.in_(payload.asset_ids)))
    assets_by_id = {asset.id: asset for asset in result.scalars().all()}
    if len(assets_by_id) != len(payload.asset_ids):
        raise HTTPException(status_code=404, detail="Um ou mais ativos não estão no catálogo")

    # Batch load de preços (últimos 400 dias) e proventos persistidos (sem N+1)
    cutoff_ts = datetime.now(timezone.utc) - timedelta(days=400)
    price_rows = (
        await db.execute(
            select(AssetPrice)
            .where(
                AssetPrice.asset_id.in_(payload.asset_ids),
                AssetPrice.timestamp >= cutoff_ts,
            )
            .order_by(AssetPrice.asset_id.asc(), AssetPrice.timestamp.desc())
        )
    ).scalars().all()
    prices_by_asset: dict[int, list[dict[str, Any]]] = {aid: [] for aid in payload.asset_ids}
    seen_days: dict[int, set[str]] = {aid: set() for aid in payload.asset_ids}
    for prow in price_rows:
        day_key = (
            prow.timestamp.date().isoformat()
            if hasattr(prow.timestamp, "date")
            else str(prow.timestamp)[:10]
        )
        if day_key in seen_days[prow.asset_id]:
            continue
        seen_days[prow.asset_id].add(day_key)
        prices_by_asset[prow.asset_id].append({
            "timestamp": day_key,
            "close": float(prow.close),
        })
    for aid in prices_by_asset:
        prices_by_asset[aid].sort(key=lambda x: x["timestamp"])

    div_cutoff = (datetime.now(timezone.utc) - timedelta(days=400)).date()
    div_rows = (
        await db.execute(
            select(AssetDividend)
            .where(
                AssetDividend.asset_id.in_(payload.asset_ids),
                func.coalesce(AssetDividend.payment_date, AssetDividend.ex_date) >= div_cutoff,
            )
            .order_by(AssetDividend.asset_id.asc(), AssetDividend.ex_date.desc())
        )
    ).scalars().all()
    divs_by_asset: dict[int, list[dict[str, Any]]] = {aid: [] for aid in payload.asset_ids}
    for drow in div_rows:
        divs_by_asset[drow.asset_id].append({
            "ex_date": drow.ex_date.isoformat(),
            "payment_date": drow.payment_date.isoformat() if drow.payment_date else None,
            "type": drow.dividend_type.value if hasattr(drow.dividend_type, "value") else str(drow.dividend_type),
            "value_per_unit": float(drow.value_per_unit),
        })

    from app.services.asset_ai_analysis_service import asset_ai_analysis_service
    from app.services.asset_enrichment_service import asset_enrichment_service
    from app.services.asset_reports_and_news_service import asset_reports_and_news_service

    bundle: list[dict[str, Any]] = []
    for aid in payload.asset_ids:
        asset = assets_by_id[aid]
        enrichment = await asset_enrichment_service.get_cached_asset_enrichment(
            asset.ticker, asset.asset_type
        )
        rep_news = await asset_reports_and_news_service.get_cached_reports_and_news(
            asset.ticker,
            asset_type=asset.asset_type,
            asset_name=asset.name,
            enrichment=enrichment,
        )
        asset_divs = divs_by_asset[aid]
        if not asset_divs and isinstance(enrichment.get("dividend_history"), list):
            for item in enrichment["dividend_history"][:100]:
                if isinstance(item, dict) and item.get("value") is not None:
                    asset_divs.append({
                        "ex_date": item.get("ex_date") or item.get("record_date") or item.get("payment_date") or "",
                        "payment_date": item.get("payment_date"),
                        "type": str(item.get("type") or "PROVENTO"),
                        "value_per_unit": float(item.get("value") or 0.0),
                    })
        bundle.append({
            "asset": {
                "id": asset.id,
                "ticker": asset.ticker,
                "name": format_asset_display_name(asset.name, asset.ticker, str(asset.asset_type)),
                "asset_type": asset.asset_type,
                "currency": asset.currency,
                "sector": asset.sector,
                "last_price": float(asset.last_price) if asset.last_price is not None else None,
                "last_price_updated_at": asset.last_price_updated_at.isoformat() if asset.last_price_updated_at else None,
            },
            "enrichment": enrichment,
            "price_history": prices_by_asset[aid][-400:],
            "dividends": asset_divs,
            "reports": rep_news.get("reports") or [],
            "latest_report_excerpt": rep_news.get("latest_report_excerpt"),
            "news": rep_news.get("news") or [],
        })

    return await asset_ai_analysis_service.compare_assets_with_ai(items=bundle, db=db)


@router.get("/analysis/{identifier}")
async def get_asset_analysis(
    identifier: str,
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
):
    """Read-only asset research view backed by catalog, persisted history and cache.

    Accepts an integer asset_id (e.g. '7') or a ticker symbol (e.g. 'PETR4').
    """
    clean_identifier = str(identifier).strip()
    if clean_identifier.isdigit():
        asset = await db.get(Asset, int(clean_identifier))
    else:
        stmt = (
            select(Asset)
            .where(func.lower(Asset.ticker) == clean_identifier.lower())
            .order_by(Asset.id.asc())
        )
        result = await db.execute(stmt)
        asset = result.scalars().first()

    if asset is None:
        raise HTTPException(status_code=404, detail="Ativo não encontrado no catálogo")

    prices = (
        await db.execute(
            select(AssetPrice)
            .where(AssetPrice.asset_id == asset.id)
            .order_by(AssetPrice.timestamp.desc())
            .limit(400)
        )
    ).scalars().all()
    dividends = (
        await db.execute(
            select(AssetDividend)
            .where(AssetDividend.asset_id == asset.id)
            .order_by(AssetDividend.ex_date.desc(), AssetDividend.id.desc())
            .limit(100)
        )
    ).scalars().all()
    events = (
        await db.execute(
            select(CorporateEvent)
            .where(
                CorporateEvent.asset_id == asset.id,
                CorporateEvent.portfolio_id.is_(None),
            )
            .order_by(CorporateEvent.effective_date.desc().nullslast(), CorporateEvent.id.desc())
            .limit(100)
        )
    ).scalars().all()
    from app.services.asset_enrichment_service import asset_enrichment_service
    from app.services.asset_reports_and_news_service import asset_reports_and_news_service
    from app.services.asset_ai_analysis_service import asset_ai_analysis_service

    enrichment = await asset_enrichment_service.get_cached_asset_enrichment(
        asset.ticker, asset.asset_type
    )

    # Deduplica histórico de preços para manter apenas 1 fechamento diário (YYYY-MM-DD)
    daily_prices_by_date: dict[str, Any] = {}
    for row in prices:
        day_key = (
            row.timestamp.date().isoformat()
            if hasattr(row.timestamp, "date")
            else str(row.timestamp)[:10]
        )
        # Como `prices` está ordenado por `timestamp DESC`, o primeiro registro de cada dia é o fechamento do dia
        if day_key not in daily_prices_by_date:
            daily_prices_by_date[day_key] = row

    sorted_days = sorted(daily_prices_by_date.keys())[-365:]
    price_history_payload = [
        {
            "timestamp": day_key,
            "open": float(daily_prices_by_date[day_key].open) if daily_prices_by_date[day_key].open is not None else None,
            "high": float(daily_prices_by_date[day_key].high) if daily_prices_by_date[day_key].high is not None else None,
            "low": float(daily_prices_by_date[day_key].low) if daily_prices_by_date[day_key].low is not None else None,
            "close": float(daily_prices_by_date[day_key].close),
            "volume": float(daily_prices_by_date[day_key].volume) if daily_prices_by_date[day_key].volume is not None else None,
            "source": daily_prices_by_date[day_key].source,
        }
        for day_key in sorted_days
    ]

    dividends_payload = [
        {
            "record_date": row.record_date.isoformat() if row.record_date else None,
            "ex_date": row.ex_date.isoformat(),
            "payment_date": row.payment_date.isoformat() if row.payment_date else None,
            "type": row.dividend_type.value if hasattr(row.dividend_type, "value") else str(row.dividend_type),
            "value_per_unit": float(row.value_per_unit),
            "source": row.source,
            "remarks": row.remarks,
        }
        for row in dividends
    ]
    if not dividends_payload and isinstance(enrichment.get("dividend_history"), list):
        for item in enrichment["dividend_history"][:100]:
            if isinstance(item, dict) and item.get("value") is not None:
                dividends_payload.append({
                    "record_date": item.get("record_date"),
                    "ex_date": item.get("ex_date") or item.get("record_date") or item.get("payment_date") or "",
                    "payment_date": item.get("payment_date"),
                    "type": str(item.get("type") or "PROVENTO"),
                    "value_per_unit": float(item.get("value") or 0.0),
                    "source": "brapi",
                    "remarks": None,
                })

    reports_and_news = await asset_reports_and_news_service.get_cached_reports_and_news(
        asset.ticker,
        asset_type=asset.asset_type,
        asset_name=asset.name,
        enrichment=enrichment,
    )
    reports_list = reports_and_news.get("reports") or []
    news_list = reports_and_news.get("news") or []
    latest_report_excerpt = reports_and_news.get("latest_report_excerpt")

    asset_dict = {
        "id": asset.id,
        "ticker": asset.ticker,
        "name": format_asset_display_name(asset.name, asset.ticker, str(asset.asset_type)),
        "asset_type": asset.asset_type,
        "currency": asset.currency,
        "sector": asset.sector,
        "sub_sector": asset.sub_sector,
        "isin_code": asset.isin_code,
        "provider": asset.provider,
        "provider_status": asset.provider_status,
        "provider_last_sync_at": asset.provider_last_sync_at.isoformat() if asset.provider_last_sync_at else None,
        "last_price": float(asset.last_price) if asset.last_price is not None else None,
        "last_price_updated_at": asset.last_price_updated_at.isoformat() if asset.last_price_updated_at else None,
    }

    ai_analysis = await asset_ai_analysis_service.analyze_asset(
        asset=asset_dict,
        enrichment=enrichment,
        price_history=price_history_payload,
        dividends=dividends_payload,
        reports=reports_list,
        latest_report_excerpt=latest_report_excerpt,
        news=news_list,
        db=db,
    )

    return {
        "asset": asset_dict,
        "enrichment": enrichment,
        "price_history": price_history_payload,
        "dividends": dividends_payload,
        "corporate_events": [
            {
                "event_type": row.event_type,
                "status": row.status,
                "reconciliation_status": row.reconciliation_status,
                "requires_review": row.requires_review,
                "effective_date": row.effective_date.isoformat() if row.effective_date else None,
                "announcement_date": row.announcement_date.isoformat() if row.announcement_date else None,
                "description": row.description,
                "source_provider": row.source_provider,
            }
            for row in events
        ],
        "reports": reports_list,
        "news": news_list,
        "reports_news_refresh_pending": bool(reports_and_news.get("refresh_pending", False)),
        "ai_analysis": ai_analysis,
    }


@router.post("/analysis/{identifier}/ask")
@limiter.limit("20/minute")
async def ask_asset_ai_question(
    request: Request,
    identifier: str,
    payload: AssetQuestionRequest,
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
):
    """Responde uma pergunta do usuário sobre o ativo usando dados persistidos, cache e relatórios."""
    clean_identifier = str(identifier).strip()
    if clean_identifier.isdigit():
        asset = await db.get(Asset, int(clean_identifier))
    else:
        stmt = (
            select(Asset)
            .where(func.lower(Asset.ticker) == clean_identifier.lower())
            .order_by(Asset.id.asc())
        )
        asset = (await db.execute(stmt)).scalars().first()

    if asset is None:
        raise HTTPException(status_code=404, detail="Ativo não encontrado no catálogo")

    prices = (
        await db.execute(
            select(AssetPrice)
            .where(AssetPrice.asset_id == asset.id)
            .order_by(AssetPrice.timestamp.desc())
            .limit(400)
        )
    ).scalars().all()
    dividends = (
        await db.execute(
            select(AssetDividend)
            .where(AssetDividend.asset_id == asset.id)
            .order_by(AssetDividend.ex_date.desc(), AssetDividend.id.desc())
            .limit(100)
        )
    ).scalars().all()

    daily_prices_by_date: dict[str, Any] = {}
    for row in prices:
        day_key = (
            row.timestamp.date().isoformat()
            if hasattr(row.timestamp, "date")
            else str(row.timestamp)[:10]
        )
        if day_key not in daily_prices_by_date:
            daily_prices_by_date[day_key] = row

    price_history_payload = [
        {"timestamp": day_key, "close": float(daily_prices_by_date[day_key].close)}
        for day_key in sorted(daily_prices_by_date.keys())[-365:]
    ]
    dividends_payload = [
        {
            "ex_date": row.ex_date.isoformat(),
            "payment_date": row.payment_date.isoformat() if row.payment_date else None,
            "type": row.dividend_type.value if hasattr(row.dividend_type, "value") else str(row.dividend_type),
            "value_per_unit": float(row.value_per_unit),
        }
        for row in dividends
    ]

    from app.services.asset_ai_analysis_service import asset_ai_analysis_service
    from app.services.asset_enrichment_service import asset_enrichment_service
    from app.services.asset_reports_and_news_service import asset_reports_and_news_service

    enrichment = await asset_enrichment_service.get_cached_asset_enrichment(
        asset.ticker, asset.asset_type
    )
    rep_news = await asset_reports_and_news_service.get_cached_reports_and_news(
        asset.ticker,
        asset_type=asset.asset_type,
        asset_name=asset.name,
        enrichment=enrichment,
    )
    asset_dict = {
        "id": asset.id,
        "ticker": asset.ticker,
        "name": format_asset_display_name(asset.name, asset.ticker, str(asset.asset_type)),
        "asset_type": asset.asset_type,
        "currency": asset.currency,
        "sector": asset.sector,
        "sub_sector": asset.sub_sector,
        "last_price": float(asset.last_price) if asset.last_price is not None else None,
        "last_price_updated_at": asset.last_price_updated_at.isoformat() if asset.last_price_updated_at else None,
    }

    return await asset_ai_analysis_service.answer_asset_question(
        question=payload.question,
        asset=asset_dict,
        enrichment=enrichment,
        price_history=price_history_payload,
        dividends=dividends_payload,
        reports=rep_news.get("reports") or [],
        latest_report_excerpt=rep_news.get("latest_report_excerpt"),
        news=rep_news.get("news") or [],
        db=db,
    )


@router.post("/", response_model=AssetResponse)
async def upsert_asset(
    data: AssetCreate,
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
):
    return await get_or_create_asset(db, data)


@router.get("/suggest", response_model=list[TickerSuggestion])
async def suggest_tickers(
    q: str = Query("", min_length=2),
    limit: int = Query(10, ge=1, le=20),
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
    asset_type: Optional[str] = Query(None),
):
    items = await suggest_assets_from_catalog(
        db,
        q,
        limit=limit,
        asset_type=asset_type,
    )
    return [
        TickerSuggestion(ticker=item.ticker, name=item.name, type=item.asset_type)
        for item in items
    ]


@router.get("/tesouro/search", response_model=list[TreasuryItem])
async def search_treasury(
    q: str = Query("", min_length=0),
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
):
    items = await list_treasury_from_catalog(db, q)
    return [
        TreasuryItem(
            name=format_friendly_treasury_title(item.name, item.ticker),
            ticker=item.ticker,
            slug=item.ticker,
            indexer=_treasury_indexer(item.name),
            maturity_date=(
                _treasury_maturity_from_ticker(item.ticker)
                or _treasury_maturity_from_ticker(item.name)
            ),
        )
        for item in items
    ]


@router.get("/tesouro/price", response_model=TreasuryPriceResponse)
async def get_treasury_price(
    slug: str = Query(...),
    date: str = Query(...),
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
):
    asset = await _find_catalog_asset(db, slug, AssetType.TESOURO_DIRETO.value)
    if asset is None:
        raise HTTPException(status_code=404, detail=f"Titulo '{slug}' nao encontrado no catalogo.")

    today = datetime.now(timezone.utc).date().isoformat()
    normalized_ticker = str(asset.ticker).strip().upper()
    if date == today:
        price = (await get_persisted_current_prices(db, [normalized_ticker])).get(
            normalized_ticker
        )
        source = "assets.last_price"
    else:
        price = (
            await get_persisted_prices_at_date_batch(
                db,
                [(normalized_ticker, AssetType.TESOURO_DIRETO)],
                date,
            )
        ).get(normalized_ticker)
        source = "asset_prices"

    requested_date = date_type.fromisoformat(date)
    rate, rate_date = await load_treasury_rate_at_or_before(
        db,
        asset_id=int(asset.id),
        ticker=normalized_ticker,
        target_date=requested_date,
    )
    if rate_date and rate_date != date:
        date = rate_date

    return TreasuryPriceResponse(slug=slug, price=price, price_date=date, source=source, rate=rate)


@router.get("/quote/{ticker}", response_model=TickerQuoteResponse)
async def get_ticker_quote(
    ticker: str,
    date: Optional[str] = Query(None),
    asset_type: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
):
    asset = await _find_catalog_asset(db, ticker, asset_type)
    if asset is None:
        raise HTTPException(
            status_code=404,
            detail=f"Ticker '{ticker.upper()}' nao encontrado no catalogo persistido.",
        )

    normalized_type = AssetType(str(asset.asset_type))
    normalized_ticker = str(asset.ticker).strip().upper()
    today = datetime.now(timezone.utc).date().isoformat()
    requested_date = date or today

    if requested_date != today:
        price = (
            await get_persisted_prices_at_date_batch(
                db,
                [(normalized_ticker, normalized_type)],
                requested_date,
            )
        ).get(normalized_ticker)
        source = "asset_prices"
    else:
        price = (
            await get_persisted_current_prices(
                db, [normalized_ticker], asset_type=normalized_type
            )
        ).get(normalized_ticker)
        source = "assets.last_price"

    if price is None:
        raise HTTPException(
            status_code=404,
            detail=f"Cotacao persistida nao encontrada para '{asset.ticker}' em {requested_date}.",
        )

    return TickerQuoteResponse(
        ticker=asset.ticker,
        name=asset.name,
        price=float(price),
        currency=str(asset.currency or "BRL"),
        asset_type=normalized_type.value,
        source=source,
        price_date=requested_date,
    )


@router.get("/macro/{indicator}", response_model=list[dict])
async def get_macro_series(
    indicator: str,
    _: User = Depends(get_current_user),
):
    """Retorna serie historica de indicador macroeconomico ou cambio (Issue #130 Bloco 7)."""
    clean_indicator = indicator.strip().upper()
    if not _SAFE_MACRO_RE.fullmatch(clean_indicator):
        raise HTTPException(status_code=400, detail="Indicador macroeconomico invalido")
    from app.services.asset_enrichment_service import asset_enrichment_service
    points = await asset_enrichment_service.get_macro_series(clean_indicator)
    return [
        {"indicator": p.name, "date": p.point_date.isoformat(), "value": p.value}
        for p in points
    ]


@router.get("/{ticker}/enrichment", response_model=dict)
async def get_asset_enrichment(
    ticker: str,
    asset_type: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """Retorna dados fundamentalistas/operacionais enriquecidos e status de cobertura (Issue #130)."""
    clean_ticker = ticker.strip().upper()
    if not _SAFE_TICKER_RE.fullmatch(clean_ticker):
        raise HTTPException(status_code=400, detail="Ticker invalido")
    from app.services.asset_enrichment_service import asset_enrichment_service
    return await asset_enrichment_service.get_asset_enrichment(clean_ticker, asset_type=asset_type, db=db)


@router.get("/csv-template", tags=["csv-import"])
async def get_csv_template():
    csv_content = csv_import_service.generate_csv_template()
    return Response(
        content=csv_content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="portfolio_import_template.csv"'},
    )
