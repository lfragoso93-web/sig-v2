"""
fixed_income_valuation_service.py

Valuation de Renda Fixa sem conceito de cotas.

Regra de negócio:
- Cada compra de RENDA_FIXA é tratada como uma aplicação individual.
- O valor aplicado é quantity * price + fees.
- Cada aplicação rende a partir da sua própria data.
- O agrupamento final ocorre somente quando forem iguais:
    1. nome/ticker
    2. indexador
    3. percentual/taxa informado
    4. vencimento
    5. fonte de benchmark, quando explicitamente informada
- O valor aplicado e a data de aplicação NÃO entram na chave de agrupamento.

CDI e SELIC exigem cobertura histórica persistida e comprovada para todo o
período de valuation. Ausência ou cobertura parcial falham explicitamente em vez
de serem mascaradas por uma referência anual aproximada. Produtos com taxa
contratual própria, como PREFIXADO, preservam a composição anual do contrato.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import SYSTEM_CLOCK, Clock
from app.core.log_safety import sanitize_log_value
from app.models.fixed_income_contract import FixedIncomeContract
from app.models.transaction import OperationType, Transaction
from app.services.benchmark_rate_service import (
    BenchmarkCoverageStatus,
    benchmark_coverage_status,
    benchmark_factor,
    latest_covered_rate_date,
    latest_annual_reference_pct,
)

logger = logging.getLogger(__name__)

RENDA_FIXA_TYPE = "RENDA_FIXA"

_DEFAULT_CDI_ANNUAL_PCT = Decimal("10.65")
_DEFAULT_SELIC_ANNUAL_PCT = Decimal("10.65")
_DEFAULT_IPCA_ANNUAL_PCT = Decimal("4.50")
_DEFAULT_IGPM_ANNUAL_PCT = Decimal("4.00")
_SOURCE_QUALIFIED_BENCHMARKS = {"synthetic-certification"}


class IncompleteBenchmarkCoverageError(RuntimeError):
    def __init__(
        self,
        indicator: str,
        start: date,
        target: date,
        status: BenchmarkCoverageStatus,
    ) -> None:
        self.indicator = indicator
        self.start = start
        self.target = target
        self.status = status
        super().__init__(
            f"{indicator} benchmark coverage is {status.value} for "
            f"{start.isoformat()}..{target.isoformat()}"
        )


@dataclass(frozen=True)
class FixedIncomeKey:
    name: str
    indexer: str
    rate_pct: Decimal
    maturity: Optional[date]
    benchmark_source: Optional[str] = None


@dataclass
class FixedIncomeApplication:
    key: FixedIncomeKey
    invested_amount: Decimal
    date_start: date
    remaining_principal: Decimal


@dataclass
class FixedIncomeValuation:
    key: FixedIncomeKey
    invested_amount: Decimal
    current_value: Decimal
    income_amount: Decimal
    income_pct: Decimal
    applications_count: int


def _money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _pct(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _decimal_from_str(value: object, default: str = "0") -> Decimal:
    if value is None:
        return Decimal(default)
    try:
        return Decimal(str(value).replace(",", "."))
    except Exception:
        return Decimal(default)


def _operation_value(op: object) -> str:
    if isinstance(op, OperationType):
        return op.value
    return str(op or "").lower()


def _is_buy(op: object) -> bool:
    return _operation_value(op) in {"buy", "compra"}


def _is_sell(op: object) -> bool:
    return _operation_value(op) in {"sell", "venda", "resgate"}


def _normalize_indexer(raw: Optional[str]) -> str:
    if not raw:
        return "CDI"
    value = raw.strip().upper().replace("Í", "I")
    if value in {"IPCA+", "IPCA PLUS", "IPCA_PLUS", "IPCA"}:
        return "IPCA_PLUS"
    if value in {"IGP-M", "IGPM", "IGPM+", "IGP-M+", "IGPM_PLUS"}:
        return "IGPM_PLUS"
    if value in {"PREFIXADO", "PREFIXADA", "PRE", "PRÉ"}:
        return "PREFIXADO"
    if value == "SELIC":
        return "SELIC"
    if value == "CDI":
        return "CDI"
    return value


def _parse_notes_with_flags(
    notes: Optional[str],
) -> tuple[str, Decimal, Optional[date], Optional[str], bool]:
    text = notes or ""
    indexer: Optional[str] = None
    rate = Decimal("0")
    maturity: Optional[date] = None
    benchmark_source: Optional[str] = None
    has_explicit = False

    m = re.search(r"Indexador:\s*([^|\-\n]+)", text, re.IGNORECASE)
    if m:
        indexer = m.group(1).strip()
        has_explicit = True

    m = re.search(r"([0-9]+(?:[\.,][0-9]+)?)\s*%\s*do\s+", text, re.IGNORECASE)
    if m:
        rate = _decimal_from_str(m.group(1))
        has_explicit = True

    if rate == 0:
        m = re.search(r"Taxa:\s*([0-9]+(?:[\.,][0-9]+)?)\s*%", text, re.IGNORECASE)
        if m:
            rate = _decimal_from_str(m.group(1))
            has_explicit = True

    m = re.search(r"Vencimento:\s*([0-9]{4}-[0-9]{2}-[0-9]{2})", text, re.IGNORECASE)
    if m:
        try:
            maturity = date.fromisoformat(m.group(1))
            has_explicit = True
        except ValueError:
            maturity = None

    m = re.search(
        r"(?:Benchmark Source|Fonte Benchmark):\s*([^|\n]+)",
        text,
        re.IGNORECASE,
    )
    if m:
        candidate = m.group(1).strip() or None
        if candidate in _SOURCE_QUALIFIED_BENCHMARKS:
            benchmark_source = candidate
            has_explicit = True

    return _normalize_indexer(indexer), rate, maturity, benchmark_source, has_explicit


def _parse_notes(
    notes: Optional[str],
) -> tuple[str, Decimal, Optional[date], Optional[str]]:
    indexer, rate, maturity, benchmark_source, _ = _parse_notes_with_flags(notes)
    return indexer, rate, maturity, benchmark_source


async def _latest_refs(db: AsyncSession) -> dict[str, Decimal]:
    return {
        "CDI": await latest_annual_reference_pct(db, "CDI", _DEFAULT_CDI_ANNUAL_PCT),
        "SELIC": await latest_annual_reference_pct(db, "SELIC", _DEFAULT_SELIC_ANNUAL_PCT),
        "IPCA": await latest_annual_reference_pct(db, "IPCA", _DEFAULT_IPCA_ANNUAL_PCT),
        "IGPM": await latest_annual_reference_pct(db, "IGPM", _DEFAULT_IGPM_ANNUAL_PCT),
    }


def _annual_rate_pct(indexer: str, rate_pct: Decimal, refs: dict[str, Decimal]) -> Decimal:
    idx = _normalize_indexer(indexer)
    if idx == "CDI":
        pct_of_indexer = rate_pct if rate_pct > 0 else Decimal("100")
        return refs["CDI"] * pct_of_indexer / Decimal("100")
    if idx == "SELIC":
        pct_of_indexer = rate_pct if rate_pct > 0 else Decimal("100")
        return refs["SELIC"] * pct_of_indexer / Decimal("100")
    if idx == "IPCA_PLUS":
        return refs["IPCA"] + rate_pct
    if idx == "IGPM_PLUS":
        return refs["IGPM"] + rate_pct
    if idx == "PREFIXADO":
        return rate_pct
    return rate_pct


def _compound_value(principal: Decimal, annual_rate_pct: Decimal, start: date, target: date) -> Decimal:
    if principal <= 0:
        return Decimal("0")
    days = max((target - start).days, 0)
    if days == 0 or annual_rate_pct == 0:
        return principal
    annual_rate = float(annual_rate_pct / Decimal("100"))
    factor = Decimal(str((1.0 + annual_rate) ** (days / 365.0)))
    return principal * factor


async def _fallback_factor(db: AsyncSession, key: FixedIncomeKey, start: date, target: date) -> Decimal:
    if _normalize_indexer(key.indexer) == "PREFIXADO":
        return _compound_value(Decimal("1"), key.rate_pct, start, target)
    refs = await _latest_refs(db)
    annual = _annual_rate_pct(key.indexer, key.rate_pct, refs)
    return _compound_value(Decimal("1"), annual, start, target)


async def _application_factor(db: AsyncSession, key: FixedIncomeKey, start: date, target: date) -> Decimal:
    idx = _normalize_indexer(key.indexer)

    if idx in {"CDI", "SELIC"}:
        effective_target = target
        coverage = await benchmark_coverage_status(
            db,
            idx,
            start,
            effective_target,
            source=key.benchmark_source,
        )
        if coverage is BenchmarkCoverageStatus.ABSENT:
            last_covered = await latest_covered_rate_date(
                db,
                idx,
                start,
                target,
                source=key.benchmark_source,
            )
            if last_covered is None or last_covered <= start:
                observed_factor = await benchmark_factor(
                    db,
                    idx,
                    start,
                    target,
                    multiplier_pct=key.rate_pct or Decimal("100"),
                    source=key.benchmark_source,
                )
                if observed_factor != Decimal("1"):
                    return observed_factor
                return Decimal("1")
            raise IncompleteBenchmarkCoverageError(idx, start, target, coverage)
        if coverage is BenchmarkCoverageStatus.PARTIAL:
            last_covered = await latest_covered_rate_date(
                db,
                idx,
                start,
                target,
                source=key.benchmark_source,
            )
            if last_covered is None or last_covered <= start:
                return Decimal("1")
            effective_target = last_covered
            effective_coverage = await benchmark_coverage_status(
                db,
                idx,
                start,
                effective_target,
                source=key.benchmark_source,
            )
            if effective_coverage is not BenchmarkCoverageStatus.COMPLETE:
                observed_factor = await benchmark_factor(
                    db,
                    idx,
                    start,
                    effective_target,
                    multiplier_pct=key.rate_pct or Decimal("100"),
                    source=key.benchmark_source,
                )
                if observed_factor != Decimal("1"):
                    return observed_factor
                raise IncompleteBenchmarkCoverageError(
                    idx,
                    start,
                    target,
                    coverage,
                )
        return await benchmark_factor(
            db,
            idx,
            start,
            effective_target,
            multiplier_pct=key.rate_pct or Decimal("100"),
            source=key.benchmark_source,
        )

    try:
        if idx == "IPCA_PLUS":
            factor = await benchmark_factor(db, "IPCA", start, target, spread_annual_pct=key.rate_pct)
        elif idx == "IGPM_PLUS":
            factor = await benchmark_factor(db, "IGPM", start, target, spread_annual_pct=key.rate_pct)
        else:
            return await _fallback_factor(db, key, start, target)

        if factor != Decimal("1") or target <= start:
            return factor
        logger.warning(
            "[fixed_income] sem histórico para %s; usando fallback anual",
            sanitize_log_value(key),
        )
    except Exception as exc:
        logger.warning(
            "[fixed_income] benchmark_factor falhou para %s: %s",
            sanitize_log_value(key),
            sanitize_log_value(exc),
        )

    return await _fallback_factor(db, key, start, target)


async def _load_fixed_income_transactions(db: AsyncSession, portfolio_id: int) -> list[Transaction]:
    result = await db.execute(
        select(Transaction)
        .where(Transaction.portfolio_id == portfolio_id, Transaction.asset_type == RENDA_FIXA_TYPE)
        .order_by(Transaction.date.asc(), Transaction.id.asc())
    )
    return list(result.scalars().all())


async def _load_contracts_map(
    db: AsyncSession,
    transactions: list[Transaction],
) -> dict[int, FixedIncomeContract]:
    if not isinstance(db, AsyncSession):
        return {}
    contract_ids = sorted(
        {
            int(cid)
            for tx in transactions
            if (cid := getattr(tx, "fixed_income_contract_id", None)) is not None
        }
    )
    if not contract_ids:
        return {}
    result = await db.execute(
        select(FixedIncomeContract).where(FixedIncomeContract.id.in_(contract_ids))
    )
    return {int(row.id): row for row in result.scalars().all()}


def _application_from_buy(
    tx: Transaction,
    contract: Optional[FixedIncomeContract] = None,
) -> FixedIncomeApplication:
    name = str(tx.ticker or "RENDA_FIXA").strip().upper()
    indexer, rate, maturity, benchmark_source, has_explicit = _parse_notes_with_flags(
        getattr(tx, "notes", None)
    )
    if contract is not None:
        if not has_explicit:
            indexer = _normalize_indexer(getattr(contract, "indexer", None))
            if getattr(contract, "rate_value", None) is not None:
                rate = _decimal_from_str(contract.rate_value)
            if getattr(contract, "maturity_date", None) is not None:
                maturity = contract.maturity_date
        else:
            if rate == 0 and getattr(contract, "rate_value", None) is not None:
                rate = _decimal_from_str(contract.rate_value)
            if maturity is None and getattr(contract, "maturity_date", None) is not None:
                maturity = contract.maturity_date
    amount = (
        _decimal_from_str(getattr(tx, "quantity", 0))
        * _decimal_from_str(getattr(tx, "price", 0))
        + _decimal_from_str(getattr(tx, "fees", 0))
    )
    key = FixedIncomeKey(
        name=name,
        indexer=indexer,
        rate_pct=_pct(rate),
        maturity=maturity,
        benchmark_source=benchmark_source,
    )
    return FixedIncomeApplication(
        key=key,
        invested_amount=_money(amount),
        remaining_principal=_money(amount),
        date_start=tx.date,
    )


def _apply_redemption(
    applications: list[FixedIncomeApplication],
    tx: Transaction,
    contract: Optional[FixedIncomeContract] = None,
) -> None:
    redeem_amount = _money(
        _decimal_from_str(getattr(tx, "quantity", 0))
        * _decimal_from_str(getattr(tx, "price", 0))
    )
    if redeem_amount <= 0:
        return

    name = str(tx.ticker or "").strip().upper()
    idx, rate, maturity, benchmark_source, has_explicit = _parse_notes_with_flags(
        getattr(tx, "notes", None)
    )
    if contract is not None and not has_explicit:
        idx = _normalize_indexer(getattr(contract, "indexer", None))
        if getattr(contract, "rate_value", None) is not None:
            rate = _decimal_from_str(contract.rate_value)
        if getattr(contract, "maturity_date", None) is not None:
            maturity = contract.maturity_date
        has_explicit = True

    key = FixedIncomeKey(
        name=name,
        indexer=idx,
        rate_pct=_pct(rate),
        maturity=maturity,
        benchmark_source=benchmark_source,
    )

    # Quando há metadados contratuais explícitos (notas estruturadas ou contrato),
    # exige correspondência exata de produto para nunca consumir outro título do mesmo ticker.
    # Somente resgates sem metadados explícitos (ex.: observação em texto livre) fazem fallback por nome.
    if has_explicit:
        candidates = [
            app for app in applications if app.key == key and app.remaining_principal > 0
        ]
    else:
        candidates = [
            app for app in applications if app.key.name == name and app.remaining_principal > 0
        ]

    for app in candidates:
        if redeem_amount <= 0:
            break
        consumed = min(app.remaining_principal, redeem_amount)
        app.remaining_principal -= consumed
        redeem_amount -= consumed


def _open_applications_from_transactions(
    transactions: list[Transaction],
    target_date: date,
    contracts_map: Optional[dict[int, FixedIncomeContract]] = None,
) -> list[FixedIncomeApplication]:
    applications: list[FixedIncomeApplication] = []
    contracts = contracts_map or {}
    for tx in transactions:
        if tx.date > target_date or str(tx.asset_type or "").upper() != RENDA_FIXA_TYPE:
            continue
        cid = getattr(tx, "fixed_income_contract_id", None)
        contract = contracts.get(int(cid)) if cid is not None else None
        if _is_buy(tx.operation):
            app = _application_from_buy(tx, contract=contract)
            if app.invested_amount > 0:
                applications.append(app)
        elif _is_sell(tx.operation):
            _apply_redemption(applications, tx, contract=contract)
    return [app for app in applications if app.remaining_principal > 0]


async def _aggregate_applications(
    db: AsyncSession,
    applications: list[FixedIncomeApplication],
    target_date: date,
) -> list[FixedIncomeValuation]:
    grouped: dict[FixedIncomeKey, dict[str, Decimal | int]] = {}

    for app in applications:
        if app.remaining_principal <= 0:
            continue
        accrual_target = (
            min(target_date, app.key.maturity)
            if app.key.maturity is not None
            else target_date
        )
        if accrual_target <= app.date_start:
            factor = Decimal("1")
        else:
            factor = await _application_factor(db, app.key, app.date_start, accrual_target)
        current_value = app.remaining_principal * factor

        if app.key not in grouped:
            grouped[app.key] = {"invested": Decimal("0"), "current": Decimal("0"), "count": 0}
        grouped[app.key]["invested"] = grouped[app.key]["invested"] + app.remaining_principal  # type: ignore[operator]
        grouped[app.key]["current"] = grouped[app.key]["current"] + current_value  # type: ignore[operator]
        grouped[app.key]["count"] = int(grouped[app.key]["count"]) + 1

    result: list[FixedIncomeValuation] = []
    for key, values in grouped.items():
        invested = _money(values["invested"])  # type: ignore[arg-type]
        current = _money(values["current"])  # type: ignore[arg-type]
        income = _money(current - invested)
        income_pct = _pct((income / invested * Decimal("100")) if invested > 0 else Decimal("0"))
        result.append(
            FixedIncomeValuation(
                key=key,
                invested_amount=invested,
                current_value=current,
                income_amount=income,
                income_pct=income_pct,
                applications_count=int(values["count"]),
            )
        )

    result.sort(key=lambda item: (item.key.name, item.key.indexer, item.key.maturity or date.max))
    return result


async def get_fixed_income_valuations(
    db: AsyncSession,
    portfolio_id: int,
    target_date: Optional[date] = None,
    *,
    clock: Clock = SYSTEM_CLOCK,
    transactions: list[Transaction] | None = None,
    applications_as_of: Optional[date] = None,
) -> list[FixedIncomeValuation]:
    target = target_date or clock.today()
    if transactions is None:
        txs = await _load_fixed_income_transactions(db, portfolio_id)
    else:
        txs = [
            tx
            for tx in transactions
            if str(getattr(tx.asset_type, "value", tx.asset_type) or "").upper() == RENDA_FIXA_TYPE
        ]
    return await get_fixed_income_valuations_from_transactions(
        db,
        txs,
        target,
        applications_as_of=applications_as_of,
    )


async def get_fixed_income_valuations_from_transactions(
    db: AsyncSession,
    transactions: list[Transaction],
    target_date: date,
    *,
    applications_as_of: Optional[date] = None,
) -> list[FixedIncomeValuation]:
    contracts_map = await _load_contracts_map(db, transactions)
    applications = _open_applications_from_transactions(
        transactions,
        applications_as_of or target_date,
        contracts_map=contracts_map,
    )
    return await _aggregate_applications(db, applications, target_date)


async def fixed_income_coverage_from_transactions(
    db: AsyncSession,
    transactions: list[Transaction],
    target_date: date,
) -> BenchmarkCoverageStatus:
    """Return the worst persisted benchmark coverage among open applications."""
    contracts_map = await _load_contracts_map(db, transactions)
    applications = _open_applications_from_transactions(
        transactions,
        target_date,
        contracts_map=contracts_map,
    )

    worst = BenchmarkCoverageStatus.COMPLETE
    rank = {
        BenchmarkCoverageStatus.COMPLETE: 0,
        BenchmarkCoverageStatus.PARTIAL: 1,
        BenchmarkCoverageStatus.ABSENT: 2,
    }
    for app in applications:
        if target_date <= app.date_start:
            continue
        indexer = _normalize_indexer(app.key.indexer)
        if indexer == "PREFIXADO":
            continue
        indicator = {
            "CDI": "CDI",
            "SELIC": "SELIC",
            "IPCA_PLUS": "IPCA",
            "IGPM_PLUS": "IGPM",
        }.get(indexer)
        if indicator is None:
            coverage = BenchmarkCoverageStatus.ABSENT
        else:
            coverage = await benchmark_coverage_status(
                db,
                indicator,
                app.date_start,
                target_date,
                source=app.key.benchmark_source,
            )
        if rank[coverage] > rank[worst]:
            worst = coverage
    return worst


async def get_fixed_income_totals_from_transactions(
    db: AsyncSession,
    transactions: list[Transaction],
    target_date: date,
) -> dict[str, Decimal]:
    valuations = await get_fixed_income_valuations_from_transactions(
        db,
        transactions,
        target_date,
    )
    invested = _money(sum((v.invested_amount for v in valuations), Decimal("0")))
    current = _money(sum((v.current_value for v in valuations), Decimal("0")))
    income = _money(current - invested)
    income_pct = _pct((income / invested * Decimal("100")) if invested > 0 else Decimal("0"))
    return {
        "invested_amount": invested,
        "current_value": current,
        "income_amount": income,
        "income_pct": income_pct,
    }


async def _covered_target_or_none(
    db: AsyncSession,
    exc: IncompleteBenchmarkCoverageError,
) -> date | None:
    covered = await latest_covered_rate_date(
        db,
        exc.indicator,
        exc.start,
        exc.target,
    )
    if covered is None or covered <= exc.start:
        return None
    return covered


async def get_fixed_income_valuations_with_coverage_fallback(
    db: AsyncSession,
    portfolio_id: int,
    target_date: Optional[date] = None,
    *,
    clock: Clock = SYSTEM_CLOCK,
    transactions: list[Transaction] | None = None,
) -> tuple[list[FixedIncomeValuation], date | None]:
    target = target_date or clock.today()
    try:
        return (
            await get_fixed_income_valuations(
                db, portfolio_id, target, clock=clock, transactions=transactions
            ),
            target,
        )
    except IncompleteBenchmarkCoverageError as exc:
        covered = await _covered_target_or_none(db, exc)
        if covered is None:
            raise
        logger.warning(
            "[fixed_income] benchmark incompleto ate %s; usando ultima cobertura %s",
            target,
            covered,
        )
        return (
            await get_fixed_income_valuations(
                db,
                portfolio_id,
                covered,
                clock=clock,
                transactions=transactions,
                applications_as_of=target,
            ),
            covered,
        )


async def get_fixed_income_totals_with_coverage_fallback(
    db: AsyncSession,
    portfolio_id: int,
    target_date: Optional[date] = None,
    *,
    clock: Clock = SYSTEM_CLOCK,
    transactions: list[Transaction] | None = None,
) -> tuple[dict[str, Decimal], date | None]:
    valuations, effective_date = await get_fixed_income_valuations_with_coverage_fallback(
        db,
        portfolio_id,
        target_date,
        clock=clock,
        transactions=transactions,
    )
    invested = _money(sum((v.invested_amount for v in valuations), Decimal("0")))
    current = _money(sum((v.current_value for v in valuations), Decimal("0")))
    income = _money(current - invested)
    income_pct = _pct((income / invested * Decimal("100")) if invested > 0 else Decimal("0"))
    return {
        "invested_amount": invested,
        "current_value": current,
        "income_amount": income,
        "income_pct": income_pct,
    }, effective_date


async def get_fixed_income_principal_valuations(
    db: AsyncSession,
    portfolio_id: int,
    transactions: list[Transaction] | None = None,
) -> list[FixedIncomeValuation]:
    if transactions is None:
        txs = await _load_fixed_income_transactions(db, portfolio_id)
    else:
        txs = [tx for tx in transactions if tx.asset_type == RENDA_FIXA_TYPE]

    applications: list[FixedIncomeApplication] = []
    for tx in txs:
        if _is_buy(tx.operation):
            app = _application_from_buy(tx)
            if app.invested_amount > 0:
                applications.append(app)
        elif _is_sell(tx.operation):
            _apply_redemption(applications, tx)

    grouped: dict[FixedIncomeKey, dict[str, Decimal | int]] = {}
    for app in applications:
        if app.remaining_principal <= 0:
            continue
        if app.key not in grouped:
            grouped[app.key] = {"invested": Decimal("0"), "count": 0}
        grouped[app.key]["invested"] = (
            grouped[app.key]["invested"] + app.remaining_principal  # type: ignore[operator]
        )
        grouped[app.key]["count"] = int(grouped[app.key]["count"]) + 1

    result: list[FixedIncomeValuation] = []
    for key, values in grouped.items():
        invested = _money(values["invested"])  # type: ignore[arg-type]
        result.append(
            FixedIncomeValuation(
                key=key,
                invested_amount=invested,
                current_value=invested,
                income_amount=Decimal("0.00"),
                income_pct=Decimal("0.0000"),
                applications_count=int(values["count"]),
            )
        )

    result.sort(
        key=lambda item: (item.key.name, item.key.indexer, item.key.maturity or date.max)
    )
    return result


async def get_fixed_income_principal_totals(
    db: AsyncSession,
    portfolio_id: int,
    transactions: list[Transaction] | None = None,
) -> dict[str, Decimal]:
    valuations = await get_fixed_income_principal_valuations(
        db, portfolio_id, transactions=transactions
    )
    invested = _money(sum((v.invested_amount for v in valuations), Decimal("0")))
    return {
        "invested_amount": invested,
        "current_value": invested,
        "income_amount": Decimal("0.00"),
        "income_pct": Decimal("0.0000"),
    }


async def get_fixed_income_totals(
    db: AsyncSession,
    portfolio_id: int,
    target_date: Optional[date] = None,
) -> dict[str, Decimal]:
    valuations = await get_fixed_income_valuations(db, portfolio_id, target_date)
    invested = _money(sum((v.invested_amount for v in valuations), Decimal("0")))
    current = _money(sum((v.current_value for v in valuations), Decimal("0")))
    income = _money(current - invested)
    income_pct = _pct((income / invested * Decimal("100")) if invested > 0 else Decimal("0"))
    return {
        "invested_amount": invested,
        "current_value": current,
        "income_amount": income,
        "income_pct": income_pct,
    }


def valuation_to_position_payload(v: FixedIncomeValuation, position_id: int) -> dict:
    maturity = v.key.maturity.isoformat() if v.key.maturity else None
    ticker = v.key.name
    display_bits = [v.key.indexer]
    if v.key.rate_pct:
        display_bits.append(f"{v.key.rate_pct}%")
    if maturity:
        display_bits.append(f"venc. {maturity}")
    asset_label = " • ".join(display_bits) or "Renda Fixa"

    return {
        "id": position_id,
        "ticker": ticker,
        "asset_type": RENDA_FIXA_TYPE,
        "asset_label": asset_label,
        "quantity": 1.0,
        "average_price": float(v.invested_amount),
        "average_price_brl": float(v.invested_amount),
        "average_price_usd": None,
        "current_price": float(v.current_value),
        "current_price_brl": float(v.current_value),
        "current_price_usd": None,
        "current_value": float(v.current_value),
        "invested_value": float(v.invested_amount),
        "variation_value": float(v.income_amount),
        "variation_percent": float(v.income_pct),
        "allocation_pct": 0.0,
        "logo_url": None,
        "is_usd": False,
        "currency": "BRL",
        "applications_count": v.applications_count,
        "maturity_date": maturity,
        "indexer": v.key.indexer,
        "rate_pct": float(v.key.rate_pct),
    }
