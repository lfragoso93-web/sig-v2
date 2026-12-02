"""Leitura canônica de Bens e Direitos do IRPF em uma data de corte."""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction
from app.schemas.irpf import BemDireito
from app.services.fixed_income_valuation_service import (
    _load_contracts_map,
    _open_applications_from_transactions,
)
from app.services.historical_position_projection_reader import (
    load_open_positions_as_of,
)
from app.services.portfolio_service import normalize_type
from app.services.treasury_catalog_query_service import (
    get_persisted_treasury_commercial_names,
)

_RENDA_FIXA_TYPE = "RENDA_FIXA"
_TREASURY_TYPE = "TESOURO_DIRETO"

_CODIGO_IRPF: dict[str, tuple[str, str]] = {
    "ACAO": ("31", "03 - Participacoes Societarias"),
    "FII": ("73", "07 - Fundos"),
    "ETF": ("74", "07 - Fundos"),
    "ETF_INTERNACIONAL": ("74", "07 - Fundos"),
    "STOCK": ("31", "03 - Participacoes Societarias"),
    "BDR": ("35", "03 - Participacoes Societarias"),
    "CRIPTO": ("08", "08 - Criptoativos"),
    "TESOURO_DIRETO": ("45", "04 - Aplicacoes e Investimentos"),
    "RENDA_FIXA": ("45", "04 - Aplicacoes e Investimentos"),
}


def _codigo_irpf(asset_type: str) -> tuple[str, str]:
    return _CODIGO_IRPF.get(asset_type.upper(), ("99", "09 - Outros"))


async def _load_fixed_income_bens(
    db: AsyncSession,
    portfolio_id: int,
    cutoff: date,
) -> list[BemDireito]:
    """Lê posições abertas de Renda Fixa em ``cutoff`` pelo motor FIFO de principal."""

    result = await db.execute(
        select(Transaction)
        .where(
            Transaction.portfolio_id == portfolio_id,
            Transaction.date <= cutoff,
        )
        .order_by(Transaction.date.asc(), Transaction.id.asc())
    )
    rf_txs = [
        tx
        for tx in result.scalars().all()
        if normalize_type(tx.asset_type) == _RENDA_FIXA_TYPE
    ]
    if not rf_txs:
        return []

    contracts_map = await _load_contracts_map(db, rf_txs)
    applications = _open_applications_from_transactions(
        rf_txs,
        cutoff,
        contracts_map=contracts_map,
    )
    totals_by_ticker: dict[str, float] = {}
    for app in applications:
        if app.remaining_principal <= 0:
            continue
        totals_by_ticker[app.key.name] = (
            totals_by_ticker.get(app.key.name, 0.0) + float(app.remaining_principal)
        )

    codigo, grupo = _codigo_irpf(_RENDA_FIXA_TYPE)
    return [
        BemDireito(
            ticker=ticker,
            nome=ticker,
            asset_type=_RENDA_FIXA_TYPE,
            codigo_irpf=codigo,
            grupo_irpf=grupo,
            quantidade=1.0,
            custo_medio=round(total_cost, 2),
            custo_total=round(total_cost, 2),
            moeda="BRL",
        )
        for ticker, total_cost in sorted(totals_by_ticker.items())
        if total_cost > 0
    ]


async def calc_bens_direitos(
    db: AsyncSession,
    portfolio_id: int,
    year: int,
) -> list[BemDireito]:
    """Projeta posições abertas em 31/12 usando leitores canônicos."""

    cutoff = date(year, 12, 31)
    projected = await load_open_positions_as_of(db, portfolio_id, cutoff)
    treasury_symbols = [
        ticker
        for ticker, (_, asset_type, _) in projected.items()
        if normalize_type(asset_type) == _TREASURY_TYPE
    ]
    treasury_names = await get_persisted_treasury_commercial_names(
        db,
        treasury_symbols,
    )
    bens: list[BemDireito] = []
    for ticker, (position, asset_type, is_usd) in projected.items():
        codigo, grupo = _codigo_irpf(asset_type)
        display_name = treasury_names.get(ticker.strip().lower(), ticker)
        bens.append(
            BemDireito(
                ticker=ticker,
                nome=display_name,
                asset_type=asset_type,
                codigo_irpf=codigo,
                grupo_irpf=grupo,
                quantidade=round(float(position.quantity), 6),
                custo_medio=round(float(position.average_price), 2),
                custo_total=round(float(position.total_cost), 2),
                moeda="USD" if is_usd else "BRL",
            )
        )

    bens.extend(await _load_fixed_income_bens(db, portfolio_id, cutoff))
    return sorted(bens, key=lambda item: (item.grupo_irpf, item.ticker))
