"""Auditoria e deduplicação canônica de proventos globais (`asset_dividends`).

Mantém uma única política conservadora compartilhada entre:
- a ingestão incremental diária (`system_bootstrap_dividends_stage.py`);
- a auditoria read-only e limpeza controlada de registros legados duplicados.

Regras preservadas rigorosamente (zero falsos positivos):
- Dividendo + JCP na mesma data-ex permanecem separados;
- Parcelas distintas na mesma data-ex com datas de pagamento diferentes (>5 dias)
  permanecem separadas (ex.: Parcela 1 em maio e Parcela 2 em junho na PETR4);
- Provento ordinário + extraordinário no mesmo dia com valores substancialmente
  distintos (>5%) permanecem separados;
- Rendimento + Amortização de FII permanecem separados.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Iterable, Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset import Asset
from app.models.asset_dividend import AssetDividend
from app.models.dividend_enums import DividendType
from app.models.transaction import Transaction
from app.services.dividend_type_service import normalize_dividend_type
from app.services.pre_prod_dividends_seed_providers import expected_b3_share_classes

_AUTHORITATIVE_SOURCES = frozenset({"b3", "brapi"})
_FALLBACK_SOURCES = frozenset({"yfinance_history", "yfinance", "yahoo"})
_CASH_EVENT_TYPES = frozenset(
    {
        DividendType.DIVIDENDO,
        DividendType.JCP,
        DividendType.RENDIMENTO,
        DividendType.AMORTIZACAO,
    }
)
_STORAGE_QUANTUM = Decimal("0.00000001")
_ABS_VALUE_TOLERANCE = Decimal("0.0005")
_REL_VALUE_TOLERANCE = Decimal("0.05")
_AGGREGATE_TOLERANCE = Decimal("0.0005")
_CROSS_SOURCE_EX_DAY_WINDOW = 4
_CROSS_SOURCE_PAY_DAY_WINDOW = 5
_YAHOO_SHADOW_DAY_WINDOW = 7

_SOURCE_RANK = {
    "b3": 0,
    "brapi": 1,
    "yfinance_history": 5,
    "yfinance": 5,
    "yahoo": 5,
}

_MERGEABLE_METADATA_FIELDS = (
    "record_date",
    "payment_date",
    "approved_on",
    "gross_value_per_unit",
    "factor",
    "complete_factor",
    "isin_code",
    "asset_issued",
    "related_to",
    "remarks",
)


_AGGREGATE_COMPONENT_GROUP_KEY = "canonicalAggregateComponentGroup"


def _aggregate_component_group_and_slot(
    raw_payload: dict[str, Any] | None,
) -> tuple[str, str] | None:
    if not isinstance(raw_payload, dict):
        return None
    val = raw_payload.get(_AGGREGATE_COMPONENT_GROUP_KEY)
    if not val:
        return None
    text = str(val)
    if "#" in text:
        group, slot = text.rsplit("#", 1)
        return group, slot
    return text, ""


def _norm_source(source: str | None) -> str:
    return str(source or "").strip().lower()


def _enum_dividend_type(value: object) -> DividendType:
    if isinstance(value, DividendType):
        return value
    return normalize_dividend_type(str(value or ""))


def _as_decimal(value: object) -> Decimal:
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value or 0))


def _quantize_storage(value: Decimal) -> Decimal:
    return value.quantize(_STORAGE_QUANTUM, rounding=ROUND_HALF_UP)


def _decimal_precision_digits(value: Decimal) -> int:
    normalized = value.normalize()
    exponent = normalized.as_tuple().exponent
    if not isinstance(exponent, int):
        return 0
    return max(0, -exponent)


def _values_within_tolerance(
    left: Decimal,
    right: Decimal,
    *,
    rel_tol: Decimal = _REL_VALUE_TOLERANCE,
    abs_tol: Decimal = _ABS_VALUE_TOLERANCE,
) -> bool:
    max_val = max(abs(left), abs(right))
    if max_val == 0:
        return True
    return abs(left - right) <= max(abs_tol, max_val * rel_tol)


def _compatible_dividend_types(
    left: DividendType,
    right: DividendType,
    *,
    asset_type: str,
) -> bool:
    if left == right:
        return True
    if asset_type.strip().upper() == "FII":
        return {left, right} <= {DividendType.DIVIDENDO, DividendType.RENDIMENTO}
    return False


def is_wrong_b3_share_class(
    *,
    ticker: str,
    asset_type: str,
    source: str | None,
    raw_payload: dict[str, Any] | None,
) -> bool:
    """Detecta linha da B3 pertencente a outra classe acionária (ex.: ON/PN em Unit *11)."""
    if _norm_source(source) != "b3":
        return False
    expected = expected_b3_share_classes(ticker, asset_type)
    if not expected or not isinstance(raw_payload, dict):
        return False
    row_class = str(raw_payload.get("typeStock") or "").strip().upper()
    if not row_class:
        return False
    return row_class not in expected


def reclassified_dividend_type(
    current_type: DividendType | str,
    raw_payload: dict[str, Any] | None,
    *,
    asset_type: str = "",
) -> DividendType:
    """Corrige classificação legada `OUTROS` quando o payload identifica o tipo real."""
    current = _enum_dividend_type(current_type)
    if current is not DividendType.OUTROS or not isinstance(raw_payload, dict):
        return current
    raw_label = (
        raw_payload.get("label")
        or raw_payload.get("corporateAction")
        or raw_payload.get("type")
        or raw_payload.get("dividendType")
    )
    raw_category = raw_payload.get("eventCategory") or (
        "fii" if asset_type.strip().upper() == "FII" else None
    )
    inferred = normalize_dividend_type(
        str(raw_label) if raw_label is not None else None,
        str(raw_category) if raw_category is not None else None,
    )
    return inferred if inferred is not DividendType.OUTROS else current


@dataclass(frozen=True)
class EventSnapshot:
    """Visão imutável de um evento de provento para classificação e reconciliação."""

    id: int
    asset_id: int
    record_date: date | None
    ex_date: date
    payment_date: date | None
    approved_on: date | None
    dividend_type: DividendType
    value_per_unit: Decimal
    source: str
    raw_payload: dict[str, Any] | None = None

    @classmethod
    def from_orm(
        cls,
        row: AssetDividend,
        *,
        asset_type: str = "",
    ) -> "EventSnapshot":
        payload = row.raw_payload if isinstance(row.raw_payload, dict) else None
        effective_type = reclassified_dividend_type(
            row.dividend_type,
            payload,
            asset_type=asset_type,
        )
        return cls(
            id=int(row.id or 0),
            asset_id=int(row.asset_id),
            record_date=row.record_date,
            ex_date=row.ex_date,
            payment_date=row.payment_date,
            approved_on=row.approved_on,
            dividend_type=effective_type,
            value_per_unit=_quantize_storage(_as_decimal(row.value_per_unit)),
            source=_norm_source(row.source),
            raw_payload=payload,
        )


def _dates_close_for_event(left: EventSnapshot, right: EventSnapshot, max_days: int) -> bool:
    if left.record_date and right.record_date and left.record_date == right.record_date:
        return True
    if abs((left.ex_date - right.ex_date).days) <= max_days:
        return True
    if left.record_date and abs((left.record_date - right.ex_date).days) <= max_days:
        return True
    if right.record_date and abs((right.record_date - left.ex_date).days) <= max_days:
        return True
    return False


def is_yahoo_shadowed_by_authoritative(
    candidate: EventSnapshot,
    authoritative_events: Sequence[EventSnapshot],
) -> bool:
    """Verifica se uma linha `yfinance_history` já está coberta por evento cash oficial B3/BRAPI."""
    if candidate.source not in _FALLBACK_SOURCES:
        return False
    if candidate.dividend_type not in _CASH_EVENT_TYPES:
        return False
    for auth in authoritative_events:
        if auth.source not in _AUTHORITATIVE_SOURCES:
            continue
        if auth.dividend_type not in _CASH_EVENT_TYPES:
            continue
        if _dates_close_for_event(candidate, auth, _YAHOO_SHADOW_DAY_WINDOW):
            return True
    return False


def match_duplicate_pair(
    left: EventSnapshot,
    right: EventSnapshot,
    *,
    asset_type: str,
) -> str | None:
    """Retorna o motivo de duplicidade entre dois eventos do mesmo ativo, ou ``None``."""
    if left.asset_id != right.asset_id:
        return None

    # Fallback Yahoo cash vs fonte autoritativa cash no mesmo intervalo de data-ex/data-com
    if (
        left.source in _FALLBACK_SOURCES and right.source in _AUTHORITATIVE_SOURCES
    ) or (
        right.source in _FALLBACK_SOURCES and left.source in _AUTHORITATIVE_SOURCES
    ):
        if (
            left.dividend_type in _CASH_EVENT_TYPES
            and right.dividend_type in _CASH_EVENT_TYPES
            and _dates_close_for_event(left, right, _YAHOO_SHADOW_DAY_WINDOW)
        ):
            return "yahoo_shadowed_by_authoritative"
        return None

    if not _compatible_dividend_types(
        left.dividend_type,
        right.dividend_type,
        asset_type=asset_type,
    ):
        return None

    # Duplicata entre fontes autoritativas distintas (ex.: b3 vs brapi)
    if left.source != right.source:
        left_comp = _aggregate_component_group_and_slot(left.raw_payload)
        right_comp = _aggregate_component_group_and_slot(right.raw_payload)
        if (
            left_comp is not None
            and right_comp is not None
            and left_comp[0] == right_comp[0]
            and left_comp[1] != right_comp[1]
        ):
            return None
        if not _dates_close_for_event(left, right, _CROSS_SOURCE_EX_DAY_WINDOW):
            return None
        if (
            left.payment_date is not None
            and right.payment_date is not None
            and abs((left.payment_date - right.payment_date).days)
            > _CROSS_SOURCE_PAY_DAY_WINDOW
        ):
            return None
        if not _values_within_tolerance(left.value_per_unit, right.value_per_unit):
            return None
        return "cross_source_duplicate"

    # Mesma fonte: somente quando mesma data-ex ou mesma data-com confirmada
    same_event_date = left.ex_date == right.ex_date or (
        left.record_date is not None
        and right.record_date is not None
        and left.record_date == right.record_date
    )
    if not same_event_date:
        return None

    approvals_compatible = (
        left.approved_on is None
        or right.approved_on is None
        or left.approved_on == right.approved_on
    )
    if not approvals_compatible:
        return None

    # Caso 1: registro preliminar sem payment_date duplicado por registro já confirmado
    if (left.payment_date is None) != (right.payment_date is None):
        if _values_within_tolerance(left.value_per_unit, right.value_per_unit):
            return "same_source_payment_date_confirmed"
        return None

    # Caso 2: ambos têm exatamente a mesma payment_date (ou ambos None),
    # approved_on compatível e valor alterado dentro da faixa de atualização Selic/precisão
    if left.payment_date == right.payment_date:
        left_comp = _aggregate_component_group_and_slot(left.raw_payload)
        right_comp = _aggregate_component_group_and_slot(right.raw_payload)
        if (
            left_comp is not None
            and right_comp is not None
            and left_comp[0] == right_comp[0]
            and left_comp[1] != right_comp[1]
        ):
            return None
        if _values_within_tolerance(
            left.value_per_unit,
            right.value_per_unit,
        ):
            return "same_source_value_updated"

    return None


def _survivor_rank(item: EventSnapshot) -> tuple:
    """Chave de ordenação ascendente: menor tupla = melhor registro canônico."""
    is_fallback = 1 if item.source in _FALLBACK_SOURCES else 0
    source_rank = _SOURCE_RANK.get(item.source, 9)
    # Yahoo grava payment_date=ex_date artificialmente; não premiar isso como data real
    has_real_payment = 0 if (item.payment_date is not None and not is_fallback) else 1
    has_record_date = 0 if item.record_date is not None else 1
    has_approved_on = 0 if item.approved_on is not None else 1
    precision_rank = -_decimal_precision_digits(item.value_per_unit)
    # Em empate dentro da mesma fonte (ex.: atualização Selic posterior), prefere o id mais recente
    newest_rank = -item.id
    return (
        is_fallback,
        source_rank,
        has_real_payment,
        has_record_date,
        has_approved_on,
        precision_rank,
        newest_rank,
    )


def _cluster_anchor_rank(item: EventSnapshot) -> tuple:
    """Ordenação para ancoragem de clusters: registros com data de pagamento real primeiro."""
    is_fallback = 1 if item.source in _FALLBACK_SOURCES else 0
    has_real_payment = 0 if (item.payment_date is not None and not is_fallback) else 1
    return (has_real_payment, _survivor_rank(item))


def _find_same_source_aggregate_ids(
    events: Sequence[EventSnapshot],
) -> tuple[set[int], set[tuple[int, int]]]:
    """Identifica linhas agregadas redundantes e protege seus componentes irmãos."""
    grouped: dict[tuple, list[EventSnapshot]] = defaultdict(list)
    for event in events:
        if event.source not in _AUTHORITATIVE_SOURCES:
            continue
        key = (
            event.source,
            event.ex_date,
            event.dividend_type,
            event.record_date,
            event.payment_date,
        )
        grouped[key].append(event)

    aggregate_ids: set[int] = set()
    protected_component_pairs: set[tuple[int, int]] = set()
    for group in grouped.values():
        if len(group) != 3:
            continue
        no_approval = [e for e in group if e.approved_on is None]
        if len(no_approval) != 1:
            continue
        aggregate = no_approval[0]
        components = [e for e in group if e.id != aggregate.id]
        approvals = {e.approved_on for e in components}
        if len(approvals) != 1 or None in approvals:
            continue
        comp_sum = sum((e.value_per_unit for e in components), Decimal(0))
        if abs(comp_sum - aggregate.value_per_unit) <= _AGGREGATE_TOLERANCE:
            aggregate_ids.add(aggregate.id)
            if len(components) == 2:
                pair = (
                    min(components[0].id, components[1].id),
                    max(components[0].id, components[1].id),
                )
                protected_component_pairs.add(pair)
    return aggregate_ids, protected_component_pairs


def filter_incoming_batch_aggregates(
    *,
    asset_id: int,
    snapshots: Sequence[EventSnapshot],
) -> tuple[set[int], dict[int, str]]:
    """Detecta agregados redundantes no lote entrante e marca seus componentes irmãos com slot."""
    aggregate_ids, protected_pairs = _find_same_source_aggregate_ids(snapshots)
    snap_by_id = {s.id: s for s in snapshots}
    component_groups: dict[int, str] = {}
    for left_id, right_id in protected_pairs:
        left_snap = snap_by_id.get(left_id)
        right_snap = snap_by_id.get(right_id)
        if left_snap is None or right_snap is None:
            continue
        ordered_pair = sorted(
            (left_snap, right_snap),
            key=lambda s: (s.value_per_unit, s.id),
        )
        sample = ordered_pair[0]
        pay_tag = (sample.payment_date or sample.ex_date).isoformat()
        group_tag = (
            f"agg:{asset_id}:{sample.ex_date.isoformat()}:"
            f"{sample.dividend_type.value}:{pay_tag}"
        )
        component_groups[ordered_pair[0].id] = f"{group_tag}#0"
        component_groups[ordered_pair[1].id] = f"{group_tag}#1"
    return aggregate_ids, component_groups


@dataclass
class AssetDeduplicationPlan:
    asset_id: int
    ticker: str
    asset_type: str
    delete_ids: dict[int, str]
    merge_into: dict[int, list[int]]
    reclassify_ids: dict[int, DividendType]
    protected_component_groups: dict[int, str]
    samples: list[dict[str, Any]]


def plan_asset_dividend_deduplication(
    *,
    asset_id: int,
    ticker: str,
    asset_type: str,
    rows: Sequence[AssetDividend],
) -> AssetDeduplicationPlan:
    """Planeja de forma pura e determinística a limpeza de duplicatas de um ativo."""
    row_by_id = {int(row.id): row for row in rows}
    snapshots = [EventSnapshot.from_orm(row, asset_type=asset_type) for row in rows]

    delete_ids: dict[int, str] = {}
    merge_into: dict[int, list[int]] = defaultdict(list)
    reclassify_ids: dict[int, DividendType] = {}
    samples: list[dict[str, Any]] = []

    # 1. Reclassificação de registros legados OUTROS -> JCP/DIVIDENDO/etc.
    for row, snap in zip(rows, snapshots):
        current = _enum_dividend_type(row.dividend_type)
        if snap.dividend_type != current:
            reclassify_ids[snap.id] = snap.dividend_type

    # 2. Remoção imediata de linhas da B3 com classe acionária incompatível (ex.: ON/PN em Unit *11)
    active: list[EventSnapshot] = []
    for snap in snapshots:
        if is_wrong_b3_share_class(
            ticker=ticker,
            asset_type=asset_type,
            source=snap.source,
            raw_payload=snap.raw_payload,
        ):
            delete_ids[snap.id] = "b3_wrong_share_class"
            samples.append(
                {
                    "ticker": ticker,
                    "reason": "b3_wrong_share_class",
                    "deleted_id": snap.id,
                    "kept_id": None,
                    "ex_date": snap.ex_date.isoformat(),
                    "payment_date": snap.payment_date.isoformat() if snap.payment_date else None,
                    "dividend_type": snap.dividend_type.value,
                    "value_per_unit": float(snap.value_per_unit),
                    "source": snap.source,
                    "type_stock": (snap.raw_payload or {}).get("typeStock"),
                }
            )
            continue
        active.append(snap)

    # 3. Remoção de linhas agregadas redundantes da mesma fonte
    aggregate_ids, protected_component_pairs = _find_same_source_aggregate_ids(active)
    snap_by_id_active = {s.id: s for s in active}
    protected_component_groups: dict[int, str] = {}
    for left_id, right_id in protected_component_pairs:
        left_snap = snap_by_id_active.get(left_id)
        right_snap = snap_by_id_active.get(right_id)
        if left_snap is None or right_snap is None:
            continue
        ordered_pair = sorted(
            (left_snap, right_snap),
            key=lambda s: (s.value_per_unit, s.id),
        )
        sample = ordered_pair[0]
        pay_tag = (sample.payment_date or sample.ex_date).isoformat()
        group_tag = (
            f"agg:{asset_id}:{sample.ex_date.isoformat()}:"
            f"{sample.dividend_type.value}:{pay_tag}"
        )
        protected_component_groups[ordered_pair[0].id] = f"{group_tag}#0"
        protected_component_groups[ordered_pair[1].id] = f"{group_tag}#1"
    if aggregate_ids:
        remaining: list[EventSnapshot] = []
        for snap in active:
            if snap.id in aggregate_ids:
                delete_ids[snap.id] = "same_source_aggregate_duplicate"
                samples.append(
                    {
                        "ticker": ticker,
                        "reason": "same_source_aggregate_duplicate",
                        "deleted_id": snap.id,
                        "kept_id": None,
                        "ex_date": snap.ex_date.isoformat(),
                        "payment_date": snap.payment_date.isoformat() if snap.payment_date else None,
                        "dividend_type": snap.dividend_type.value,
                        "value_per_unit": float(snap.value_per_unit),
                        "source": snap.source,
                    }
                )
            else:
                remaining.append(snap)
        active = remaining

    # 4. Remoção de linhas `yfinance_history` cobertas por eventos oficiais B3/BRAPI
    authoritative = [s for s in active if s.source in _AUTHORITATIVE_SOURCES]
    non_shadowed: list[EventSnapshot] = []
    for snap in active:
        if is_yahoo_shadowed_by_authoritative(snap, authoritative):
            delete_ids[snap.id] = "yahoo_shadowed_by_authoritative"
            samples.append(
                {
                    "ticker": ticker,
                    "reason": "yahoo_shadowed_by_authoritative",
                    "deleted_id": snap.id,
                    "kept_id": None,
                    "ex_date": snap.ex_date.isoformat(),
                    "payment_date": snap.payment_date.isoformat() if snap.payment_date else None,
                    "dividend_type": snap.dividend_type.value,
                    "value_per_unit": float(snap.value_per_unit),
                    "source": snap.source,
                }
            )
            continue
        non_shadowed.append(snap)

    # 5. Agrupamento conservador em cliques (sem transitividade):
    #    ordena por prioridade de sobrevivente (registros datados oficiais primeiro) e
    #    só agrupa um evento em um cluster se ele for compatível com TODOS os membros
    #    já presentes no cluster. Se um registro sem payment_date casar com múltiplas
    #    parcelas distintas, resolve 1-para-1 em um único cluster sem jamais fundir
    #    parcelas legítimas entre si.
    ranked_all = sorted(non_shadowed, key=_cluster_anchor_rank)
    clusters_list: list[list[EventSnapshot]] = []
    cluster_reasons: dict[tuple[int, int], str] = {}

    for snap in ranked_all:
        compatible_indices: list[int] = []
        matched_reasons_by_idx: dict[int, str] = {}
        for idx, members in enumerate(clusters_list):
            reasons_for_members: list[str] = []
            all_compatible = True
            for member in members:
                if (min(member.id, snap.id), max(member.id, snap.id)) in protected_component_pairs:
                    all_compatible = False
                    break
                if abs((snap.ex_date - member.ex_date).days) > _YAHOO_SHADOW_DAY_WINDOW:
                    all_compatible = False
                    break
                reason = match_duplicate_pair(member, snap, asset_type=asset_type)
                if reason is None:
                    all_compatible = False
                    break
                reasons_for_members.append(reason)
            if all_compatible and reasons_for_members:
                compatible_indices.append(idx)
                matched_reasons_by_idx[idx] = reasons_for_members[0]

        if not compatible_indices:
            clusters_list.append([snap])
            continue

        # Se compatível com mais de um cluster (ex.: linha B3 sem payment_date frente a
        # 2 parcelas BRAPI com datas de pagamento distintas), escolhe 1-para-1 o primeiro
        # cluster que ainda não contenha registro da mesma fonte; se todos já tiverem,
        # mantém separado para evitar falsa exclusão.
        target_idx: int | None = None
        if len(compatible_indices) == 1:
            target_idx = compatible_indices[0]
        else:
            for idx in compatible_indices:
                if all(m.source != snap.source for m in clusters_list[idx]):
                    target_idx = idx
                    break

        if target_idx is None:
            clusters_list.append([snap])
            continue

        head_id = clusters_list[target_idx][0].id
        clusters_list[target_idx].append(snap)
        cluster_reasons[(min(head_id, snap.id), max(head_id, snap.id))] = (
            matched_reasons_by_idx[target_idx]
        )

    for cluster in clusters_list:
        if len(cluster) < 2:
            continue
        ranked = sorted(cluster, key=_survivor_rank)
        survivor = ranked[0]
        losers = ranked[1:]
        for loser in losers:
            reason = (
                cluster_reasons.get((min(survivor.id, loser.id), max(survivor.id, loser.id)))
                or "cross_source_duplicate"
            )
            delete_ids[loser.id] = reason
            merge_into[survivor.id].append(loser.id)
            samples.append(
                {
                    "ticker": ticker,
                    "reason": reason,
                    "deleted_id": loser.id,
                    "deleted_source": loser.source,
                    "deleted_ex_date": loser.ex_date.isoformat(),
                    "deleted_payment_date": (
                        loser.payment_date.isoformat() if loser.payment_date else None
                    ),
                    "deleted_value": float(loser.value_per_unit),
                    "kept_id": survivor.id,
                    "kept_source": survivor.source,
                    "kept_ex_date": survivor.ex_date.isoformat(),
                    "kept_payment_date": (
                        survivor.payment_date.isoformat()
                        if survivor.payment_date
                        else None
                    ),
                    "kept_value": float(survivor.value_per_unit),
                    "dividend_type": survivor.dividend_type.value,
                }
            )

    # Remover reclassificações de linhas que já serão deletadas
    for del_id in delete_ids:
        reclassify_ids.pop(del_id, None)

    # Garantir que nenhum survivor atualizado colida na chave única física
    # (se dois survivors produzirem a mesma chave física após reclassificação/merge,
    # absorve o de menor prioridade)
    seen_physical: dict[tuple, EventSnapshot] = {}
    for snap in sorted(non_shadowed, key=_survivor_rank):
        if snap.id in delete_ids:
            continue
        eff_pay = snap.payment_date
        for loser_id in merge_into.get(snap.id, ()):
            loser_row = row_by_id.get(loser_id)
            if eff_pay is None and loser_row and loser_row.payment_date is not None:
                if _norm_source(loser_row.source) not in _FALLBACK_SOURCES:
                    eff_pay = loser_row.payment_date
        phys_key = (
            snap.asset_id,
            snap.ex_date,
            snap.dividend_type,
            eff_pay or snap.ex_date,
            snap.value_per_unit,
        )
        prior = seen_physical.get(phys_key)
        if prior is not None:
            delete_ids[snap.id] = "post_reclassify_identity_collision"
            merge_into[prior.id].append(snap.id)
            reclassify_ids.pop(snap.id, None)
        else:
            seen_physical[phys_key] = snap

    return AssetDeduplicationPlan(
        asset_id=asset_id,
        ticker=ticker,
        asset_type=asset_type,
        delete_ids=delete_ids,
        merge_into=dict(merge_into),
        reclassify_ids=reclassify_ids,
        protected_component_groups=protected_component_groups,
        samples=samples,
    )


def _extract_mergeable_metadata(loser: AssetDividend) -> dict[str, Any]:
    loser_is_fallback = _norm_source(loser.source) in _FALLBACK_SOURCES
    extracted: dict[str, Any] = {}
    for field in _MERGEABLE_METADATA_FIELDS:
        if loser_is_fallback and field == "payment_date":
            continue
        val = getattr(loser, field, None)
        if val is not None:
            extracted[field] = val
    return extracted


def _apply_merged_metadata(
    survivor: AssetDividend,
    metadata_list: Iterable[dict[str, Any]],
) -> bool:
    """Preenche metadados ausentes no registro vencedor a partir de snapshots dos duplicados."""
    changed = False
    for meta in metadata_list:
        for field, incoming in meta.items():
            if incoming is None:
                continue
            current = getattr(survivor, field, None)
            if current is None:
                setattr(survivor, field, incoming)
                changed = True
    return changed


async def _find_affected_portfolio_ids(
    db: AsyncSession,
    tickers: Iterable[str],
) -> list[int]:
    normalized = sorted({t.strip().upper() for t in tickers if t})
    if not normalized:
        return []
    result = await db.execute(
        select(Transaction.portfolio_id)
        .where(func.upper(func.trim(Transaction.ticker)).in_(normalized))
        .distinct()
        .order_by(Transaction.portfolio_id)
    )
    return [int(pid) for pid in result.scalars().all()]


async def _detect_duplicate_asset_tickers(db: AsyncSession) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(
                func.upper(func.trim(Asset.ticker)).label("ticker"),
                func.count(Asset.id).label("cnt"),
            )
            .group_by(func.upper(func.trim(Asset.ticker)))
            .having(func.count(Asset.id) > 1)
            .order_by(func.count(Asset.id).desc())
        )
    ).all()
    return [{"ticker": str(r.ticker), "asset_rows": int(r.cnt)} for r in rows]


async def audit_duplicate_dividends(
    db: AsyncSession,
    *,
    ticker: str | None = None,
    sample_limit: int = 40,
) -> dict[str, Any]:
    """Auditoria 100% read-only de proventos duplicados em `asset_dividends`."""
    stmt = (
        select(AssetDividend, Asset.ticker, Asset.asset_type)
        .join(Asset, Asset.id == AssetDividend.asset_id)
        .order_by(Asset.ticker.asc(), AssetDividend.ex_date.asc(), AssetDividend.id.asc())
    )
    if ticker:
        stmt = stmt.where(func.upper(func.trim(Asset.ticker)) == ticker.strip().upper())

    all_rows = (await db.execute(stmt)).all()
    by_asset: dict[int, tuple[str, str, list[AssetDividend]]] = {}
    for div_row, asset_ticker, asset_type in all_rows:
        tk = str(asset_ticker or "").strip().upper()
        at = str(asset_type or "").strip().upper()
        entry = by_asset.get(int(div_row.asset_id))
        if entry is None:
            by_asset[int(div_row.asset_id)] = (tk, at, [div_row])
        else:
            entry[2].append(div_row)

    total_delete = 0
    total_reclassify = 0
    reasons_count: dict[str, int] = defaultdict(int)
    per_ticker: list[dict[str, Any]] = []
    samples: list[dict[str, Any]] = []
    affected_tickers: set[str] = set()

    for asset_id, (tk, at, rows) in by_asset.items():
        plan = plan_asset_dividend_deduplication(
            asset_id=asset_id,
            ticker=tk,
            asset_type=at,
            rows=rows,
        )
        if not plan.delete_ids and not plan.reclassify_ids:
            continue
        affected_tickers.add(tk)
        total_delete += len(plan.delete_ids)
        total_reclassify += len(plan.reclassify_ids)
        ticker_reasons: dict[str, int] = defaultdict(int)
        for reason in plan.delete_ids.values():
            reasons_count[reason] += 1
            ticker_reasons[reason] += 1
        per_ticker.append(
            {
                "asset_id": asset_id,
                "ticker": tk,
                "asset_type": at,
                "total_events_before": len(rows),
                "duplicates_to_delete": len(plan.delete_ids),
                "rows_to_reclassify": len(plan.reclassify_ids),
                "total_events_after": len(rows) - len(plan.delete_ids),
                "reasons": dict(ticker_reasons),
            }
        )
        for sample in plan.samples:
            if len(samples) < sample_limit:
                samples.append(sample)

    per_ticker.sort(
        key=lambda item: (-item["duplicates_to_delete"], item["ticker"])
    )
    affected_portfolios = await _find_affected_portfolio_ids(db, affected_tickers)
    duplicate_asset_tickers = await _detect_duplicate_asset_tickers(db)

    return {
        "dry_run": True,
        "filter_ticker": ticker.strip().upper() if ticker else None,
        "total_asset_dividends_scanned": len(all_rows),
        "assets_scanned": len(by_asset),
        "affected_assets_count": len(per_ticker),
        "rows_to_delete": total_delete,
        "rows_to_reclassify": total_reclassify,
        "reasons_breakdown": dict(reasons_count),
        "affected_portfolio_ids": affected_portfolios,
        "duplicate_asset_tickers": duplicate_asset_tickers,
        "per_ticker": per_ticker,
        "samples": samples,
    }


async def cleanup_duplicate_dividends(
    db: AsyncSession,
    *,
    dry_run: bool = True,
    ticker: str | None = None,
    sample_limit: int = 40,
) -> dict[str, Any]:
    """Remove duplicatas de `asset_dividends` preservando metadados canônicos.

    Por segurança operacional, ``dry_run=True`` é o padrão e não efetua escrita.
    """
    if dry_run:
        return await audit_duplicate_dividends(
            db,
            ticker=ticker,
            sample_limit=sample_limit,
        )

    stmt = (
        select(AssetDividend, Asset.ticker, Asset.asset_type)
        .join(Asset, Asset.id == AssetDividend.asset_id)
        .order_by(Asset.ticker.asc(), AssetDividend.ex_date.asc(), AssetDividend.id.asc())
    )
    if ticker:
        stmt = stmt.where(func.upper(func.trim(Asset.ticker)) == ticker.strip().upper())

    all_rows = (await db.execute(stmt)).all()
    by_asset: dict[int, tuple[str, str, list[AssetDividend]]] = {}
    for div_row, asset_ticker, asset_type in all_rows:
        tk = str(asset_ticker or "").strip().upper()
        at = str(asset_type or "").strip().upper()
        entry = by_asset.get(int(div_row.asset_id))
        if entry is None:
            by_asset[int(div_row.asset_id)] = (tk, at, [div_row])
        else:
            entry[2].append(div_row)

    deleted_count = 0
    reclassified_count = 0
    metadata_enriched_count = 0
    reasons_count: dict[str, int] = defaultdict(int)
    per_ticker: list[dict[str, Any]] = []
    samples: list[dict[str, Any]] = []
    affected_tickers: set[str] = set()

    plans: list[tuple[AssetDeduplicationPlan, dict[int, AssetDividend]]] = []
    for asset_id, (tk, at, rows) in by_asset.items():
        plan = plan_asset_dividend_deduplication(
            asset_id=asset_id,
            ticker=tk,
            asset_type=at,
            rows=rows,
        )
        if not plan.delete_ids and not plan.reclassify_ids:
            continue
        plans.append((plan, {int(r.id): r for r in rows}))
        affected_tickers.add(tk)
        ticker_reasons: dict[str, int] = defaultdict(int)
        for reason in plan.delete_ids.values():
            reasons_count[reason] += 1
            ticker_reasons[reason] += 1
        per_ticker.append(
            {
                "asset_id": asset_id,
                "ticker": tk,
                "asset_type": at,
                "total_events_before": len(rows),
                "duplicates_deleted": len(plan.delete_ids),
                "rows_reclassified": len(plan.reclassify_ids),
                "total_events_after": len(rows) - len(plan.delete_ids),
                "reasons": dict(ticker_reasons),
            }
        )
        for sample in plan.samples:
            if len(samples) < sample_limit:
                samples.append(sample)

    # Passo 1: capturar metadados dos perdedores em dicts puros antes de removê-los
    # e deletar primeiro (evita qualquer colisão com `uq_asset_dividend_economic_identity`
    # e evita acessar atributos de objetos já deletados após flush)
    pending_merges: list[tuple[AssetDividend, list[dict[str, Any]]]] = []
    for plan, row_by_id in plans:
        for survivor_id, loser_ids in plan.merge_into.items():
            survivor = row_by_id.get(survivor_id)
            loser_meta = [
                _extract_mergeable_metadata(row_by_id[lid])
                for lid in loser_ids
                if lid in row_by_id
            ]
            if survivor is not None and loser_meta:
                pending_merges.append((survivor, loser_meta))

        for del_id in plan.delete_ids:
            row = row_by_id.get(del_id)
            if row is not None:
                await db.delete(row)
                deleted_count += 1

    if deleted_count:
        await db.flush()

    # Passo 2: aplicar merge de metadados e reclassificação de tipos nos sobreviventes
    for survivor, loser_meta in pending_merges:
        if _apply_merged_metadata(survivor, loser_meta):
            metadata_enriched_count += 1

    for plan, row_by_id in plans:
        for row_id, group_tag in plan.protected_component_groups.items():
            row = row_by_id.get(row_id)
            if row is not None and row_id not in plan.delete_ids:
                updated_payload = dict(row.raw_payload) if isinstance(row.raw_payload, dict) else {}
                if updated_payload.get(_AGGREGATE_COMPONENT_GROUP_KEY) != group_tag:
                    updated_payload[_AGGREGATE_COMPONENT_GROUP_KEY] = group_tag
                    row.raw_payload = updated_payload
                    metadata_enriched_count += 1

        for row_id, new_type in plan.reclassify_ids.items():
            row = row_by_id.get(row_id)
            if row is not None and _enum_dividend_type(row.dividend_type) != new_type:
                row.dividend_type = new_type
                reclassified_count += 1

    if deleted_count or reclassified_count or metadata_enriched_count:
        await db.commit()

    per_ticker.sort(
        key=lambda item: (-item["duplicates_deleted"], item["ticker"])
    )
    affected_portfolios = await _find_affected_portfolio_ids(db, affected_tickers)

    return {
        "dry_run": False,
        "filter_ticker": ticker.strip().upper() if ticker else None,
        "total_asset_dividends_scanned": len(all_rows),
        "assets_scanned": len(by_asset),
        "affected_assets_count": len(per_ticker),
        "rows_deleted": deleted_count,
        "rows_reclassified": reclassified_count,
        "rows_metadata_enriched": metadata_enriched_count,
        "reasons_breakdown": dict(reasons_count),
        "affected_portfolio_ids": affected_portfolios,
        "per_ticker": per_ticker,
        "samples": samples,
    }


def reconcile_incoming_event_against_existing(
    *,
    incoming: EventSnapshot,
    existing_rows: Sequence[AssetDividend],
    asset_type: str,
) -> tuple[str, AssetDividend | None, list[AssetDividend]]:
    """Reconcilia um evento recebido na sincronização contra os registros já persistidos.

    Retorna ``(action, target_row, shadowed_yahoo_rows)`` onde ``action`` é:
    - ``"insert"``: nenhum equivalente encontrado (pode remover ``shadowed_yahoo_rows``);
    - ``"update"``: encontrou equivalente canônico ``target_row`` para atualizar in-place;
    - ``"skip"``: evento já coberto por registro superior ou idêntico.
    """
    existing_snaps = [
        (row, EventSnapshot.from_orm(row, asset_type=asset_type))
        for row in existing_rows
    ]

    # Se o evento entrante for fallback Yahoo e já houver autoritativo próximo, ignora
    if incoming.source in _FALLBACK_SOURCES:
        auth_snaps = [
            snap for _, snap in existing_snaps if snap.source in _AUTHORITATIVE_SOURCES
        ]
        if is_yahoo_shadowed_by_authoritative(incoming, auth_snaps):
            return "skip", None, []

    shadowed_yahoo: list[AssetDividend] = []
    if (
        incoming.source in _AUTHORITATIVE_SOURCES
        and incoming.dividend_type in _CASH_EVENT_TYPES
    ):
        for row, snap in existing_snaps:
            if (
                snap.source in _FALLBACK_SOURCES
                and snap.dividend_type in _CASH_EVENT_TYPES
                and _dates_close_for_event(snap, incoming, _YAHOO_SHADOW_DAY_WINDOW)
            ):
                shadowed_yahoo.append(row)

    # Procurar evento equivalente entre os registros não-fallback existentes
    matches: list[tuple[AssetDividend, EventSnapshot, str]] = []
    for row, snap in existing_snaps:
        if row in shadowed_yahoo:
            continue
        reason = match_duplicate_pair(snap, incoming, asset_type=asset_type)
        if reason is not None:
            matches.append((row, snap, reason))

    if not matches:
        return "insert", None, shadowed_yahoo

    # Prioriza o melhor registro existente já salvo para atualizar/manter
    matches.sort(key=lambda item: _survivor_rank(item[1]))
    target_row, _target_snap, _reason = matches[0]
    return "update", target_row, shadowed_yahoo
