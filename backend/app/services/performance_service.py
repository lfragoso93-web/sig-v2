"""
performance_service.py

Monta a visao de rentabilidade por ativo para um portfolio.

Os totais consolidados sao obtidos de portfolio_summary_service, garantindo a
mesma fonte de verdade usada por Resumo e Patrimonio. A lista detalhada de
posicoes permanece neste servico por compatibilidade com o endpoint legado.

Este servico nao mantem cache proprio: o resumo canonico ja possui cache curto e
invalidacao centralizada. Evitar uma segunda camada impede totais divergentes
apos novos lancamentos.
"""

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset import Asset
from app.services.fx_rate_reader import load_latest_usd_brl_rate
from app.services.persisted_current_price_query_service import (
    get_persisted_current_prices,
)
from app.services.portfolio_service import calc_raw_positions
from app.services.portfolio_summary_service import get_canonical_portfolio_summary

logger = logging.getLogger(__name__)


async def get_portfolio_performance(
    db: AsyncSession,
    portfolio_id: int,
    user_id: int,
) -> dict:
    """Retorna posicoes legadas com totais vindos do resumo canonico."""
    positions = await calc_raw_positions(db, portfolio_id)
    priced_tickers = [
        str(position["ticker"]).strip().upper()
        for position in positions
        if float(position.get("quantity") or 0) > 0
    ]
    current_prices = await get_persisted_current_prices(db, priced_tickers)

    has_usd = any(bool(position.get("is_usd")) for position in positions)
    fx_today = 1.0
    if has_usd:
        persisted_fx = await load_latest_usd_brl_rate(db)
        if persisted_fx is not None and persisted_fx.rate > 0:
            fx_today = float(persisted_fx.rate)

    asset_names: dict[str, str] = {}
    if priced_tickers:
        asset_stmt = select(Asset.ticker, Asset.name).where(Asset.ticker.in_(priced_tickers))
        asset_rows = (await db.execute(asset_stmt)).all()
        asset_names = {
            str(row.ticker).strip().upper(): str(row.name)
            for row in asset_rows
            if row.name is not None
        }

    items = []
    for position in positions:
        ticker = str(position["ticker"]).upper()
        quantity = float(position.get("quantity") or 0)
        if quantity <= 0:
            continue

        asset_type = position.get("asset_type")
        asset_type_str = (
            asset_type if isinstance(asset_type, str) else str(asset_type.value)
        )
        invested = float(position.get("total_invested") or 0)
        raw_price = current_prices.get(ticker)
        is_usd = bool(position.get("is_usd"))
        current_price = (
            raw_price * fx_today
            if (raw_price is not None and is_usd)
            else raw_price
        )

        if current_price is not None:
            current_value = quantity * current_price
        else:
            average_price = invested / quantity if quantity else 0
            current_value = quantity * average_price
            logger.warning(
                "[performance] cotacao indisponivel para %s, usando preco medio",
                ticker,
            )

        gain = current_value - invested
        gain_pct = gain / invested * 100 if invested else 0.0

        items.append(
            {
                "ticker": ticker,
                "name": asset_names.get(ticker, ticker),
                "asset_type": asset_type_str,
                "quantity": round(quantity, 8),
                "invested": round(invested, 2),
                "current_price": (
                    round(current_price, 4) if current_price is not None else None
                ),
                "has_current_price": current_price is not None,
                "current_value": round(current_value, 2),
                "gain": round(gain, 2),
                "gain_pct": round(gain_pct, 4),
            }
        )

    summary = await get_canonical_portfolio_summary(
        db,
        portfolio_id,
        user_id,
    )

    return {
        "total_invested": summary.get("total_investido", summary.get("total_invested", 0.0)),
        "total_current_value": summary.get("total_patrimonio", summary.get("current_value", 0.0)),
        "total_gain": summary.get("variacao_valor", summary.get("total_gain", 0.0)),
        "total_gain_pct": summary.get("variacao_percentual", summary.get("total_gain_pct", 0.0)),
        "positions": items,
    }
