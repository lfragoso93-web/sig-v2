"""Estágio canônico de Proventos globais do bootstrap do SGI v2."""
from __future__ import annotations

import logging
import os
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal
from app.integrations.b3_listed_companies import B3ListedCompaniesClient
from app.models.asset import Asset
from app.models.asset_dividend import AssetDividend
from app.models.asset_universe_membership import AssetUniverseMembership
from app.models.dividend_enums import DividendType
from app.models.transaction import Transaction
from app.services.dividend_deduplication_service import (
    _AGGREGATE_COMPONENT_GROUP_KEY,
    _CASH_EVENT_TYPES,
    EventSnapshot,
    filter_incoming_batch_aggregates,
    reconcile_incoming_event_against_existing,
)
from app.services.dividend_event_normalizer import (
    ParsedDividendEvent,
    parse_dividend_event,
)
from app.services.dividend_history_seed_service import seed_full_dividend_history
from app.services.dividend_ticker_policy import is_event_ticker
from app.services.dividend_type_service import normalize_dividend_type
from app.services.pre_prod_dividends_seed_contract import (
    validate_dividends_seed_identity,
)
from app.services.pre_prod_dividends_seed_providers import (
    StrictB3DividendProvider,
    StrictBrapiDividendProvider,
    StrictYahooDividendProvider,
    fetch_yahoo_dividend_history,
)
from app.services.pre_prod_dividends_seed_service import (
    run_pre_prod_dividends_seed,
)
from app.services.system_bootstrap_execution_context import (
    SystemBootstrapExecutionContext,
)

logger = logging.getLogger(__name__)

DIVIDENDS_BOOTSTRAP_AUTH_ENV = "SGI_BOOTSTRAP_ENABLE_DIVIDENDS"
DIVIDENDS_HISTORY_START_DATE = date(1970, 1, 1)
_ELIGIBLE_TYPES = (
    "ACAO",
    "FII",
    "ETF_NACIONAL",
    "BDR",
    "STOCK",
    "ETF_INTERNACIONAL",
)
_NATIONAL_TYPES = {"ACAO", "FII", "ETF_NACIONAL", "BDR"}

SeedRunner = Callable[..., Awaitable[object]]


class SystemBootstrapDividendsGateError(RuntimeError):
    """Indica que a execução real de Proventos continua bloqueada pela #226."""


def dividends_bootstrap_authorized() -> bool:
    """Retorna True somente para opt-in operacional explícito."""
    return os.getenv(DIVIDENDS_BOOTSTRAP_AUTH_ENV, "").strip().lower() == "true"


async def _collect_target_assets(db: AsyncSession) -> list[tuple[int, str, str]]:
    """Carrega ativos elegíveis presentes em transações ou no universo curado."""
    tx_tickers = select(func.upper(func.trim(Transaction.ticker))).distinct()
    uni_ids = select(AssetUniverseMembership.asset_id).distinct()

    rows = (
        await db.execute(
            select(Asset.id, Asset.ticker, Asset.asset_type)
            .where(
                Asset.asset_type.in_(_ELIGIBLE_TYPES),
                (func.upper(Asset.ticker).in_(tx_tickers))
                | (Asset.id.in_(uni_ids)),
            )
            .order_by(Asset.ticker)
        )
    ).all()

    result: list[tuple[int, str, str]] = []
    for asset_id, ticker, asset_type in rows:
        tk = str(ticker or "").strip().upper()
        at = str(asset_type or "").strip().upper()
        if not tk or " " in tk:
            continue
        if at in _NATIONAL_TYPES and not is_event_ticker(tk):
            continue
        result.append((int(asset_id), tk, at))
    return result


_STORAGE_QUANTUM = Decimal("0.00000001")
_SOURCE_PRECEDENCE = {"b3": 0, "brapi": 1, "yfinance_history": 5}


def _quantize_val(value: float | Decimal | None) -> Decimal | None:
    if value is None:
        return None
    return Decimal(str(value)).quantize(_STORAGE_QUANTUM, rounding=ROUND_HALF_UP)


def _precision_digits(value: Decimal) -> int:
    exp = value.normalize().as_tuple().exponent
    return max(0, -exp) if isinstance(exp, int) else 0


async def _upsert_parsed_events(
    db: AsyncSession,
    *,
    asset_id: int,
    asset_type: str = "",
    source: str,
    raw_rows: tuple[dict, ...],
    start_date: date,
    end_date: date,
) -> tuple[int, int, int]:
    """Reconcilia e persiste eventos de proventos sem criar duplicatas entre fontes."""
    window_start = start_date - timedelta(days=10)
    window_end = end_date + timedelta(days=10)
    existing_rows: list[AssetDividend] = list(
        (
            await db.execute(
                select(AssetDividend)
                .where(
                    AssetDividend.asset_id == asset_id,
                    AssetDividend.ex_date >= window_start,
                    AssetDividend.ex_date <= window_end,
                )
                .order_by(AssetDividend.ex_date.asc(), AssetDividend.id.asc())
            )
        )
        .scalars()
        .all()
    )

    created = 0
    updated = 0
    unchanged = 0
    deleted_shadowed = 0
    norm_source = source.strip().lower()

    # Pré-parse do lote inteiro para eliminar agregados redundantes da mesma fonte
    # e marcar os componentes irmãos antes da reconciliação par-a-par
    parsed_batch: list[
        tuple[int, dict, ParsedDividendEvent, DividendType, Decimal, EventSnapshot]
    ] = []
    for idx, raw_row in enumerate(raw_rows, start=1):
        parsed = parse_dividend_event(raw_row)
        if parsed is None:
            continue
        if not (start_date <= parsed.ex_date <= end_date):
            continue
        div_type = normalize_dividend_type(parsed.dividend_type)
        val_dec = _quantize_val(parsed.value_per_unit) or Decimal("0")
        payload_copy = dict(raw_row)
        snap = EventSnapshot(
            id=-idx,
            asset_id=asset_id,
            record_date=parsed.record_date,
            ex_date=parsed.ex_date,
            payment_date=parsed.payment_date,
            approved_on=parsed.approved_on,
            dividend_type=div_type,
            value_per_unit=val_dec,
            source=norm_source,
            raw_payload=payload_copy,
        )
        parsed_batch.append((-idx, payload_copy, parsed, div_type, val_dec, snap))

    batch_agg_ids, batch_comp_groups = filter_incoming_batch_aggregates(
        asset_id=asset_id,
        snapshots=[item[5] for item in parsed_batch],
    )

    for synth_id, payload_copy, parsed, div_type, val_dec, incoming in parsed_batch:
        if synth_id in batch_agg_ids:
            unchanged += 1
            continue
        if synth_id in batch_comp_groups:
            payload_copy[_AGGREGATE_COMPONENT_GROUP_KEY] = batch_comp_groups[synth_id]
            incoming = EventSnapshot(
                id=0,
                asset_id=asset_id,
                record_date=incoming.record_date,
                ex_date=incoming.ex_date,
                payment_date=incoming.payment_date,
                approved_on=incoming.approved_on,
                dividend_type=div_type,
                value_per_unit=val_dec,
                source=norm_source,
                raw_payload=payload_copy,
            )

        action, target_row, shadowed_yahoo = reconcile_incoming_event_against_existing(
            incoming=incoming,
            existing_rows=existing_rows,
            asset_type=asset_type,
        )

        if shadowed_yahoo:
            for yf_row in shadowed_yahoo:
                await db.delete(yf_row)
                existing_rows.remove(yf_row)
                deleted_shadowed += 1
            await db.flush()

        if action == "skip":
            unchanged += 1
            continue

        if action == "update" and target_row is not None:
            changed = False
            optional_fields = {
                "record_date": parsed.record_date,
                "payment_date": parsed.payment_date,
                "approved_on": parsed.approved_on,
                "gross_value_per_unit": _quantize_val(parsed.gross_value_per_unit),
                "factor": _quantize_val(parsed.factor),
                "complete_factor": _quantize_val(parsed.complete_factor),
                "isin_code": parsed.isin_code,
                "asset_issued": parsed.asset_issued,
                "related_to": parsed.related_to,
                "remarks": parsed.remarks,
            }
            target_val = _quantize_val(target_row.value_per_unit) or Decimal("0")
            target_src = str(target_row.source or "").strip().lower()
            incoming_rank = _SOURCE_PRECEDENCE.get(norm_source, 9)
            target_rank = _SOURCE_PRECEDENCE.get(target_src, 9)
            promoting_source = incoming_rank < target_rank

            # Verifica se o update causaria colisão na chave única física com outro registro
            next_ex = parsed.ex_date if promoting_source else target_row.ex_date
            next_record = (
                parsed.record_date
                if (promoting_source and parsed.record_date is not None)
                else (
                    target_row.record_date
                    if target_row.record_date is not None
                    else parsed.record_date
                )
            )
            next_payment = (
                parsed.payment_date
                if (promoting_source and parsed.payment_date is not None)
                else (
                    target_row.payment_date
                    if target_row.payment_date is not None
                    else parsed.payment_date
                )
            )
            current_type = normalize_dividend_type(target_row.dividend_type)
            next_type = (
                div_type
                if current_type is DividendType.OUTROS and div_type is not DividendType.OUTROS
                else current_type
            )
            should_update_val = (
                val_dec != target_val
                and incoming_rank <= target_rank
                and (
                    norm_source == target_src
                    or promoting_source
                    or _precision_digits(val_dec) > _precision_digits(target_val)
                )
            )
            next_val = val_dec if should_update_val else target_val
            next_key = (
                target_row.asset_id,
                next_ex,
                next_type,
                next_payment or next_ex,
                next_val,
            )
            collides = any(
                other is not target_row
                and (
                    other.asset_id,
                    other.ex_date,
                    normalize_dividend_type(other.dividend_type),
                    other.payment_date or other.ex_date,
                    _quantize_val(other.value_per_unit) or Decimal("0"),
                )
                == next_key
                for other in existing_rows
            )
            if not collides:
                if next_ex != target_row.ex_date:
                    target_row.ex_date = next_ex
                    changed = True
                if next_record != target_row.record_date:
                    target_row.record_date = next_record
                    changed = True
                if next_payment != target_row.payment_date:
                    target_row.payment_date = next_payment
                    changed = True
                for field_name, incoming_val in optional_fields.items():
                    if field_name in {"record_date", "payment_date"}:
                        continue
                    if incoming_val is not None and getattr(target_row, field_name) is None:
                        setattr(target_row, field_name, incoming_val)
                        changed = True
                if next_type != current_type:
                    target_row.dividend_type = next_type
                    changed = True
                if should_update_val:
                    target_row.value_per_unit = val_dec
                    changed = True
                if promoting_source:
                    target_row.source = norm_source
                    changed = True

            if synth_id in batch_comp_groups and incoming_rank <= target_rank:
                group_slot = batch_comp_groups[synth_id]
                existing_payload = (
                    dict(target_row.raw_payload)
                    if isinstance(target_row.raw_payload, dict)
                    else {}
                )
                existing_slot = existing_payload.get(_AGGREGATE_COMPONENT_GROUP_KEY)
                if (existing_slot is None or promoting_source) and existing_slot != group_slot:
                    existing_payload[_AGGREGATE_COMPONENT_GROUP_KEY] = group_slot
                    target_row.raw_payload = existing_payload
                    changed = True

            if changed:
                updated += 1
            else:
                unchanged += 1
            continue

        # action == "insert"
        new_key = (
            asset_id,
            parsed.ex_date,
            div_type,
            parsed.payment_date or parsed.ex_date,
            val_dec,
        )
        already_in_batch = any(
            (
                other.asset_id,
                other.ex_date,
                normalize_dividend_type(other.dividend_type),
                other.payment_date or other.ex_date,
                _quantize_val(other.value_per_unit) or Decimal("0"),
            )
            == new_key
            for other in existing_rows
        )
        if already_in_batch:
            unchanged += 1
            continue

        new_row = AssetDividend(
            asset_id=asset_id,
            record_date=parsed.record_date,
            ex_date=parsed.ex_date,
            payment_date=parsed.payment_date,
            approved_on=parsed.approved_on,
            value_per_unit=val_dec,
            gross_value_per_unit=_quantize_val(parsed.gross_value_per_unit),
            factor=_quantize_val(parsed.factor),
            complete_factor=_quantize_val(parsed.complete_factor),
            dividend_type=div_type,
            isin_code=parsed.isin_code,
            asset_issued=parsed.asset_issued,
            related_to=parsed.related_to,
            remarks=parsed.remarks,
            source=norm_source,
            raw_payload=payload_copy,
        )
        db.add(new_row)
        existing_rows.append(new_row)
        created += 1

    if created or updated or deleted_shadowed:
        await db.flush()
        await db.commit()
    return created, updated, unchanged


def _has_cash_events_in_window(
    raw_rows: tuple[dict, ...],
    start_date: date,
    end_date: date,
) -> bool:
    for raw_row in raw_rows:
        parsed = parse_dividend_event(raw_row)
        if parsed is None:
            continue
        if not (start_date <= parsed.ex_date <= end_date):
            continue
        if normalize_dividend_type(parsed.dividend_type) in _CASH_EVENT_TYPES:
            return True
    return False


async def _run_production_dividends_sync(
    *,
    db: AsyncSession,
    client: httpx.AsyncClient,
    start_date: date,
    end_date: date,
) -> str:
    targets = await _collect_target_assets(db)
    brapi_provider = StrictBrapiDividendProvider(client=client)
    b3_provider = StrictB3DividendProvider(
        client=B3ListedCompaniesClient(client=client)
    )

    total_created = 0
    total_updated = 0
    total_unchanged = 0

    for asset_id, ticker, asset_type in targets:
        had_authoritative_cash_rows = False

        if asset_type in _NATIONAL_TYPES:
            # 1. B3 oficial primeiro para Ações e BDRs
            if asset_type in {"ACAO", "BDR"}:
                try:
                    b3_res = await b3_provider(ticker, asset_type)
                    if b3_res.rows:
                        if _has_cash_events_in_window(b3_res.rows, start_date, end_date):
                            had_authoritative_cash_rows = True
                        c, upd, u = await _upsert_parsed_events(
                            db,
                            asset_id=asset_id,
                            asset_type=asset_type,
                            source="b3",
                            raw_rows=b3_res.rows,
                            start_date=start_date,
                            end_date=end_date,
                        )
                        total_created += c
                        total_updated += upd
                        total_unchanged += u
                except Exception as exc:
                    await db.rollback()
                    logger.debug("[dividends_bootstrap] B3 skip %s: %s", ticker, exc)

            # 2. BRAPI complementa payment_date ausentes ou classes sem cobertura B3 (FIIs/ETFs)
            try:
                brapi_res = await brapi_provider(ticker, asset_type)
                if brapi_res.rows:
                    if _has_cash_events_in_window(brapi_res.rows, start_date, end_date):
                        had_authoritative_cash_rows = True
                    c, upd, u = await _upsert_parsed_events(
                        db,
                        asset_id=asset_id,
                        asset_type=asset_type,
                        source="brapi",
                        raw_rows=brapi_res.rows,
                        start_date=start_date,
                        end_date=end_date,
                    )
                    total_created += c
                    total_updated += upd
                    total_unchanged += u
            except Exception as exc:
                await db.rollback()
                logger.debug("[dividends_bootstrap] BRAPI skip %s: %s", ticker, exc)

        # 3. Yahoo Finance apenas como fallback (ativos internacionais ou sem cobertura cash oficial)
        if asset_type not in _NATIONAL_TYPES or not had_authoritative_cash_rows:
            try:
                yf_inserted = await seed_full_dividend_history(
                    db,
                    ticker,
                    asset_type,
                    start_date=start_date,
                    end_date=end_date,
                )
                total_created += yf_inserted
            except Exception as exc:
                await db.rollback()
                logger.debug("[dividends_bootstrap] YF skip %s: %s", ticker, exc)

    cov_row = (
        await db.execute(
            select(
                func.min(AssetDividend.ex_date),
                func.max(AssetDividend.ex_date),
                func.count(func.distinct(AssetDividend.asset_id)),
            )
        )
    ).one()
    first_ex, last_ex, assets_with_events = cov_row

    return (
        f"schema=pre-prod-dividends-seed.v2 "
        f"coverage={first_ex}..{last_ex} "
        f"assets_with_events={int(assets_with_events or 0)} "
        f"created={total_created} "
        f"updated={total_updated} "
        f"unchanged={total_unchanged}"
    )


async def run_system_bootstrap_dividends_stage(
    context: SystemBootstrapExecutionContext,
    *,
    end_date: date | None = None,
    start_date: date = DIVIDENDS_HISTORY_START_DATE,
    authorized: bool | None = None,
    allow_production_branch: bool = False,
    seed_runner: SeedRunner = run_pre_prod_dividends_seed,
) -> str:
    """Reconstrói o catálogo global de Proventos sob o gate operacional #226."""

    is_authorized = (
        dividends_bootstrap_authorized() if authorized is None else authorized
    )
    if not is_authorized:
        raise SystemBootstrapDividendsGateError(
            "estágio de Proventos bloqueado pela #226; "
            f"configure {DIVIDENDS_BOOTSTRAP_AUTH_ENV}=true somente na janela autorizada"
        )

    if context.branch == "main" and not allow_production_branch:
        raise SystemBootstrapDividendsGateError(
            "execucao recorrente em main exige allow_production_branch explicito"
        )
    validate_dividends_seed_identity(
        run_id=context.run_id,
        branch=context.branch,
        commit_sha=context.commit_sha,
        allow_production_branch=allow_production_branch,
    )
    target_end = end_date or datetime.now(UTC).date()

    async with (
        AsyncSessionLocal() as db,
        httpx.AsyncClient(timeout=30.0) as client,
    ):
        if seed_runner is run_pre_prod_dividends_seed:
            return await _run_production_dividends_sync(
                db=db,
                client=client,
                start_date=start_date,
                end_date=target_end,
            )

        result = await seed_runner(
            run_id=context.run_id,
            branch=context.branch,
            commit_sha=context.commit_sha,
            start_date=start_date,
            end_date=target_end,
            db=db,
            providers=(
                StrictBrapiDividendProvider(client=client),
                StrictB3DividendProvider(
                    client=B3ListedCompaniesClient(client=client)
                ),
                StrictYahooDividendProvider(
                    history_fetcher=fetch_yahoo_dividend_history
                ),
            ),
        )

    if not result.ok:
        raise RuntimeError("estágio de Proventos concluiu com achados bloqueantes")

    coverage = result.coverage
    persistence = result.global_persistence
    return (
        f"schema={result.schema_version} "
        f"coverage={coverage.first_ex_date}..{coverage.last_ex_date} "
        f"assets_with_events={coverage.assets_with_events} "
        f"created={persistence.get('created', 0)} "
        f"updated={persistence.get('updated', 0)} "
        f"unchanged={persistence.get('unchanged', 0)}"
    )
