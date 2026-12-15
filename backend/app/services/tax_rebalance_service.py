"""Simulador de Rebalanceamento Tributariamente Inteligente (100% DB-first).

Calcula um plano de aportes e/ou vendas para aproximar a carteira da alocacao-alvo
minimando o Imposto de Renda estimado:
1. Prioriza vendas com prejuizo latente (IR = R$ 0,00 / tax-loss harvesting).
2. Aproveita a margem mensal restante de isencao para Acoes BR (R$ 20.000/mes)
   e Criptomoedas (R$ 35.000/mes), descontando vendas ja realizadas no mes atual.
3. Quando ``respect_tax_exemptions=True``, bloqueia vendas tributaveis com lucro
   (FIIs 20%, ETFs/BDRs/Exterior 15%, ou Acoes/Cripto acima da franquia mensal).
4. Aloca o aporte + caixa gerado pelas vendas proporcionalmente nas classes
   subalocadas para reduzir o desvio total de alocacao.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access_context import PortfolioAccessContext
from app.core.asset_types import asset_type_label
from app.core.clock import SYSTEM_CLOCK, Clock
from app.models.fixed_income_contract import FixedIncomeContract
from app.models.transaction import OperationType, Transaction
from app.repositories.portfolio_access_repository import get_accessible_portfolio
from app.services.class_target_service import get_targets_map
from app.services.portfolio_positions_access_service import (
    READ_PORTFOLIO_POSITIONS,
    get_authorized_canonical_positions,
)
from app.services.portfolio_service import normalize_type

READ_PORTFOLIO_REBALANCE = "read:portfolio_rebalance"

_MONEY_STEP = Decimal("0.01")
_ACAO_MONTHLY_EXEMPTION = Decimal("20000.00")
_CRIPTO_MONTHLY_EXEMPTION = Decimal("35000.00")
_TAX_RATES: dict[str, Decimal] = {
    "ACAO": Decimal("0.15"),
    "CRIPTO": Decimal("0.15"),
    "ETF_NACIONAL": Decimal("0.15"),
    "BDR": Decimal("0.15"),
    "STOCK": Decimal("0.15"),
    "ETF_INTERNACIONAL": Decimal("0.15"),
    "FII": Decimal("0.20"),
    "RENDA_FIXA": Decimal("0.15"),
    "TESOURO_DIRETO": Decimal("0.15"),
}
_EXEMPT_FIXED_INCOME_TOKENS = ("LCI", "LCA", "CRI", "CRA", "LIG", "LCD")
_WITHHOLDING_CLASSES = frozenset({"RENDA_FIXA", "TESOURO_DIRETO"})
_DAY_TRADE_CLASSES = frozenset({"ACAO", "BDR", "ETF_NACIONAL"})


def _is_exempt_fixed_income_position(pos: dict[str, Any]) -> bool:
    ticker_upper = str(pos.get("ticker") or "").upper()
    label_upper = str(pos.get("asset_label") or "").upper()
    return any(
        ticker_upper.startswith(tok) or f" {tok}" in f" {label_upper}"
        for tok in _EXEMPT_FIXED_INCOME_TOKENS
    )


def _round_money(value: Decimal | float) -> float:
    return float(Decimal(str(value)).quantize(_MONEY_STEP, rounding=ROUND_HALF_UP))


def _regressive_fixed_income_rate(holding_days: int | None) -> Decimal:
    """Tabela regressiva de IR da Renda Fixa / Tesouro Direto (conservadora)."""
    if holding_days is None or holding_days <= 180:
        return Decimal("0.225")
    if holding_days <= 360:
        return Decimal("0.20")
    if holding_days <= 720:
        return Decimal("0.175")
    return Decimal("0.15")


async def _load_latest_buy_date_by_ticker(
    db: AsyncSession,
    portfolio_id: int,
    tickers: list[str],
    today: date,
) -> dict[str, date]:
    if not tickers:
        return {}
    stmt = (
        select(Transaction.ticker, Transaction.date)
        .where(Transaction.portfolio_id == portfolio_id)
        .where(Transaction.operation == OperationType.buy)
        .where(Transaction.ticker.in_(tickers))
        .where(Transaction.date <= today)
        .order_by(Transaction.date.desc())
    )
    rows = (await db.execute(stmt)).all()
    latest: dict[str, date] = {}
    for row in rows:
        t_up = str(row.ticker).upper()
        if t_up not in latest:
            latest[t_up] = row.date
    return latest


async def _load_illiquid_fixed_income_names(
    db: AsyncSession,
    portfolio_id: int,
    today: date,
) -> set[str]:
    """Retorna nomes/tickers de contratos de Renda Fixa sem liquidez imediata."""
    stmt = select(
        FixedIncomeContract.display_name,
        FixedIncomeContract.liquidity_type,
        FixedIncomeContract.maturity_date,
        FixedIncomeContract.grace_period_end,
    ).where(FixedIncomeContract.portfolio_id == portfolio_id)
    rows = (await db.execute(stmt)).all()
    illiquid: set[str] = set()
    for row in rows:
        liq = str(row.liquidity_type or "").upper()
        locked_maturity = (
            liq == "AT_MATURITY"
            and row.maturity_date is not None
            and row.maturity_date > today
        )
        locked_grace = (
            row.grace_period_end is not None and row.grace_period_end > today
        )
        if locked_maturity or locked_grace:
            if row.display_name:
                illiquid.add(str(row.display_name).strip().upper())
    return illiquid


async def _load_current_month_sales_by_class(
    db: AsyncSession,
    portfolio_id: int,
    today: date,
) -> tuple[dict[str, Decimal], set[tuple[str, str]]]:
    """Soma vendas comuns (excluindo day trade) no mes e retorna acoes compradas hoje."""
    month_start = today.replace(day=1)
    stmt = (
        select(
            Transaction.ticker,
            Transaction.date,
            Transaction.operation,
            Transaction.asset_type,
            Transaction.quantity,
            Transaction.price,
            Transaction.fx_rate,
            Transaction.currency,
        )
        .where(Transaction.portfolio_id == portfolio_id)
        .where(Transaction.date >= month_start)
        .where(Transaction.date <= today)
    )
    rows = (await db.execute(stmt)).all()

    # Mapeia compras do mesmo dia para descontar/identificar day trade (ACAO/BDR/ETF_NACIONAL)
    dt_buys_by_day: dict[tuple[str, str, date], Decimal] = defaultdict(
        lambda: Decimal(0)
    )
    for row in rows:
        cls = normalize_type(row.asset_type)
        if row.operation == OperationType.buy and cls in _DAY_TRADE_CLASSES:
            dt_buys_by_day[(cls, str(row.ticker).upper(), row.date)] += Decimal(
                str(row.quantity or 0)
            )

    totals: dict[str, Decimal] = defaultdict(lambda: Decimal(0))
    for row in rows:
        if row.operation != OperationType.sell:
            continue
        cls = normalize_type(row.asset_type)
        qty = Decimal(str(row.quantity or 0))
        if cls in _DAY_TRADE_CLASSES:
            key = (cls, str(row.ticker).upper(), row.date)
            matched_dt = min(qty, dt_buys_by_day.get(key, Decimal(0)))
            if matched_dt > 0:
                dt_buys_by_day[key] -= matched_dt
                qty -= matched_dt
        if qty <= 0:
            continue
        price = Decimal(str(row.price or 0))
        gross = qty * price
        if (row.currency or "BRL").upper() == "USD" and row.fx_rate:
            gross *= Decimal(str(row.fx_rate))
        if gross > 0:
            totals[cls] += gross

    today_dt_buys = {
        (cls, ticker)
        for (cls, ticker, dt), remaining_qty in dt_buys_by_day.items()
        if dt == today and remaining_qty > 0
    }
    return totals, today_dt_buys


def _compute_drift_pct(
    values_by_class: dict[str, Decimal],
    targets_pct: dict[str, Decimal],
    total_value: Decimal,
) -> float:
    if total_value <= 0:
        return 0.0
    all_classes = set(values_by_class.keys()) | set(targets_pct.keys())
    half_l1 = Decimal(0)
    for cls in all_classes:
        cur_pct = (values_by_class.get(cls, Decimal(0)) / total_value) * Decimal("100")
        tgt_pct = targets_pct.get(cls, Decimal(0))
        half_l1 += abs(cur_pct - tgt_pct)
    return round(float(half_l1 / Decimal("2")), 2)


async def simulate_tax_aware_rebalance(
    db: AsyncSession,
    access: PortfolioAccessContext,
    *,
    contribution_amount: float = 0.0,
    allow_sales: bool = True,
    respect_tax_exemptions: bool = True,
    target_overrides: dict[str, float] | None = None,
    clock: Clock = SYSTEM_CLOCK,
) -> dict[str, Any]:
    """Simula plano de rebalanceamento com eficiencia tributaria em memoria."""
    portfolio = await get_accessible_portfolio(
        db,
        access,
        required_permission=READ_PORTFOLIO_REBALANCE,
    )
    today = clock.today()
    warnings: list[str] = []

    positions_access = PortfolioAccessContext.for_user(
        user_id=access.user_id,
        portfolio_id=portfolio.id,
        permissions=frozenset({READ_PORTFOLIO_POSITIONS}),
    )
    groups = await get_authorized_canonical_positions(db, positions_access)

    # 1. Mapeia valor atual e posicoes individuais por classe (contrato dict)
    values_by_class: dict[str, Decimal] = defaultdict(lambda: Decimal(0))
    positions_by_class: dict[str, list[dict[str, Any]]] = defaultdict(list)
    unpriced_tickers: list[str] = []

    for group in groups:
        for pos in group.get("positions", []):
            cls = normalize_type(pos["asset_type"])
            if pos.get("current_value") is None:
                unpriced_tickers.append(str(pos["ticker"]))
                continue
            val = Decimal(str(pos["current_value"]))
            if val <= 0:
                continue
            values_by_class[cls] += val
            positions_by_class[cls].append(pos)

    if unpriced_tickers:
        warnings.append(
            "Ativos sem cotação disponível foram excluídos da simulação: "
            + ", ".join(sorted(set(unpriced_tickers))[:10])
        )

    current_total = sum(values_by_class.values(), Decimal(0))
    contribution = Decimal(str(max(0.0, contribution_amount)))

    # 2. Carrega metas de alocacao (overrides ou persistidas)
    if target_overrides is not None:
        raw_targets = {
            normalize_type(k): Decimal(str(v))
            for k, v in target_overrides.items()
            if v >= 0
        }
    else:
        saved_map = await get_targets_map(db, portfolio.id)
        raw_targets = {
            normalize_type(k): Decimal(str(v)) for k, v in saved_map.items() if v >= 0
        }

    targets_sum = sum(raw_targets.values(), Decimal(0))
    if targets_sum <= 0:
        warnings.append(
            "Nenhuma meta de alocação por classe configurada. Defina suas metas "
            "para obter sugestões de rebalanceamento."
        )
    elif abs(targets_sum - Decimal("100")) > Decimal("0.5"):
        warnings.append(
            f"A soma das metas configuradas é {float(targets_sum):.1f}% (ideal: 100%)."
        )

    # Normaliza pesos apenas para calculo proporcional se targets_sum > 0
    norm_targets: dict[str, Decimal] = (
        {cls: (pct / targets_sum) * Decimal("100") for cls, pct in raw_targets.items()}
        if targets_sum > 0
        else {}
    )

    # 3. Margem mensal restante de isencao (Acoes 20k, Cripto 35k) e compras day-trade hoje
    month_sales, today_dt_buys = await _load_current_month_sales_by_class(
        db, portfolio.id, today
    )
    acao_used = month_sales.get("ACAO", Decimal(0))
    cripto_used = month_sales.get("CRIPTO", Decimal(0))
    acao_remaining = max(Decimal(0), _ACAO_MONTHLY_EXEMPTION - acao_used)
    cripto_remaining = max(Decimal(0), _CRIPTO_MONTHLY_EXEMPTION - cripto_used)

    drift_before = _compute_drift_pct(values_by_class, norm_targets, current_total)

    post_total = current_total + contribution
    sell_by_class: dict[str, Decimal] = defaultdict(lambda: Decimal(0))
    buy_by_class: dict[str, Decimal] = defaultdict(lambda: Decimal(0))
    tax_by_class: dict[str, Decimal] = defaultdict(lambda: Decimal(0))
    actions: list[dict[str, Any]] = []

    acao_sales_suggested = Decimal(0)
    cripto_sales_suggested = Decimal(0)
    total_estimated_tax = Decimal(0)
    estimated_tax_saved = Decimal(0)

    # 4. Fase de Vendas Tributariamente Inteligentes (se allow_sales e metas > 0)
    if allow_sales and post_total > 0 and targets_sum > 0:
        rf_tickers = [
            str(p["ticker"])
            for c in _WITHHOLDING_CLASSES
            for p in positions_by_class.get(c, [])
        ]
        latest_rf_buy_dates = (
            await _load_latest_buy_date_by_ticker(db, portfolio.id, rf_tickers, today)
            if (not respect_tax_exemptions and rf_tickers)
            else {}
        )
        illiquid_rf_names = (
            await _load_illiquid_fixed_income_names(db, portfolio.id, today)
            if positions_by_class.get("RENDA_FIXA")
            else set()
        )
        for cls in sorted(values_by_class.keys()):
            cur_val = values_by_class[cls]
            tgt_val = post_total * (norm_targets.get(cls, Decimal(0)) / Decimal("100"))
            excess = cur_val - tgt_val
            if excess <= Decimal("1.00"):
                continue

            # Ordena posicoes da classe: prejuizo primeiro, depois menor margem de lucro
            def _pos_sort_key(p: dict[str, Any]) -> tuple[int, float]:
                val = float(p.get("current_value") or 0.0)
                inv = float(p.get("invested_value") or 0.0)
                gain_ratio = ((val - inv) / val) if val > 0 else 0.0
                return (0 if gain_ratio <= 0 else 1, gain_ratio)

            cls_positions = sorted(positions_by_class.get(cls, []), key=_pos_sort_key)
            base_tax_rate = _TAX_RATES.get(cls, Decimal("0.15"))
            remaining_excess = excess
            loss_credit = Decimal(0)

            for pos in cls_positions:
                if remaining_excess <= Decimal("1.00"):
                    break
                if cls == "RENDA_FIXA":
                    pos_name = str(pos.get("ticker") or "").strip().upper()
                    pos_label = str(pos.get("asset_label") or "").strip().upper()
                    if pos_name in illiquid_rf_names or pos_label in illiquid_rf_names:
                        continue
                if cls in _WITHHOLDING_CLASSES:
                    buy_dt = latest_rf_buy_dates.get(str(pos["ticker"]).upper())
                    holding_days = (today - buy_dt).days if buy_dt is not None else None
                    tax_rate = _regressive_fixed_income_rate(holding_days)
                else:
                    tax_rate = base_tax_rate
                pos_val = Decimal(str(pos.get("current_value") or 0))
                pos_inv = Decimal(str(pos.get("invested_value") or 0))
                if pos_val <= 0:
                    continue
                gain_total = pos_val - pos_inv
                gain_ratio = (gain_total / pos_val) if pos_val > 0 else Decimal(0)

                sell_cap = min(remaining_excess, pos_val)
                is_same_day_dt = (
                    cls in _DAY_TRADE_CLASSES
                    and (cls, str(pos["ticker"]).upper()) in today_dt_buys
                )

                # Caso A: Prejuizo latente -> venda com IR zero (tax-loss harvesting)
                # Observacao legal: vendas com prejuizo ainda consomem o volume bruto mensal;
                # se ja houve vendas no mes e respect_tax_exemptions=True, limita ao teto
                # restante para nao descaracterizar isencao de lucros ja realizados no mes.
                if gain_ratio <= 0:
                    if (
                        respect_tax_exemptions
                        and cls == "ACAO"
                        and acao_used > 0
                        and not is_same_day_dt
                    ):
                        sell_amt = min(sell_cap, acao_remaining)
                    elif respect_tax_exemptions and cls == "CRIPTO" and cripto_used > 0:
                        sell_amt = min(sell_cap, cripto_remaining)
                    else:
                        sell_amt = sell_cap
                    if sell_amt < Decimal("1.00"):
                        continue
                    est_gain = sell_amt * gain_ratio
                    est_tax = Decimal(0)
                    if cls not in _WITHHOLDING_CLASSES and not is_same_day_dt:
                        loss_credit += abs(est_gain)
                    tax_status = "PREJUIZO_ZERO_IR"
                    reason = (
                        "Posição com prejuízo latente: venda sem IR (gera crédito "
                        "compensável em lucros futuros)."
                    )
                    if cls == "ACAO" and not is_same_day_dt:
                        acao_sales_suggested += sell_amt
                        acao_remaining = max(Decimal(0), acao_remaining - sell_amt)
                    elif cls == "CRIPTO":
                        cripto_sales_suggested += sell_amt
                        cripto_remaining = max(Decimal(0), cripto_remaining - sell_amt)
                else:
                    # Caso B0: Renda Fixa isenta de IR (LCI, LCA, CRI, CRA, LIG)
                    if cls == "RENDA_FIXA" and _is_exempt_fixed_income_position(pos):
                        sell_amt = sell_cap
                        est_gain = sell_amt * gain_ratio
                        est_tax = Decimal(0)
                        estimated_tax_saved += est_gain * tax_rate
                        tax_status = "ISENTO_RENDA_FIXA"
                        reason = (
                            "Título de Renda Fixa isento de IR para pessoa física "
                            "(LCI/LCA/CRI/CRA)."
                        )
                    else:
                        # Caso B: Lucro latente -> verifica franquia mensal e compensacao
                        is_same_day_acao = is_same_day_dt
                        effective_rate = (
                            Decimal("0.20") if is_same_day_acao else tax_rate
                        )
                        is_exempt_class = cls in {"ACAO", "CRIPTO"} and not is_same_day_acao
                        exempt_headroom = (
                            acao_remaining
                            if cls == "ACAO"
                            else (cripto_remaining if cls == "CRIPTO" else Decimal(0))
                        )
                        fits_exemption = (
                            is_exempt_class
                            and exempt_headroom >= Decimal("1.00")
                            and (respect_tax_exemptions or sell_cap <= exempt_headroom)
                        )
                        max_loss_offset_sell = (
                            (loss_credit / gain_ratio)
                            if (loss_credit > 0 and not is_same_day_acao)
                            else Decimal(0)
                        )

                        if fits_exemption:
                            sell_amt = min(sell_cap, exempt_headroom)
                            est_gain = sell_amt * gain_ratio
                            est_tax = Decimal(0)
                            estimated_tax_saved += est_gain * effective_rate
                            if cls == "ACAO":
                                acao_remaining -= sell_amt
                                acao_sales_suggested += sell_amt
                                tax_status = "ISENTO_ATE_20K"
                                reason = "Dentro da isenção mensal de R$ 20.000 para vendas de Ações BR."
                            else:
                                cripto_remaining -= sell_amt
                                cripto_sales_suggested += sell_amt
                                tax_status = "ISENTO_ATE_35K"
                                reason = "Dentro da isenção mensal de R$ 35.000 para vendas de Criptomoedas."
                        elif respect_tax_exemptions and max_loss_offset_sell >= Decimal("1.00"):
                            sell_amt = min(sell_cap, max_loss_offset_sell)
                            est_gain = sell_amt * gain_ratio
                            loss_credit = max(Decimal(0), loss_credit - est_gain)
                            est_tax = Decimal(0)
                            estimated_tax_saved += est_gain * effective_rate
                            if cls == "ACAO":
                                acao_sales_suggested += sell_amt
                                acao_remaining = max(Decimal(0), acao_remaining - sell_amt)
                            elif cls == "CRIPTO":
                                cripto_sales_suggested += sell_amt
                                cripto_remaining = max(Decimal(0), cripto_remaining - sell_amt)
                            tax_status = "PREJUIZO_ZERO_IR"
                            reason = (
                                "Lucro compensado pelo prejuízo realizado no mesmo grupo fiscal "
                                "(IR estimado R$ 0,00)."
                            )
                        elif respect_tax_exemptions:
                            # Bloqueia venda tributavel com lucro para evitar IR
                            continue
                        else:
                            sell_amt = sell_cap
                            est_gain = sell_amt * gain_ratio
                            offset_used = (
                                Decimal(0)
                                if is_same_day_acao
                                else min(est_gain, loss_credit)
                            )
                            loss_credit = max(Decimal(0), loss_credit - offset_used)
                            taxable_gain = max(Decimal(0), est_gain - offset_used)
                            est_tax = taxable_gain * effective_rate
                            if offset_used > 0:
                                estimated_tax_saved += offset_used * effective_rate
                            if cls == "ACAO" and not is_same_day_acao:
                                acao_sales_suggested += sell_amt
                                acao_remaining = max(Decimal(0), acao_remaining - sell_amt)
                            elif cls == "CRIPTO":
                                cripto_sales_suggested += sell_amt
                                cripto_remaining = max(Decimal(0), cripto_remaining - sell_amt)
                            if taxable_gain <= Decimal("0.01"):
                                tax_status = "PREJUIZO_ZERO_IR"
                                reason = (
                                    "Lucro integralmente compensado pelo prejuízo no mesmo "
                                    "grupo fiscal (IR R$ 0,00)."
                                )
                            else:
                                tax_status = (
                                    "TRIBUTAVEL_20"
                                    if effective_rate >= Decimal("0.20")
                                    else "TRIBUTAVEL_15"
                                )
                                reason = (
                                    "Venda no mesmo dia da compra (Day Trade: 20% sem isenção)."
                                    if is_same_day_acao
                                    else f"Venda tributável ({int(effective_rate * 100)}% sobre ganho líquido "
                                    "após compensação) habilitada fora da faixa de isenção."
                                )

                if sell_amt < Decimal("1.00"):
                    continue

                unit_price = Decimal(str(pos.get("current_price_brl") or 0))
                est_qty = (
                    round(float(sell_amt / unit_price), 4) if unit_price > 0 else None
                )
                sell_by_class[cls] += sell_amt
                tax_by_class[cls] += est_tax
                total_estimated_tax += est_tax
                remaining_excess -= sell_amt
                actions.append(
                    {
                        "action": "SELL",
                        "asset_type": cls,
                        "label": asset_type_label(cls),
                        "ticker": str(pos["ticker"]),
                        "suggested_amount": _round_money(sell_amt),
                        "estimated_quantity": est_qty,
                        "estimated_gain": _round_money(est_gain),
                        "estimated_tax": _round_money(est_tax),
                        "tax_status": tax_status,
                        "reason": reason,
                    }
                )

        # Reconciliacao final da franquia mensal: se o total vendido no mes em ACAO (>20k)
        # ou CRIPTO (>35k) ultrapassar o teto, TODAS as vendas com lucro da classe perdem isencao.
        for cls_check, used_m, sugg_m, limit_m in (
            ("ACAO", acao_used, acao_sales_suggested, _ACAO_MONTHLY_EXEMPTION),
            ("CRIPTO", cripto_used, cripto_sales_suggested, _CRIPTO_MONTHLY_EXEMPTION),
        ):
            if used_m + sugg_m > limit_m:
                rate = _TAX_RATES.get(cls_check, Decimal("0.15"))
                for act in actions:
                    if (
                        act["action"] == "SELL"
                        and act["asset_type"] == cls_check
                        and act["estimated_gain"] > 0
                        and act["tax_status"] in {"ISENTO_ATE_20K", "ISENTO_ATE_35K"}
                    ):
                        recomputed_tax = Decimal(str(act["estimated_gain"])) * rate
                        act["estimated_tax"] = _round_money(recomputed_tax)
                        act["tax_status"] = "TRIBUTAVEL_15"
                        act["reason"] = (
                            "Total mensal de vendas ultrapassou o teto de isenção: "
                            "lucro tributado a 15%."
                        )
                        tax_by_class[cls_check] += recomputed_tax
                        total_estimated_tax += recomputed_tax
                        estimated_tax_saved = max(
                            Decimal(0), estimated_tax_saved - recomputed_tax
                        )

    total_sell = sum(sell_by_class.values(), Decimal(0))
    # Resgates de Renda Fixa / Tesouro sofrem retencao de IR na fonte pela instituicao
    withholding_tax = sum(
        (tax_by_class.get(c, Decimal(0)) for c in _WITHHOLDING_CLASSES),
        Decimal(0),
    )
    available_cash = max(Decimal(0), contribution + total_sell - withholding_tax)
    net_post_total = max(Decimal(0), post_total - withholding_tax)

    # 5. Fase de Compras (aloca aporte + produto liquido das vendas nas classes subalocadas)
    if available_cash >= Decimal("1.00") and targets_sum > 0:
        deficits: dict[str, Decimal] = {}
        for cls, tgt_pct in norm_targets.items():
            tgt_val = net_post_total * (tgt_pct / Decimal("100"))
            after_sell_val = values_by_class.get(cls, Decimal(0)) - sell_by_class.get(
                cls, Decimal(0)
            )
            deficit = tgt_val - after_sell_val
            if deficit > Decimal("0.01"):
                deficits[cls] = deficit

        total_deficit = sum(deficits.values(), Decimal(0))
        if total_deficit > 0:
            for cls, deficit in sorted(
                deficits.items(), key=lambda kv: kv[1], reverse=True
            ):
                alloc_buy = available_cash * (deficit / total_deficit)
                if alloc_buy < Decimal("1.00"):
                    continue
                buy_by_class[cls] += alloc_buy
                actions.append(
                    {
                        "action": "BUY",
                        "asset_type": cls,
                        "label": asset_type_label(cls),
                        "ticker": None,
                        "suggested_amount": _round_money(alloc_buy),
                        "estimated_quantity": None,
                        "estimated_gain": 0.0,
                        "estimated_tax": 0.0,
                        "tax_status": "APORTE_COMPRA",
                        "reason": (
                            f"Direcionar para classe subalocada ({asset_type_label(cls)}) "
                            "para reduzir o desvio da meta sem gerar IR."
                        ),
                    }
                )

    # 6. Monta visao comparativa por classe (Antes vs Projetado)
    all_classes = sorted(set(values_by_class.keys()) | set(norm_targets.keys()))
    projected_values: dict[str, Decimal] = {}
    for cls in all_classes:
        projected_values[cls] = max(
            Decimal(0),
            values_by_class.get(cls, Decimal(0))
            - sell_by_class.get(cls, Decimal(0))
            + buy_by_class.get(cls, Decimal(0)),
        )

    projected_total = sum(projected_values.values(), Decimal(0))
    drift_after = _compute_drift_pct(projected_values, norm_targets, projected_total)

    classes_plan: list[dict[str, Any]] = []
    for cls in all_classes:
        cur_val = values_by_class.get(cls, Decimal(0))
        proj_val = projected_values.get(cls, Decimal(0))
        cur_pct = (
            round(float((cur_val / current_total) * Decimal("100")), 2)
            if current_total > 0
            else 0.0
        )
        proj_pct = (
            round(float((proj_val / projected_total) * Decimal("100")), 2)
            if projected_total > 0
            else 0.0
        )
        classes_plan.append(
            {
                "asset_type": cls,
                "label": asset_type_label(cls),
                "current_value": _round_money(cur_val),
                "current_pct": cur_pct,
                "target_pct": round(float(raw_targets.get(cls, Decimal(0))), 2),
                "projected_value": _round_money(proj_val),
                "projected_pct": proj_pct,
                "suggested_buy": _round_money(buy_by_class.get(cls, Decimal(0))),
                "suggested_sell": _round_money(sell_by_class.get(cls, Decimal(0))),
                "estimated_tax": _round_money(tax_by_class.get(cls, Decimal(0))),
            }
        )
    classes_plan.sort(key=lambda item: item["target_pct"], reverse=True)

    return {
        "reference_date": today,
        "current_total_value": _round_money(current_total),
        "contribution_amount": _round_money(contribution),
        "projected_total_value": _round_money(projected_total),
        "total_buy_suggested": _round_money(sum(buy_by_class.values(), Decimal(0))),
        "total_sell_suggested": _round_money(total_sell),
        "drift_before_pct": drift_before,
        "drift_after_pct": drift_after,
        "targets_sum_pct": round(float(targets_sum), 2),
        "tax_summary": {
            "acao_exemption_limit": float(_ACAO_MONTHLY_EXEMPTION),
            "acao_sales_used_month": _round_money(acao_used),
            "acao_sales_suggested": _round_money(acao_sales_suggested),
            "acao_exemption_remaining": _round_money(acao_remaining),
            "cripto_exemption_limit": float(_CRIPTO_MONTHLY_EXEMPTION),
            "cripto_sales_used_month": _round_money(cripto_used),
            "cripto_sales_suggested": _round_money(cripto_sales_suggested),
            "cripto_exemption_remaining": _round_money(cripto_remaining),
            "total_estimated_tax": _round_money(total_estimated_tax),
            "estimated_tax_saved": _round_money(estimated_tax_saved),
        },
        "classes": classes_plan,
        "actions": actions,
        "warnings": warnings,
    }
