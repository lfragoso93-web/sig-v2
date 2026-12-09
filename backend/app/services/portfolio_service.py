import inspect
import logging
from datetime import date as DateType
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.asset_display_names import format_asset_display_name
from app.core.asset_types import normalize_b3_equity_ticker
from app.core.cache import cache_delete, cache_get, cache_set
from app.core.log_safety import sanitize_log_value
from app.models.asset import Asset, AssetType
from app.models.portfolio import Portfolio
from app.models.transaction import OperationType, Transaction
from app.schemas.portfolio import PortfolioCreate, PortfolioUpdate
from app.services.audit_log_service import AuditLogService
from app.services.canonical_dividend_aggregation_service import (
    aggregate_received_entitlements,
    load_received_entitlements_by_ticker,
)
from app.services.canonical_dividend_entitlement_reader import (
    load_portfolio_dividend_entitlements,
)
from app.services.class_target_service import get_targets_map
from app.services.corporate_action_multi_asset_timeline import (
    expand_component_bonus_movements,
    expand_incorporation_movements,
)
from app.services.corporate_action_position_reader import (
    load_global_corporate_actions_by_ticker,
)
from app.services.portfolio_corporate_fraction_settlement_service import (
    apply_portfolio_corporate_fraction_settlements,
)
from app.services.fixed_income_valuation_service import (
    RENDA_FIXA_TYPE,
    IncompleteBenchmarkCoverageError,
    get_fixed_income_principal_totals,
    get_fixed_income_principal_valuations,
    get_fixed_income_totals_with_coverage_fallback,
    get_fixed_income_valuations_with_coverage_fallback,
    valuation_to_position_payload,
)
from app.services.fx_rate_reader import (
    load_latest_usd_brl_rate,
    load_usd_brl_rate_at_or_before,
    load_usd_brl_rates_for_dates,
)
from app.services.persisted_current_price_query_service import (
    get_persisted_current_prices,
)
from app.services.persisted_price_query_service import (
    get_persisted_prices_at_date_batch,
)
from app.services.position_timeline_projection import (
    PositionMovement,
    PositionMovementKind,
    project_position_timeline,
)
from app.services.treasury_catalog_service import resolve_treasury_symbol

logger = logging.getLogger(__name__)

_CACHE_TTL = 120
_CACHE_PREFIX = "portfolio:v2"


async def get_usd_brl_today(db: AsyncSession) -> float:
    persisted = await load_latest_usd_brl_rate(db)
    if persisted is None:
        raise RuntimeError("cotação USD-BRL persistida indisponível")
    return float(persisted.rate)


async def get_usd_brl_batch(db: AsyncSession, dates: list[str]) -> dict[str, float]:
    parsed_dates: list[DateType] = []
    for value in dates:
        try:
            parsed_dates.append(DateType.fromisoformat(value))
        except ValueError:
            continue

    persisted = await load_usd_brl_rates_for_dates(db, parsed_dates)
    result: dict[str, float] = {}
    for requested in parsed_dates:
        row = persisted.get(requested)
        if row is None:
            raise RuntimeError(
                f"cobertura USD-BRL persistida indisponível em ou antes de {requested.isoformat()}"
            )
        result[requested.isoformat()] = float(row.rate)
    return result


def portfolio_cache_key(portfolio_id: int, suffix: str) -> str:
    return f"{_CACHE_PREFIX}:{portfolio_id}:{suffix}"


def _cache_key(portfolio_id: int, suffix: str) -> str:
    return portfolio_cache_key(portfolio_id, suffix)


async def _invalidate_legacy_summary_cache(portfolio_id: int) -> None:
    await cache_delete(_cache_key(portfolio_id, "legacy_summary"))


async def invalidate_portfolio_cache(portfolio_id: int) -> None:
    await cache_delete(_cache_key(portfolio_id, "summary"))
    await cache_delete(_cache_key(portfolio_id, "positions"))
    await _invalidate_legacy_summary_cache(portfolio_id)


_TYPE_LABEL: dict[str, str] = {
    "ACAO": "Ações",
    "FII": "FIIs",
    "ETF_NACIONAL": "ETFs Nacionais",
    "ETF_INTERNACIONAL": "ETFs Internacionais",
    "STOCK": "Stocks",
    "BDR": "BDRs",
    "CRIPTO": "Criptomoedas",
    "RENDA_FIXA": "Renda Fixa",
    "TESOURO_DIRETO": "Tesouro Direto",
    "OUTRO": "Outros",
}

_TYPE_COLOR: dict[str, str] = {
    "ACAO": "#6366f1",
    "FII": "#10b981",
    "ETF_NACIONAL": "#f59e0b",
    "ETF_INTERNACIONAL": "#3b82f6",
    "STOCK": "#ec4899",
    "BDR": "#8b5cf6",
    "CRIPTO": "#14b8a6",
    "RENDA_FIXA": "#f97316",
    "TESOURO_DIRETO": "#06b6d4",
    "OUTRO": "#6b7280",
}

_MARKET_PRICE_TYPES = {
    "ACAO", "FII", "ETF_NACIONAL", "ETF_INTERNACIONAL",
    "STOCK", "BDR", "CRIPTO", "TESOURO_DIRETO",
}

_USD_ASSET_TYPES = {"STOCK", "ETF_INTERNACIONAL"}

_TYPE_ALIASES: dict[str, str] = {
    "ACAO_NACIONAL": "ACAO",
    "ACOES": "ACAO",
    "ETF_INT": "ETF_INTERNACIONAL",
    "ETF": "ETF_NACIONAL",
    "TESOURO": "TESOURO_DIRETO",
    "STOCKS": "STOCK",
    "CRIPTOMOEDA": "CRIPTO",
}


def normalize_type(asset_type) -> str:
    if asset_type is None:
        return ""
    key = str(asset_type).upper().strip()
    return _TYPE_ALIASES.get(key, key)


def _asset_type_str(value) -> str:
    raw = value.value if hasattr(value, "value") else str(value or "").upper()
    return normalize_type(raw)


def _is_buy(op) -> bool:
    if isinstance(op, OperationType):
        return op == OperationType.buy
    return str(op).lower() in ("buy", "compra")


def _is_sell(op) -> bool:
    if isinstance(op, OperationType):
        return op == OperationType.sell
    return str(op).lower() in ("sell", "venda")


def _is_fixed_income_type(asset_type) -> bool:
    return normalize_type(asset_type) == RENDA_FIXA_TYPE


async def calc_raw_positions(
    db: AsyncSession,
    portfolio_id: int,
    transactions: list[Transaction] | None = None,
) -> list[dict]:
    if transactions is None:
        result = await db.execute(
            select(Transaction)
            .where(Transaction.portfolio_id == portfolio_id)
            .order_by(Transaction.date, Transaction.id)
        )
        transactions = list(result.scalars().all())
    if not transactions:
        return []

    usd_dates_needed: list[str] = []
    for tx in transactions:
        asset_type = _asset_type_str(tx.asset_type)
        is_usd = (
            (getattr(tx, "currency", "BRL") or "BRL").upper() == "USD"
            or asset_type in _USD_ASSET_TYPES
        )
        has_saved_rate = (
            getattr(tx, "fx_rate", None) is not None
            and float(getattr(tx, "fx_rate", 0) or 0) > 0
        )
        if is_usd and not has_saved_rate and tx.date:
            usd_dates_needed.append(tx.date.isoformat())

    fx_map: dict[str, float] = {}
    if usd_dates_needed:
        fx_map = await get_usd_brl_batch(db, usd_dates_needed)

    tickers = sorted({
        normalize_b3_equity_ticker(str(tx.ticker).strip().upper(), _asset_type_str(tx.asset_type))
        for tx in transactions
    })
    actions_by_ticker = await load_global_corporate_actions_by_ticker(db, tickers)
    actions_by_ticker = await apply_portfolio_corporate_fraction_settlements(
        db,
        portfolio_id=portfolio_id,
        actions_by_ticker=actions_by_ticker,
    )

    movements_by_ticker: dict[str, list[PositionMovement]] = {}
    metadata_by_ticker: dict[str, dict] = {}
    for tx in transactions:
        asset_type = _asset_type_str(tx.asset_type)
        ticker = normalize_b3_equity_ticker(str(tx.ticker).strip().upper(), asset_type)
        is_usd = (
            (getattr(tx, "currency", "BRL") or "BRL").upper() == "USD"
            or asset_type in _USD_ASSET_TYPES
        )

        fx_rate = Decimal(1)
        saved_rate = getattr(tx, "fx_rate", None)
        if is_usd:
            if saved_rate is not None and Decimal(str(saved_rate or 0)) > 0:
                fx_rate = Decimal(str(saved_rate))
            elif tx.date:
                fx_rate = Decimal(str(fx_map[tx.date.isoformat()]))

        quantity = Decimal(str(tx.quantity or 0))
        price = Decimal(str(tx.price or 0))
        fees = Decimal(str(tx.fees or 0))
        movement_kind = (
            PositionMovementKind.BUY if _is_buy(tx.operation) else PositionMovementKind.SELL
        )
        movements_by_ticker.setdefault(ticker, []).append(
            PositionMovement(
                movement_date=tx.date,
                kind=movement_kind,
                quantity=quantity,
                unit_price=price * fx_rate,
                fees=fees * fx_rate,
                total_cost_original_currency=(
                    quantity * price + fees
                    if is_usd and movement_kind == PositionMovementKind.BUY
                    else Decimal(0)
                ),
            )
        )
        metadata_by_ticker.setdefault(
            ticker,
            {"asset_type": asset_type, "is_usd": is_usd},
        )

    if any(
        getattr(action, "incorporation_spec", None) is not None
        for actions in actions_by_ticker.values()
        for action in actions
    ):
        incorp_meta = {
            ticker: (meta["asset_type"], meta["is_usd"])
            for ticker, meta in metadata_by_ticker.items()
        }
        expand_incorporation_movements(
            movements_by_ticker=movements_by_ticker,
            metadata_by_ticker=incorp_meta,
            actions_by_ticker=actions_by_ticker,
            target_date=DateType.max,
        )
        for ticker, (inc_type, inc_is_usd) in incorp_meta.items():
            metadata_by_ticker.setdefault(
                ticker,
                {"asset_type": inc_type, "is_usd": inc_is_usd},
            )

    if any(
        getattr(action, "component_bonus", None) is not None
        for actions in actions_by_ticker.values()
        for action in actions
    ):
        component_meta = {
            ticker: (meta["asset_type"], meta["is_usd"])
            for ticker, meta in metadata_by_ticker.items()
        }
        expand_component_bonus_movements(
            movements_by_ticker=movements_by_ticker,
            metadata_by_ticker=component_meta,
            actions_by_ticker=actions_by_ticker,
            target_date=DateType.max,
        )
        for ticker, (comp_type, comp_is_usd) in component_meta.items():
            metadata_by_ticker.setdefault(
                ticker,
                {"asset_type": comp_type, "is_usd": comp_is_usd},
            )

    positions: list[dict] = []
    for ticker in sorted(movements_by_ticker):
        ticker_actions = tuple(
            action
            for action in actions_by_ticker.get(ticker, ())
            if getattr(action, "component_bonus", None) is None
            and getattr(action, "incorporation_spec", None) is None
        )
        projection = project_position_timeline(
            movements=movements_by_ticker[ticker],
            actions=ticker_actions,
        )
        if projection.quantity <= Decimal("0.000000001"):
            continue

        metadata = metadata_by_ticker[ticker]
        asset_type = metadata["asset_type"]
        avg_usd = projection.average_price_original_currency
        positions.append({
            "ticker": ticker,
            "asset_type": asset_type,
            "asset_label": format_asset_display_name(
                None,
                ticker,
                asset_type,
                fallback_label=_TYPE_LABEL.get(
                    asset_type,
                    asset_type.replace("_", " ").title(),
                ),
            ),
            "quantity": float(projection.quantity),
            "avg_price": round(float(projection.average_price), 8),
            "avg_price_usd": round(float(avg_usd), 8) if avg_usd is not None else None,
            "total_invested": round(float(projection.total_cost), 8),
            "is_usd": metadata["is_usd"],
        })

    return positions


def enrich_with_prices(
    positions: list[dict],
    prices: dict[str, float],
    fx_today: float = 1.0,
) -> list[dict]:
    enriched = []
    for p in positions:
        ticker = p["ticker"]
        asset_type = normalize_type(p.get("asset_type", ""))
        is_usd = p.get("is_usd", False)
        price_raw = prices.get(ticker)
        item = dict(p)

        if price_raw is not None:
            price_brl = price_raw * fx_today if is_usd else price_raw
            qty = p["quantity"]
            invested = p["total_invested"]
            cur_val = qty * price_brl
            result_abs = cur_val - invested
            result_pct = (result_abs / invested * 100) if invested else 0.0
            item["current_price"] = round(price_brl, 4)
            item["current_price_usd"] = round(price_raw, 4) if is_usd else None
            item["current_value"] = round(cur_val, 2)
            item["result_abs"] = round(result_abs, 2)
            item["result_pct"] = round(result_pct, 4)
        else:
            item["current_price"] = None
            item["current_price_usd"] = None
            item["current_value"] = round(p["total_invested"], 2) if asset_type not in _MARKET_PRICE_TYPES else None
            item["result_abs"] = None
            item["result_pct"] = None
        enriched.append(item)
    return enriched


async def _fetch_prices_batch(db: AsyncSession, positions_raw: list[dict]) -> dict[str, float]:
    if not positions_raw:
        return {}
    by_type: dict[str, list[str]] = {}
    treasury_alias_to_raw: dict[str, list[str]] = {}
    for p in positions_raw:
        at = normalize_type(p.get("asset_type"))
        if _is_fixed_income_type(at):
            continue
        raw_ticker = str(p["ticker"]).strip().upper()
        if at == "TESOURO_DIRETO" and isinstance(db, AsyncSession):
            resolved = await resolve_treasury_symbol(db, raw_ticker)
            lookup_ticker = resolved.strip().upper() if resolved else raw_ticker
            treasury_alias_to_raw.setdefault(lookup_ticker, []).append(raw_ticker)
            by_type.setdefault(at, []).append(lookup_ticker)
        else:
            by_type.setdefault(at or "", []).append(raw_ticker)

    prices: dict[str, float] = {}
    for at, tickers in by_type.items():
        if not tickers:
            continue
        type_arg = at if at else None
        fetched = await get_persisted_current_prices(db, tickers, asset_type=type_arg)
        # Fallback sem asset_type somente para tickers não encontrados (ex: aliases legados)
        missing = [t for t in tickers if t not in fetched]
        if missing and type_arg is not None:
            fallback = await get_persisted_current_prices(db, missing)
            fetched.update(fallback)
        for ticker_key, price_val in fetched.items():
            prices[ticker_key] = price_val
            if at == "TESOURO_DIRETO":
                for raw_t in treasury_alias_to_raw.get(ticker_key, ()):
                    prices[raw_t] = price_val
    return prices


_US_STOCK_LOGO_ALIAS: dict[str, str] = {
    "NVDA": "NVDC34",
    "AMZN": "AMZO34",
    "GOOGL": "GOGL34",
    "GOOG": "GOGL34",
    "DIS": "DISB34",
    "KO": "COCA34",
    "MELI": "MELI34",
    "JNJ": "JNJB34",
    "PG": "PGCO34",
    "V": "VISA34",
    "MA": "MSCD34",
    "JPM": "JPMC34",
    "WMT": "WALM34",
    "HD": "HOME34",
    "MCD": "MCDC34",
    "INTC": "ITLC34",
    "AMD": "A1MD34",
    "BABA": "BABA34",
    "NIKE": "NIKE34",
    "NKE": "NIKE34",
    "SBUX": "SBUB34",
    "PYPL": "PYPL34",
    "ADBE": "ADBE34",
    "QCOM": "QCOM34",
    "AVGO": "AVGO34",
    "PFIZ": "PFIZ34",
    "PFE": "PFIZ34",
    "ABBV": "ABBV34",
    "UNH": "UNHH34",
    "CVX": "CHVX34",
    "XOM": "EXXO34",
    "BAC": "BOAC34",
    "WFC": "WFCO34",
    "GS": "GSGI34",
    "ORCL": "ORCL34",
    "CSCO": "CSCO34",
    "IBM": "IBMB34",
    "AIRB": "AIRB34",
    "ABNB": "AIRB34",
    "UBER": "U1BE34",
}

_COMPANY_ASSET_TYPES = {
    "ACAO",
    "ACAO_NACIONAL",
    "ACOES",
    "BDR",
    "FII",
    "ETF",
    "ETF_NACIONAL",
    "ETF_INTERNACIONAL",
    "STOCK",
    "STOCKS",
}


def _derive_company_logo_url(ticker: str, asset_type: str | None = None) -> str | None:
    raw_ticker = str(ticker or "").strip().upper()
    if not raw_ticker:
        return None
    raw_type = str(getattr(asset_type, "value", asset_type) or "").strip().upper()

    # Tesouro Direto, Renda Fixa e Cripto usam exclusivamente seus icones vetoriais
    if raw_type in {"TESOURO_DIRETO", "TESOURO", "RENDA_FIXA", "CRIPTO", "CRIPTOMOEDA"}:
        return None

    if raw_type in {"STOCK", "STOCKS"} or raw_ticker in _US_STOCK_LOGO_ALIAS:
        alias = _US_STOCK_LOGO_ALIAS.get(raw_ticker, raw_ticker)
        return f"https://icons.brapi.dev/icons/{alias}.svg"

    if raw_type in _COMPANY_ASSET_TYPES or any(
        raw_ticker.endswith(s) for s in ("3", "4", "5", "6", "11", "34", "35")
    ):
        return f"https://icons.brapi.dev/icons/{raw_ticker}.svg"

    return None


async def _fetch_asset_metadata_batch(
    db: AsyncSession, tickers: list[str]
) -> tuple[dict[str, str | None], dict[tuple[str, str], str | None]]:
    if not tickers:
        return {}, {}
    candidate_tickers = sorted({t for item in tickers for t in (item, item.lower(), item.upper()) if t})
    result = await db.execute(
        select(Asset.ticker, Asset.logo_url, Asset.asset_type, Asset.name).where(
            Asset.ticker.in_(candidate_tickers)
        )
    )
    all_fn = getattr(result, "all", None)
    if all_fn is None or inspect.iscoroutinefunction(all_fn):
        return {}, {}
    rows = all_fn()
    if not isinstance(rows, (list, tuple)):
        return {}, {}

    db_assets: dict[str, tuple[str | None, str | None, bool]] = {}
    names: dict[tuple[str, str], str | None] = {}
    for row in rows:
        ticker_key = str(row.ticker).upper()
        raw_logo = row.logo_url
        is_placeholder = bool(
            raw_logo and raw_logo.rstrip("/").upper().endswith(("/BRAPI.SVG", "/BRAPI.PNG"))
        )
        if is_placeholder:
            raw_logo = None
        db_assets[ticker_key] = (
            raw_logo,
            str(getattr(row.asset_type, "value", row.asset_type) or ""),
            is_placeholder,
        )
        if getattr(row, "ticker", None):
            names[(
                str(row.ticker).strip().upper(),
                normalize_type(getattr(row, "asset_type", None)),
            )] = str(row.name) if row.name is not None else None

    logos: dict[str, str | None] = {}
    for t in tickers:
        clean_t = str(t).upper().strip()
        persisted_logo, asset_type, is_placeholder = db_assets.get(clean_t, (None, None, False))
        if persisted_logo:
            logos[t] = persisted_logo
        elif is_placeholder:
            logos[t] = None
        else:
            logos[t] = _derive_company_logo_url(clean_t, asset_type)

    return logos, names


async def _fetch_logos_batch(db: AsyncSession, tickers: list[str]) -> dict[str, str | None]:
    logos, _ = await _fetch_asset_metadata_batch(db, tickers)
    return logos


async def _fetch_asset_names_batch(
    db: AsyncSession, tickers: list[str]
) -> dict[tuple[str, str], str | None]:
    _, names = await _fetch_asset_metadata_batch(db, tickers)
    return names


def build_group_performance_metrics(
    current_value: float,
    total_invested: float,
    previous_value: float | None,
    proventos_grupo: float = 0.0,
) -> dict:
    capital_result = current_value - total_invested
    daily_variation_value = None
    daily_variation_pct = None
    if previous_value is not None and previous_value > 0:
        daily_variation_value = current_value - previous_value
        daily_variation_pct = daily_variation_value / previous_value * 100

    rentabilidade_pct = None
    if total_invested > 0:
        rentabilidade_pct = (capital_result + proventos_grupo) / total_invested * 100

    return {
        "daily_variation_value": (
            round(daily_variation_value, 2)
            if daily_variation_value is not None
            else None
        ),
        "daily_variation_pct": (
            round(daily_variation_pct, 4)
            if daily_variation_pct is not None
            else None
        ),
        "rentabilidade_pct": (
            round(rentabilidade_pct, 4)
            if rentabilidade_pct is not None
            else None
        ),
    }


def _asset_type_enum(asset_type: str | None) -> AssetType:
    try:
        return AssetType(normalize_type(asset_type))
    except (ValueError, KeyError):
        return AssetType.ACAO


async def _fetch_previous_prices_batch(
    db: AsyncSession,
    positions: list[dict],
) -> tuple[dict[str, float], str]:
    previous_date = (DateType.today() - timedelta(days=1)).isoformat()
    tickers_with_types = [
        (p["ticker"], _asset_type_enum(p.get("asset_type")))
        for p in positions
        if p.get("current_price") is not None
        and normalize_type(p.get("asset_type")) in _MARKET_PRICE_TYPES
    ]
    if not tickers_with_types:
        return {}, previous_date
    return (
        await get_persisted_prices_at_date_batch(
            db,
            tickers_with_types,
            previous_date,
        ),
        previous_date,
    )


async def sum_dividends(db: AsyncSession, portfolio_id: int, cutoff: DateType | None = None) -> float:
    entitlements = await load_portfolio_dividend_entitlements(db, portfolio_id)
    return float(
        aggregate_received_entitlements(
            entitlements,
            cutoff=cutoff,
            as_of=datetime.now(timezone.utc).date(),
        )
    )


async def sum_dividends_for_tickers(
    db: AsyncSession,
    portfolio_id: int,
    tickers: list[str],
) -> float:
    if not tickers:
        return 0.0
    totals = await load_received_entitlements_by_ticker(
        db,
        portfolio_id,
        tickers,
        as_of=datetime.now(timezone.utc).date(),
    )
    return float(sum(totals.values()))


async def sum_dividends_by_ticker(
    db: AsyncSession,
    portfolio_id: int,
    tickers: list[str],
) -> dict[str, float]:
    if not tickers:
        return {}
    return await load_received_entitlements_by_ticker(
        db,
        portfolio_id,
        tickers,
        as_of=datetime.now(timezone.utc).date(),
    )


async def list_portfolios(db: AsyncSession, user_id: int) -> list[Portfolio]:
    result = await db.execute(
        select(Portfolio).where(Portfolio.user_id == user_id).order_by(Portfolio.created_at)
    )
    return list(result.scalars().all())


async def create_portfolio(db: AsyncSession, user_id: int, data: PortfolioCreate) -> Portfolio:
    portfolio = Portfolio(user_id=user_id, name=data.name, description=getattr(data, "description", None))
    db.add(portfolio)
    await db.flush()

    await AuditLogService.log_action(
        db=db,
        user_id=user_id,
        action="CREATE",
        resource_type="Portfolio",
        resource_id=portfolio.id,
        portfolio_id=portfolio.id,
        new_values={"name": data.name, "description": getattr(data, "description", None)},
    )

    await db.commit()
    await db.refresh(portfolio)
    return portfolio


async def get_portfolio(db: AsyncSession, portfolio_id: int, user_id: int) -> Portfolio:
    result = await db.execute(
        select(Portfolio).where(Portfolio.id == portfolio_id, Portfolio.user_id == user_id)
    )
    portfolio = result.scalar_one_or_none()
    if not portfolio:
        raise HTTPException(status_code=404, detail="Carteira nao encontrada")
    return portfolio


async def update_portfolio(db: AsyncSession, portfolio_id: int, user_id: int, data: PortfolioUpdate) -> Portfolio:
    portfolio = await get_portfolio(db, portfolio_id, user_id)

    old_values = {"name": portfolio.name, "description": portfolio.description}

    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(portfolio, field, value)

    new_values = {"name": portfolio.name, "description": portfolio.description}

    await AuditLogService.log_action(
        db=db,
        user_id=user_id,
        action="UPDATE",
        resource_type="Portfolio",
        resource_id=portfolio_id,
        portfolio_id=portfolio_id,
        old_values=old_values,
        new_values=new_values,
    )

    await db.commit()
    await db.refresh(portfolio)
    await invalidate_portfolio_cache(portfolio_id)
    return portfolio


async def _non_fixed_income_enriched(
    db: AsyncSession,
    portfolio_id: int,
    transactions: list[Transaction] | None = None,
) -> list[dict]:
    positions_raw = await calc_raw_positions(db, portfolio_id, transactions=transactions)
    positions_raw = [p for p in positions_raw if not _is_fixed_income_type(p.get("asset_type"))]
    fx_today = await get_usd_brl_today(db)
    prices = await _fetch_prices_batch(db, positions_raw)
    return enrich_with_prices(positions_raw, prices, fx_today=fx_today)


async def get_portfolio_summary(db: AsyncSession, portfolio_id: int, user_id: int) -> dict:
    await get_portfolio(db, portfolio_id, user_id)
    cache_key = _cache_key(portfolio_id, "legacy_summary")
    cached = await cache_get(cache_key)
    if cached:
        return cached

    enriched = await _non_fixed_income_enriched(db, portfolio_id)
    try:
        rf_totals, _fixed_income_effective_date = (
            await get_fixed_income_totals_with_coverage_fallback(db, portfolio_id)
        )
    except IncompleteBenchmarkCoverageError as exc:
        logger.warning(
            "[legacy_summary_fixed_income_unavailable] portfolio=%s reason=%s",
            sanitize_log_value(portfolio_id),
            sanitize_log_value(exc),
        )
        rf_totals = await get_fixed_income_principal_totals(db, portfolio_id)

    non_rf_invested = sum(p["total_invested"] for p in enriched)
    non_rf_current = sum(
        (e["current_value"] if e["current_value"] is not None else e["total_invested"])
        for e in enriched
    )

    total_invested = non_rf_invested + float(rf_totals["invested_amount"])
    current_value = non_rf_current + float(rf_totals["current_value"])

    tickers_without_price = [
        e["ticker"] for e in enriched
        if e.get("current_price") is None and e["asset_type"] in _MARKET_PRICE_TYPES
    ]
    has_partial_prices = len(tickers_without_price) > 0

    cutoff_12m = (datetime.now(timezone.utc) - timedelta(days=365)).date()
    dividendos_12m = await sum_dividends(db, portfolio_id, cutoff=cutoff_12m)
    total_proventos = await sum_dividends(db, portfolio_id)

    tickers_em_carteira = [p["ticker"] for p in enriched]
    proventos_em_carteira = await sum_dividends_for_tickers(db, portfolio_id, tickers_em_carteira)

    total_gain = current_value - total_invested
    total_gain_pct = (total_gain / total_invested * 100) if total_invested else 0.0
    lucro_total = total_gain + proventos_em_carteira
    rentabilidade_total_pct = (lucro_total / total_invested * 100) if total_invested else 0.0

    fx_today = await get_usd_brl_today(db)
    result = {
        "total_invested": round(total_invested, 2),
        "current_value": round(current_value, 2),
        "total_gain": round(total_gain, 2),
        "total_gain_pct": round(total_gain_pct, 4),
        "total_patrimonio": round(current_value, 2),
        "total_investido": round(total_invested, 2),
        "lucro_total": round(lucro_total, 2),
        "variacao_valor": round(total_gain, 2),
        "variacao_percentual": round(total_gain_pct, 4),
        "rentabilidade_total": round(rentabilidade_total_pct, 4),
        "dividendos_recebidos_12m": round(dividendos_12m, 2),
        "total_proventos": round(total_proventos, 2),
        "proventos_em_carteira": round(proventos_em_carteira, 2),
        "ganho_capital": round(total_gain, 2),
        "has_partial_prices": has_partial_prices,
        "assets_without_price": tickers_without_price,
        "usd_brl_rate": round(fx_today, 4),
    }

    await cache_set(cache_key, result, ttl=_CACHE_TTL)
    return result


async def get_portfolio_positions(db: AsyncSession, portfolio_id: int, user_id: int) -> list[dict]:
    await get_portfolio(db, portfolio_id, user_id)
    cache_key = _cache_key(portfolio_id, "positions")
    cached = await cache_get(cache_key)
    if cached:
        return cached

    enriched = await _non_fixed_income_enriched(db, portfolio_id)
    targets_map = await get_targets_map(db, portfolio_id)
    previous_prices, previous_reference_date = await _fetch_previous_prices_batch(db, enriched)

    tickers = [e["ticker"] for e in enriched]
    logos, asset_names = await _fetch_asset_metadata_batch(db, tickers)
    dividends_by_ticker = await sum_dividends_by_ticker(db, portfolio_id, tickers)

    try:
        valuations, _fixed_income_effective_date = (
            await get_fixed_income_valuations_with_coverage_fallback(db, portfolio_id)
        )
    except IncompleteBenchmarkCoverageError as exc:
        logger.warning(
            "[positions_fixed_income_unavailable] portfolio=%s reason=%s",
            sanitize_log_value(portfolio_id),
            sanitize_log_value(exc),
        )
        valuations = await get_fixed_income_principal_valuations(db, portfolio_id)
    rf_positions = [valuation_to_position_payload(v, idx + 1) for idx, v in enumerate(valuations)]

    total_current = sum(
        (e["current_value"] if e["current_value"] is not None else e["total_invested"])
        for e in enriched
    ) + sum(p["current_value"] for p in rf_positions)

    groups: dict[str, dict] = {}
    for idx, e in enumerate(enriched):
        at = e["asset_type"] or "OUTRO"
        label = _TYPE_LABEL.get(at, at.replace("_", " ").title())
        val_for_alloc = e["current_value"] if e["current_value"] is not None else e["total_invested"]
        alloc = (val_for_alloc / total_current * 100) if total_current else 0
        is_usd = e.get("is_usd", False)

        if at not in groups:
            groups[at] = {
                "label": label,
                "count": 0,
                "total_value": 0.0,
                "total_invested": 0.0,
                "positions": [],
            }

        ticker_key = str(e["ticker"]).strip().upper()
        persisted_name = asset_names.get((ticker_key, normalize_type(at)))
        if persisted_name is None:
            persisted_name = asset_names.get(e["ticker"])  # type: ignore[arg-type]
        asset_display_name = format_asset_display_name(
            persisted_name or e.get("asset_label"),
            e["ticker"],
            at,
            fallback_label=label,
        )
        groups[at]["count"] += 1
        groups[at]["total_value"] += val_for_alloc
        groups[at]["total_invested"] += e["total_invested"]
        groups[at]["positions"].append({
            "id": idx + 1,
            "ticker": e["ticker"],
            "asset_type": at,
            "asset_label": asset_display_name,
            "quantity": round(e["quantity"], 8),
            "average_price": (
                round(e["avg_price_usd"], 4)
                if (is_usd and e.get("avg_price_usd") is not None)
                else round(e["avg_price"], 4)
            ),
            "average_price_brl": round(e["avg_price"], 4),
            "average_price_usd": e.get("avg_price_usd"),
            "current_price": (
                e["current_price_usd"]
                if (is_usd and e.get("current_price_usd") is not None)
                else e["current_price"]
            ),
            "current_price_brl": e["current_price"],
            "current_price_usd": e.get("current_price_usd"),
            "current_value": e["current_value"],
            "invested_value": round(e["total_invested"], 2),
            "variation_value": e["result_abs"],
            "variation_percent": e["result_pct"],
            "allocation_pct": round(alloc, 4),
            "logo_url": logos.get(e["ticker"]),
            "is_usd": is_usd,
            "currency": "USD" if is_usd else "BRL",
            "proventos": round(float(dividends_by_ticker.get(e["ticker"], 0.0)), 2),
        })

    if rf_positions:
        rf_total_value = sum(p["current_value"] for p in rf_positions)
        rf_total_invested = sum(p["invested_value"] for p in rf_positions)
        for p in rf_positions:
            p["allocation_pct"] = round((p["current_value"] / total_current * 100), 4) if total_current else 0
        groups[RENDA_FIXA_TYPE] = {
            "label": _TYPE_LABEL.get(RENDA_FIXA_TYPE, "Renda Fixa"),
            "count": len(rf_positions),
            "total_value": rf_total_value,
            "total_invested": rf_total_invested,
            "positions": rf_positions,
        }

    target_by_type = {normalize_type(k): float(v) for k, v in targets_map.items()}
    has_usd_positions = any(e.get("is_usd", False) for e in enriched)
    previous_fx_rate = 1.0
    if has_usd_positions:
        try:
            prev_dt = DateType.fromisoformat(previous_reference_date)
            prev_fx = await load_usd_brl_rate_at_or_before(db, prev_dt)
            if prev_fx is not None and prev_fx.rate > 0:
                previous_fx_rate = float(prev_fx.rate)
            else:
                previous_fx_rate = await get_usd_brl_today(db)
        except Exception:
            previous_fx_rate = await get_usd_brl_today(db)

    result = []
    for at, g in sorted(groups.items()):
        target_pct = target_by_type.get(normalize_type(at))
        current_pct = (g["total_value"] / total_current * 100) if total_current else 0
        previous_group_value = 0.0
        comparable_current_value = 0.0
        previous_has_value = False
        for position in g["positions"]:
            ticker = position["ticker"]
            previous_price = previous_prices.get(ticker)
            if previous_price is None:
                continue
            pos_current = position.get("current_value")
            if pos_current is None:
                continue
            previous_has_value = True
            prev_price_brl = (
                float(previous_price) * previous_fx_rate
                if position.get("is_usd")
                else float(previous_price)
            )
            previous_group_value += prev_price_brl * float(position.get("quantity") or 0)
            comparable_current_value += float(pos_current)

        proventos_grupo = 0.0
        if at != RENDA_FIXA_TYPE:
            group_tickers = [position["ticker"] for position in g["positions"]]
            proventos_grupo = sum(float(dividends_by_ticker.get(ticker, 0.0)) for ticker in group_tickers)

        metrics = build_group_performance_metrics(
            current_value=comparable_current_value if previous_has_value else g["total_value"],
            total_invested=g["total_invested"],
            previous_value=previous_group_value if previous_has_value else None,
            proventos_grupo=proventos_grupo,
        )
        # rentabilidade_pct do grupo deve usar o patrimônio total do grupo (não apenas a parcela comparável)
        if g["total_invested"] > 0:
            group_cap = g["total_value"] - g["total_invested"]
            metrics["rentabilidade_pct"] = round(
                (group_cap + proventos_grupo) / g["total_invested"] * 100,
                4,
            )
        result.append({
            "asset_type": at,
            "label": g["label"],
            "color": _TYPE_COLOR.get(at, "#6b7280"),
            "count": g["count"],
            "total_value": round(g["total_value"], 2),
            "total_invested": round(g["total_invested"], 2),
            "current_pct": round(current_pct, 4),
            "target_pct": target_pct,
            "deviation_pct": round(current_pct - target_pct, 4) if target_pct is not None else None,
            "proventos": round(proventos_grupo, 2),
            "previous_reference_date": previous_reference_date if previous_has_value else None,
            **metrics,
            "positions": g["positions"],
        })

    await cache_set(cache_key, result, ttl=_CACHE_TTL)
    return result


async def get_asset_distribution(db: AsyncSession, portfolio_id: int, user_id: int) -> list[dict]:
    groups = await get_portfolio_positions(db, portfolio_id, user_id)
    return [
        {
            "asset_type": group["asset_type"],
            "label": group["label"],
            "value": group["total_value"],
            "percentage": group["current_pct"],
            "target_percentage": group.get("target_pct"),
            "deviation_percentage": group.get("deviation_pct"),
            "color": group.get("color"),
        }
        for group in groups
    ]
