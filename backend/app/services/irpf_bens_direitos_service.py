"""Leitura canônica de Bens e Direitos do IRPF em 31/12/(ano-1) e 31/12/(ano).

Usa a tabela vigente da Receita Federal (Grupo + Código de 2 dígitos) e gera
texto pronto de discriminação para preenchimento da declaração de IRPF.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset import Asset
from app.models.transaction import Transaction
from app.schemas.irpf import BemDireito
from app.services.fixed_income_valuation_service import (
    _load_contracts_map,
    _open_applications_from_transactions,
    _resolve_tx_product_key,
)
from app.services.historical_position_projection_reader import (
    load_open_positions_as_of,
)
from app.services.irpf_canonical_capital_gains_service import (
    is_fixed_income_tax_exempt,
)
from app.services.portfolio_service import normalize_type
from app.services.treasury_catalog_query_service import (
    get_persisted_treasury_commercial_names,
)


def _tx_group_key(tx, contract):
    key, _ = _resolve_tx_product_key(tx, contract=contract, default_name="RENDA_FIXA")
    return key


_RENDA_FIXA_TYPE = "RENDA_FIXA"
_TREASURY_TYPE = "TESOURO_DIRETO"
_STABLECOIN_TICKERS = frozenset(
    {"USDT", "USDC", "DAI", "BUSD", "FDUSD", "TUSD", "USDE", "PYUSD", "BRLA"}
)
_BITCOIN_TICKERS = frozenset({"BTC", "BITCOIN", "XBT"})
_EXTERIOR_TYPES = frozenset({"STOCK", "ETF_INTERNACIONAL"})


def _fmt_brl(value: float) -> str:
    return (
        f"R$ {value:,.2f}"
        .replace(",", "X")
        .replace(".", ",")
        .replace("X", ".")
    )


def _fmt_qty(value: float) -> str:
    if abs(value - round(value)) < 1e-6:
        return f"{int(round(value)):,}".replace(",", ".")
    return (
        f"{value:,.6f}".rstrip("0").rstrip(".")
        .replace(",", "X")
        .replace(".", ",")
        .replace("X", ".")
    )


def resolve_rfb_classification(
    asset_type: str,
    *,
    ticker: str = "",
    is_tax_exempt_rf: bool | None = None,
) -> tuple[str, str, str, str, str]:
    """Retorna ``(codigo_grupo, grupo_irpf, codigo_irpf, descricao_codigo, pais_codigo)``
    conforme a tabela oficial vigente do Programa IRPF da Receita Federal.
    """
    norm = normalize_type(asset_type)
    upper_ticker = (ticker or "").strip().upper()

    if norm == "ACAO":
        return (
            "03",
            "03 - Participações Societárias",
            "01",
            "01 - Ações (inclusive as listadas em bolsa)",
            "105 - Brasil",
        )
    if norm == "STOCK":
        return (
            "03",
            "03 - Participações Societárias",
            "01",
            "01 - Ações (inclusive as listadas em bolsa)",
            "249 - Estados Unidos",
        )
    if norm == "BDR":
        return (
            "04",
            "04 - Aplicações e Investimentos",
            "04",
            "04 - Ativos negociados em bolsa no Brasil (BDRs, opções e outros)",
            "105 - Brasil",
        )
    if norm in {"FII", "FIAGRO"}:
        return (
            "07",
            "07 - Fundos",
            "03",
            "03 - Fundos de Investimento Imobiliário (FII)",
            "105 - Brasil",
        )
    if norm in {"ETF", "ETF_NACIONAL"}:
        return (
            "07",
            "07 - Fundos",
            "09",
            "09 - Demais Fundos de Índice de Mercado (ETFs)",
            "105 - Brasil",
        )
    if norm == "ETF_INTERNACIONAL":
        return (
            "07",
            "07 - Fundos",
            "09",
            "09 - Demais Fundos de Índice de Mercado (ETFs)",
            "249 - Estados Unidos",
        )
    if norm == _TREASURY_TYPE:
        return (
            "04",
            "04 - Aplicações e Investimentos",
            "02",
            "02 - Títulos públicos e privados sujeitos à tributação (Tesouro Direto, CDB, RDB e outros)",
            "105 - Brasil",
        )
    if norm == _RENDA_FIXA_TYPE:
        if is_tax_exempt_rf:
            return (
                "04",
                "04 - Aplicações e Investimentos",
                "03",
                "03 - Títulos isentos de tributação (LCI, LCA, CRI, CRA, LIG, Debêntures Incentivadas)",
                "105 - Brasil",
            )
        return (
            "04",
            "04 - Aplicações e Investimentos",
            "02",
            "02 - Títulos públicos e privados sujeitos à tributação (Tesouro Direto, CDB, RDB e outros)",
            "105 - Brasil",
        )
    if norm == "CRIPTO":
        base_symbol = upper_ticker.split("-")[0].split("/")[0]
        if base_symbol in _BITCOIN_TICKERS:
            return (
                "08",
                "08 - Criptoativos",
                "01",
                "01 - Criptoativo Bitcoin (BTC)",
                "105 - Brasil",
            )
        if base_symbol in _STABLECOIN_TICKERS:
            return (
                "08",
                "08 - Criptoativos",
                "03",
                "03 - Criptoativos conhecidos como stablecoins",
                "105 - Brasil",
            )
        return (
            "08",
            "08 - Criptoativos",
            "02",
            "02 - Outras criptomoedas (altcoins)",
            "105 - Brasil",
        )
    return (
        "99",
        "99 - Outros Bens e Direitos",
        "99",
        "99 - Outros bens e direitos",
        "105 - Brasil",
    )


def _build_discriminacao(
    *,
    ticker: str,
    nome: str,
    asset_type: str,
    quantidade: float,
    custo_medio: float,
    custo_total: float,
    situacao_anterior: float,
    year: int,
    encerrada_no_ano: bool,
    moeda: str = "BRL",
    emissor: str | None = None,
    product_type: str | None = None,
    maturity: date | None = None,
) -> str:
    norm = normalize_type(asset_type)
    label_nome = f"{ticker} ({nome})" if nome and nome.upper() != ticker.upper() else (nome or ticker)

    if encerrada_no_ano:
        return (
            f"Posição em {label_nome} integralmente encerrada/resgatada ao longo de {year}. "
            f"Situação em 31/12/{year - 1}: {_fmt_brl(situacao_anterior)}; "
            f"Situação em 31/12/{year}: R$ 0,00."
        )

    if norm == _RENDA_FIXA_TYPE:
        parts = [f"Aplicação em Renda Fixa — {nome or ticker}"]
        if product_type:
            parts.append(f"Modalidade: {product_type}")
        if emissor:
            parts.append(f"Emissor: {emissor}")
        if maturity:
            parts.append(f"Vencimento: {maturity.strftime('%d/%m/%Y')}")
        parts.append(f"Custo de aquisição (principal) em 31/12/{year}: {_fmt_brl(custo_total)}.")
        return ". ".join(parts).replace("..", ".")

    if norm == _TREASURY_TYPE:
        return (
            f"Título Público Federal — {nome or ticker}, custodiado via Tesouro Direto. "
            f"Quantidade: {_fmt_qty(quantidade)} títulos, preço médio de aquisição {_fmt_brl(custo_medio)}, "
            f"custo total em 31/12/{year}: {_fmt_brl(custo_total)}."
        )

    unit_word = {
        "ACAO": "ações",
        "STOCK": "ações no exterior",
        "BDR": "BDRs",
        "FII": "cotas do FII",
        "FIAGRO": "cotas do FIAGRO",
        "ETF": "cotas do ETF",
        "ETF_NACIONAL": "cotas do ETF",
        "ETF_INTERNACIONAL": "cotas do ETF no exterior",
        "CRIPTO": "unidades do criptoativo",
    }.get(norm, "unidades de")

    currency_note = (
        " (custo de aquisição convertido em BRL conforme taxa cambial das datas de compra)"
        if moeda != "BRL"
        else ""
    )
    return (
        f"{_fmt_qty(quantidade)} {unit_word} {label_nome}, adquiridas ao preço médio "
        f"de {_fmt_brl(custo_medio)}, totalizando custo de aquisição de {_fmt_brl(custo_total)} "
        f"em 31/12/{year}{currency_note}."
    )


async def _load_asset_names(
    db: AsyncSession,
    tickers: list[str],
) -> dict[str, str]:
    normalized = sorted({t.strip().upper() for t in tickers if t and t.strip()})
    if not normalized:
        return {}
    try:
        result = await db.execute(
            select(Asset.ticker, Asset.name).where(
                func.upper(Asset.ticker).in_(normalized)
            )
        )
        names: dict[str, str] = {}
        for row in result.all():
            if not isinstance(row, tuple) and not hasattr(row, "_mapping"):
                continue
            row_ticker = row[0]
            row_name = row[1]
            if row_ticker and row_name:
                names[str(row_ticker).strip().upper()] = str(row_name).strip()
        return names
    except Exception:
        return {}


async def _load_fixed_income_positions_map(
    db: AsyncSession,
    portfolio_id: int,
    cutoff: date,
) -> dict[str, dict]:
    """Retorna mapa ``{display_name: metadata}`` de posições abertas de Renda Fixa em ``cutoff``."""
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
        return {}

    contracts_map = await _load_contracts_map(db, rf_txs)
    applications = _open_applications_from_transactions(
        rf_txs,
        cutoff,
        contracts_map=contracts_map,
    )

    # Mapeia metadados do contrato por nome agrupado
    meta_by_name: dict[str, dict] = {}
    for tx in rf_txs:
        contract = (
            contracts_map.get(tx.fixed_income_contract_id)
            if getattr(tx, "fixed_income_contract_id", None) is not None
            else None
        )
        key = _tx_group_key(tx, contract)
        product_type = (getattr(contract, "product_type", None) or "").upper() or None
        issuer = getattr(contract, "issuer", None)
        maturity = getattr(contract, "maturity_date", None) or key.maturity
        exempt = is_fixed_income_tax_exempt(
            ticker=key.name,
            product_type=product_type,
            tax_exempt_flag=getattr(contract, "tax_exempt", None),
        )
        meta_by_name[key.name] = {
            "ticker": tx.ticker,
            "nome": key.name,
            "product_type": product_type,
            "emissor": issuer,
            "maturity": maturity,
            "is_isento": exempt,
        }

    totals_by_name: dict[str, float] = {}
    for app in applications:
        if app.remaining_principal <= 0:
            continue
        totals_by_name[app.key.name] = (
            totals_by_name.get(app.key.name, 0.0) + float(app.remaining_principal)
        )

    output: dict[str, dict] = {}
    for name, total_cost in sorted(totals_by_name.items()):
        if total_cost <= 0:
            continue
        meta = meta_by_name.get(
            name,
            {
                "ticker": name,
                "nome": name,
                "product_type": None,
                "emissor": None,
                "maturity": None,
                "is_isento": is_fixed_income_tax_exempt(ticker=name),
            },
        )
        output[name] = {**meta, "total_cost": round(total_cost, 2)}
    return output


async def calc_bens_direitos(
    db: AsyncSession,
    portfolio_id: int,
    year: int,
) -> list[BemDireito]:
    """Projeta posições em 31/12/(ano-1) e 31/12/(ano) usando leitores canônicos."""

    cutoff = date(year, 12, 31)
    prev_cutoff = date(year - 1, 12, 31)

    projected = await load_open_positions_as_of(db, portfolio_id, cutoff)
    prev_projected = await load_open_positions_as_of(db, portfolio_id, prev_cutoff)
    if not isinstance(prev_projected, dict):
        prev_projected = {}

    all_projected_tickers = sorted(set(projected) | set(prev_projected))
    treasury_symbols = [
        ticker
        for ticker in all_projected_tickers
        if normalize_type(
            (projected.get(ticker) or prev_projected.get(ticker))[1]
        )
        == _TREASURY_TYPE
    ]
    treasury_names = await get_persisted_treasury_commercial_names(
        db,
        treasury_symbols,
    )
    asset_names = await _load_asset_names(db, all_projected_tickers)

    bens: list[BemDireito] = []
    for ticker in all_projected_tickers:
        current_entry = projected.get(ticker)
        prev_entry = prev_projected.get(ticker)
        prev_cost = (
            round(float(prev_entry[0].total_cost), 2)
            if prev_entry is not None
            else 0.0
        )

        if current_entry is not None:
            position, asset_type, is_usd = current_entry
            qty = round(float(position.quantity), 6)
            avg_cost = round(float(position.average_price), 2)
            curr_cost = round(float(position.total_cost), 2)
            encerrada = False
        else:
            # Posição tinha saldo em 31/12/(ano-1) e foi integralmente encerrada em year
            if prev_cost <= 0:
                continue
            _, asset_type, is_usd = prev_entry
            qty = 0.0
            avg_cost = 0.0
            curr_cost = 0.0
            encerrada = True

        codigo_grupo, grupo_irpf, codigo_irpf, desc_codigo, pais_codigo = (
            resolve_rfb_classification(asset_type, ticker=ticker)
        )
        if normalize_type(asset_type) == _TREASURY_TYPE:
            display_name = treasury_names.get(ticker.strip().lower(), ticker)
        else:
            display_name = asset_names.get(ticker.strip().upper(), ticker)

        moeda = "USD" if is_usd else "BRL"
        country = "US" if normalize_type(asset_type) in _EXTERIOR_TYPES or is_usd else "BR"
        discriminacao = _build_discriminacao(
            ticker=ticker,
            nome=display_name,
            asset_type=asset_type,
            quantidade=qty,
            custo_medio=avg_cost,
            custo_total=curr_cost,
            situacao_anterior=prev_cost,
            year=year,
            encerrada_no_ano=encerrada,
            moeda=moeda,
        )

        bens.append(
            BemDireito(
                ticker=ticker,
                nome=display_name,
                asset_type=asset_type,
                codigo_irpf=codigo_irpf,
                grupo_irpf=grupo_irpf,
                quantidade=qty,
                custo_medio=avg_cost,
                custo_total=curr_cost,
                moeda=moeda,
                country=country,
                codigo_grupo=codigo_grupo,
                descricao_codigo=desc_codigo,
                pais_codigo=pais_codigo,
                situacao_anterior_brl=prev_cost,
                situacao_atual_brl=curr_cost,
                discriminacao=discriminacao,
                encerrada_no_ano=encerrada,
                is_isento_ir=False if normalize_type(asset_type) == _TREASURY_TYPE else None,
            )
        )

    # Renda Fixa em 31/12/(ano) e 31/12/(ano-1)
    curr_rf = await _load_fixed_income_positions_map(db, portfolio_id, cutoff)
    prev_rf = await _load_fixed_income_positions_map(db, portfolio_id, prev_cutoff)

    for name in sorted(set(curr_rf) | set(prev_rf)):
        curr_meta = curr_rf.get(name)
        prev_meta = prev_rf.get(name)
        meta = curr_meta or prev_meta
        curr_cost = curr_meta["total_cost"] if curr_meta else 0.0
        prev_cost = prev_meta["total_cost"] if prev_meta else 0.0
        if curr_cost <= 0 and prev_cost <= 0:
            continue
        encerrada = curr_cost <= 0 and prev_cost > 0
        is_exempt = bool(meta.get("is_isento", False))
        codigo_grupo, grupo_irpf, codigo_irpf, desc_codigo, pais_codigo = (
            resolve_rfb_classification(
                _RENDA_FIXA_TYPE,
                ticker=name,
                is_tax_exempt_rf=is_exempt,
            )
        )
        discriminacao = _build_discriminacao(
            ticker=name,
            nome=name,
            asset_type=_RENDA_FIXA_TYPE,
            quantidade=0.0 if encerrada else 1.0,
            custo_medio=curr_cost,
            custo_total=curr_cost,
            situacao_anterior=prev_cost,
            year=year,
            encerrada_no_ano=encerrada,
            emissor=meta.get("emissor"),
            product_type=meta.get("product_type"),
            maturity=meta.get("maturity"),
        )
        bens.append(
            BemDireito(
                ticker=name,
                nome=name,
                asset_type=_RENDA_FIXA_TYPE,
                codigo_irpf=codigo_irpf,
                grupo_irpf=grupo_irpf,
                quantidade=0.0 if encerrada else 1.0,
                custo_medio=curr_cost,
                custo_total=curr_cost,
                moeda="BRL",
                country="BR",
                codigo_grupo=codigo_grupo,
                descricao_codigo=desc_codigo,
                pais_codigo=pais_codigo,
                situacao_anterior_brl=prev_cost,
                situacao_atual_brl=curr_cost,
                discriminacao=discriminacao,
                encerrada_no_ano=encerrada,
                is_isento_ir=is_exempt,
            )
        )

    return sorted(
        bens,
        key=lambda item: (item.codigo_grupo, item.codigo_irpf, item.encerrada_no_ano, item.ticker),
    )
