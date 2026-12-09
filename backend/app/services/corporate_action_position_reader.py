"""Adaptador read-only entre o catálogo global e o projetor de posições."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset import Asset
from app.models.corporate_event import CorporateEvent, CorporateEventDestinationLeg
from app.models.corporate_event_reconciliation_evidence import (
    CorporateEventReconciliationEvidence,
)
from app.services.corporate_action_engine import (
    ComplexCorporateActionKind,
    CorporateActionKind,
    NormalizedCorporateAction,
)
from app.services.corporate_event_fractional_resolution import (
    FractionalResolution,
    FractionalResolutionPolicy,
)

_SUPPORTED_KINDS = {kind.value: kind for kind in CorporateActionKind}
_MATCHED_RECONCILIATION_STATUS = "MATCHED"
_IGNORED_EVENT_STATUS = "IGNORADO"
_LEGACY_SOURCE_PROVIDER = "legacy"
_AMOB3_LEDGER_BASIS_REQUIRED_TYPES = {"GRUPAMENTO", "DESDOBRAMENTO"}


def _normalized_text(value: object) -> str:
    raw = value.value if hasattr(value, "value") else value
    return str(raw or "").strip()


def _is_projection_eligible(event: CorporateEvent) -> bool:
    """Autoriza somente evidências reconciliadas ou compatibilidade histórica.

    Registros produzidos pelo catálogo novo precisam ser a representação canônica
    de um grupo reconciliado e não podem exigir revisão. Linhas históricas globais
    com provedor ``legacy`` permanecem projetáveis durante a contração incremental,
    exceto quando foram explicitamente ignoradas.
    """

    if _normalized_text(event.status).upper() == _IGNORED_EVENT_STATUS:
        return False

    source_provider = _normalized_text(event.source_provider).lower()
    if source_provider in {"", _LEGACY_SOURCE_PROVIDER}:
        return True

    return (
        event.is_canonical is True
        and _normalized_text(event.reconciliation_status).upper()
        == _MATCHED_RECONCILIATION_STATUS
        and event.requires_review is False
    )


def _component_bonus_projection_spec(
    event: CorporateEvent,
    evidence: CorporateEventReconciliationEvidence | None,
) -> dict[str, Any] | None:
    """Accept only the complete, issuer-referenced multi-asset contract."""

    if (
        _normalized_text(event.ticker).upper() != "KLBN11"
        or _normalized_text(event.event_type).upper() != "BONIFICACAO"
        or evidence is None
        or _normalized_text(evidence.decision).upper() != _MATCHED_RECONCILIATION_STATUS
        or _normalized_text(evidence.evidence_type).upper()
        not in {"OFFICIAL_ISSUER_DOCUMENT", "OFFICIAL_EXCHANGE_DOCUMENT"}
    ):
        return None
    payload = _raw_payload(event)
    settlement = payload.get("fractional_component_settlement")
    if not isinstance(settlement, dict):
        return None
    if (
        settlement.get("model") != "COMPONENT_BONUS_FRACTIONS_V1"
        or str(settlement.get("evidence_reference", "")).strip()
        != str(evidence.evidence_reference or "").strip()
    ):
        return None
    required = (
        "record_date",
        "credit_date",
        "settlement_date",
        "bonus_factor",
        "bonus_cost_per_share_brl",
        "unit_ticker",
        "unit_asset_type",
        "unit_isin_code",
        "unit_composition",
        "components",
    )
    if any(settlement.get(key) is None for key in required):
        return None
    if event.record_date is None or event.payment_date is None:
        return None
    components = settlement.get("components")
    composition = settlement.get("unit_composition")
    if not isinstance(components, list) or not isinstance(composition, dict):
        return None
    try:
        if str(settlement["record_date"]) != event.record_date.isoformat():
            return None
        if str(settlement["settlement_date"]) != event.payment_date.isoformat():
            return None
        if date.fromisoformat(str(settlement["credit_date"])) < event.record_date:
            return None
        if Decimal(str(settlement["bonus_factor"])) != Decimal("0.01"):
            return None
        if Decimal(str(settlement["bonus_cost_per_share_brl"])) != Decimal(
            "12.94564988922"
        ):
            return None
        if (
            date.fromisoformat(str(settlement["record_date"]))
            != date(2025, 12, 17)
            or date.fromisoformat(str(settlement["credit_date"]))
            != date(2025, 12, 22)
            or date.fromisoformat(str(settlement["settlement_date"]))
            != date(2026, 2, 24)
        ):
            return None
        component_names = set()
        for item in components:
            if not isinstance(item, dict):
                return None
            name = str(item.get("component", "")).strip().upper()
            if not name or name in component_names:
                return None
            component_names.add(name)
            if any(
                not str(item.get(key, "")).strip()
                for key in (
                    "ticker",
                    "asset_type",
                    "isin_code",
                    "units_per_position",
                    "settlement_price_brl",
                )
            ):
                return None
        if component_names != {str(key).strip().upper() for key in composition}:
            return None
        if {
            str(key).strip().upper(): Decimal(str(value))
            for key, value in composition.items()
        } != {"ON": Decimal(1), "PN": Decimal(4)}:
            return None
        if str(settlement["unit_ticker"]).strip().upper() != "KLBN11":
            return None
        if str(settlement["unit_asset_type"]).strip().upper() != "ACAO":
            return None
        component_by_name = {
            str(item["component"]).strip().upper(): item
            for item in components
        }
        official_component_facts = {
            "ON": ("KLBN3", Decimal("1"), Decimal("3.942352337")),
            "PN": ("KLBN4", Decimal("4"), Decimal("3.942611212")),
        }
        for name, (ticker, units, settlement_price) in official_component_facts.items():
            item = component_by_name.get(name, {})
            if (
                str(item.get("ticker", "")).strip().upper() != ticker
                or str(item.get("asset_type", "")).strip().upper() != "ACAO"
                or Decimal(str(item.get("units_per_position"))) != units
                or Decimal(str(item.get("settlement_price_brl")))
                != settlement_price
            ):
                return None
    except (ArithmeticError, TypeError, ValueError):
        return None
    return dict(settlement)


def _effective_date(event: CorporateEvent) -> date:
    """Require the canonical effective date; legacy mirrors are not evidence."""

    value = event.effective_date
    source_provider = _normalized_text(event.source_provider).lower()
    if value is None and source_provider in {"", _LEGACY_SOURCE_PROVIDER}:
        value = getattr(event, "event_date", None)
    if value is None:
        raise ValueError(f"evento corporativo {event.id!r} sem data efetiva")
    return value


def _quantity_factor(event: CorporateEvent) -> Decimal:
    """Resolve o fator canônico com fallback temporário para ``ratio``."""

    value = event.quantity_factor
    if value is None:
        value = getattr(event, "ratio", None)
    if value is None:
        raise ValueError(
            f"evento corporativo {event.id!r} sem fator de quantidade"
        )
    return Decimal(str(value))


def _source_identity(event: CorporateEvent) -> tuple[str, str]:
    """Prioriza a identidade neutra e reconhece registros históricos."""

    source = str(event.source_provider or "catalog")
    source_event_id = str(
        event.source_event_id
        or getattr(event, "brapi_event_id", None)
        or f"corporate-event:{event.id}"
    )
    return source, source_event_id


def _raw_payload(event: CorporateEvent) -> dict[str, Any]:
    """Prioriza metadados canônicos e lê o envelope legado somente como fallback."""

    if isinstance(event.raw_metadata, dict):
        return dict(event.raw_metadata)
    raw_data = getattr(event, "raw_data", None)
    if not raw_data:
        return {}
    try:
        parsed = json.loads(raw_data)
    except (TypeError, ValueError):
        return {}
    if not isinstance(parsed, dict):
        return {}
    provider_payload = parsed.get("provider_payload")
    if isinstance(provider_payload, dict):
        return dict(provider_payload)
    return parsed


def _fractional_resolution(
    event: CorporateEvent,
    evidence: CorporateEventReconciliationEvidence | None,
) -> FractionalResolution | None:
    """Converte evidencia MATCHED persistida no contrato puro de projecao."""

    source_provider = _normalized_text(event.source_provider).lower()
    if source_provider in {"", _LEGACY_SOURCE_PROVIDER}:
        return None

    if evidence is None:
        raise ValueError(
            f"evento corporativo MATCHED {event.id!r} sem evidencia de reconciliacao"
        )

    if _normalized_text(evidence.decision).upper() != _MATCHED_RECONCILIATION_STATUS:
        raise ValueError(
            f"evento corporativo MATCHED {event.id!r} com evidencia nao-MATCHED"
        )

    try:
        policy = FractionalResolutionPolicy(
            _normalized_text(evidence.fractional_policy).upper()
        )
    except ValueError as exc:
        raise ValueError(
            f"evento corporativo MATCHED {event.id!r} com politica fracionaria invalida"
        ) from exc

    if policy == FractionalResolutionPolicy.MANUAL_REVIEW:
        raise ValueError(
            f"evento corporativo MATCHED {event.id!r} nao aceita MANUAL_REVIEW"
        )

    ticker = _normalized_text(event.ticker).upper()
    event_type = _normalized_text(event.event_type).upper()
    ledger_basis = _normalized_text(
        getattr(evidence, "ledger_basis", None)
    ).upper()
    if (
        ticker == "AMOB3"
        and event_type in _AMOB3_LEDGER_BASIS_REQUIRED_TYPES
        and not ledger_basis
    ):
        raise ValueError(
            f"evento corporativo MATCHED {event.id!r} AMOB3 exige base do ledger"
        )

    return FractionalResolution(
        policy=policy,
        fractional_quantity=(
            Decimal(str(evidence.fractional_quantity))
            if evidence.fractional_quantity is not None
            else None
        ),
        settlement_price=(
            Decimal(str(evidence.fractional_settlement_price))
            if evidence.fractional_settlement_price is not None
            else None
        ),
        cash_treatment=(
            str(evidence.cash_treatment)
            if evidence.cash_treatment is not None
            else None
        ),
        ledger_basis=(ledger_basis or None),
        fraction_is_post_event_quantity=bool(
            _normalized_text(event.source_provider).lower() == "b3"
            and ledger_basis == "ADJUSTED_POST_EVENT"
        ),
    )


def _incorporation_projection_spec(
    event: CorporateEvent,
    evidence: CorporateEventReconciliationEvidence | None,
    legs: list[CorporateEventDestinationLeg],
    asset_types_by_ticker: dict[str, str],
) -> dict[str, Any] | None:
    """Fail-closed gate for non-cash INCORPORACAO multi-leg events."""

    if _normalized_text(event.event_type).upper() != ComplexCorporateActionKind.INCORPORATION.value:
        return None
    if not _is_projection_eligible(event):
        return None
    if event.effective_date is None:
        return None
    if evidence is None or _normalized_text(evidence.decision).upper() != _MATCHED_RECONCILIATION_STATUS:
        return None
    if event.source_quantity_factor is None or event.source_cost_allocation is None:
        return None
    source_qty_factor = Decimal(str(event.source_quantity_factor))
    source_cost_alloc = Decimal(str(event.source_cost_allocation))
    if source_qty_factor != Decimal(0) or source_cost_alloc != Decimal(0):
        return None
    source_isin = _normalized_text(event.isin_code).upper()
    if len(source_isin) != 12:
        return None
    if not legs:
        return None

    normalized_legs: list[dict[str, Any]] = []
    seen_isins: set[str] = set()
    total_alloc = source_cost_alloc
    for leg in sorted(legs, key=lambda item: _normalized_text(item.destination_isin_code).upper()):
        dest_isin = _normalized_text(leg.destination_isin_code).upper()
        dest_ticker = _normalized_text(leg.destination_ticker).upper()
        evidence_ref = _normalized_text(leg.evidence_reference)
        if len(dest_isin) != 12 or dest_isin == source_isin or dest_isin in seen_isins:
            return None
        if not dest_ticker or not evidence_ref:
            return None
        qty_factor = Decimal(str(leg.quantity_factor))
        cost_alloc = Decimal(str(leg.cost_allocation))
        if qty_factor <= 0 or cost_alloc < 0 or cost_alloc > 1:
            return None
        seen_isins.add(dest_isin)
        total_alloc += cost_alloc
        normalized_legs.append(
            {
                "destination_ticker": dest_ticker,
                "destination_isin": dest_isin,
                "destination_asset_type": asset_types_by_ticker.get(dest_ticker, "FII"),
                "quantity_factor": str(qty_factor),
                "cost_allocation": str(cost_alloc),
                "evidence_reference": evidence_ref,
            }
        )

    if total_alloc != Decimal(1):
        return None

    return {
        "source_ticker": _normalized_text(event.ticker).upper(),
        "source_isin": source_isin,
        "source_quantity_factor": str(source_qty_factor),
        "source_cost_allocation": str(source_cost_alloc),
        "record_date": event.record_date.isoformat() if event.record_date else None,
        "legs": tuple(normalized_legs),
    }


async def load_global_corporate_actions_by_ticker(
    db: AsyncSession,
    tickers: list[str],
) -> dict[str, tuple[NormalizedCorporateAction, ...]]:
    """Carrega eventos globais elegíveis para o motor puro.

    Linhas vinculadas a carteira, conflitos, evidências não canônicas e eventos
    pendentes de revisão ficam fora da projeção. A única exceção é a compatibilidade
    explícita para registros históricos globais marcados como ``legacy``.
    """

    normalized_tickers = sorted(
        {ticker.strip().upper() for ticker in tickers if ticker}
    )
    if not normalized_tickers:
        return {}

    leg_event_ids_subquery = (
        select(CorporateEventDestinationLeg.corporate_event_id)
        .where(
            func.upper(func.trim(CorporateEventDestinationLeg.destination_ticker)).in_(
                normalized_tickers
            )
        )
    )

    result = await db.execute(
        select(
            CorporateEvent,
            CorporateEventReconciliationEvidence,
        )
        .outerjoin(
            CorporateEventReconciliationEvidence,
            CorporateEventReconciliationEvidence.corporate_event_id
            == CorporateEvent.id,
        )
        .where(
            CorporateEvent.portfolio_id.is_(None),
            or_(
                CorporateEvent.ticker.in_(normalized_tickers),
                CorporateEvent.destination_ticker.in_(normalized_tickers),
                CorporateEvent.id.in_(leg_event_ids_subquery),
            ),
        )
    )

    rows = result.all()
    incorporation_event_ids = [
        int(event.id)
        for event, _ in rows
        if _normalized_text(event.event_type).upper()
        == ComplexCorporateActionKind.INCORPORATION.value
    ]
    legs_by_event_id: dict[int, list[CorporateEventDestinationLeg]] = {}
    leg_tickers: set[str] = set()
    if incorporation_event_ids:
        legs_result = await db.execute(
            select(CorporateEventDestinationLeg).where(
                CorporateEventDestinationLeg.corporate_event_id.in_(
                    incorporation_event_ids
                )
            )
        )
        for leg in legs_result.scalars().all():
            legs_by_event_id.setdefault(int(leg.corporate_event_id), []).append(leg)
            dest_t = _normalized_text(leg.destination_ticker).upper()
            if dest_t:
                leg_tickers.add(dest_t)

    asset_types_by_ticker: dict[str, str] = {}
    if leg_tickers:
        discovered_dest_tickers = sorted(leg_tickers - set(normalized_tickers))
        if discovered_dest_tickers:
            followup_result = await db.execute(
                select(
                    CorporateEvent,
                    CorporateEventReconciliationEvidence,
                )
                .outerjoin(
                    CorporateEventReconciliationEvidence,
                    CorporateEventReconciliationEvidence.corporate_event_id
                    == CorporateEvent.id,
                )
                .where(
                    CorporateEvent.portfolio_id.is_(None),
                    CorporateEvent.ticker.in_(discovered_dest_tickers),
                )
            )
            existing_ids = {int(ev.id) for ev, _ in rows}
            for ev, evid in followup_result.all():
                if int(ev.id) not in existing_ids:
                    rows.append((ev, evid))
                    existing_ids.add(int(ev.id))

        leg_assets_result = await db.execute(
            select(Asset.ticker, Asset.asset_type).where(
                func.upper(func.trim(Asset.ticker)).in_(leg_tickers)
            )
        )
        for asset_ticker, asset_type in leg_assets_result.all():
            asset_types_by_ticker[str(asset_ticker).strip().upper()] = (
                _normalized_text(asset_type).upper()
            )

    configured: dict[int, dict[str, Any]] = {}
    identity_tickers: set[str] = set()
    for event, evidence in rows:
        spec = _component_bonus_projection_spec(event, evidence)
        if spec is None:
            continue
        configured[int(event.id)] = spec
        identity_tickers.add(str(spec["unit_ticker"]).strip().upper())
        for component in spec["components"]:
            identity_tickers.add(str(component["ticker"]).strip().upper())

    catalog_by_identity: dict[tuple[str, str], str | None] = {}
    if identity_tickers:
        asset_result = await db.execute(
            select(Asset).where(
                func.upper(func.trim(Asset.ticker)).in_(identity_tickers)
            )
        )
        for asset in asset_result.scalars().all():
            catalog_by_identity[
                (
                    str(asset.ticker).strip().upper(),
                    _normalized_text(asset.asset_type).upper(),
                )
            ] = str(asset.isin_code or "").strip().upper() or None

    actions: dict[str, list[NormalizedCorporateAction]] = {}
    seen_event_ticker_pairs: set[tuple[str, str]] = set()
    for event, evidence in rows:
        if not _is_projection_eligible(event):
            continue

        event_type_upper = _normalized_text(event.event_type).upper()
        if event_type_upper == ComplexCorporateActionKind.INCORPORATION.value:
            incorp_spec = _incorporation_projection_spec(
                event,
                evidence,
                legs_by_event_id.get(int(event.id), []),
                asset_types_by_ticker,
            )
            if incorp_spec is None:
                continue
            try:
                frac_res = _fractional_resolution(event, evidence)
            except ValueError:
                continue
            source, source_event_id = _source_identity(event)
            source_ticker = incorp_spec["source_ticker"]
            first_leg_factor = Decimal(incorp_spec["legs"][0]["quantity_factor"])
            normalized_incorp = NormalizedCorporateAction(
                source=source,
                source_event_id=source_event_id,
                ticker=source_ticker,
                event_date=_effective_date(event),
                kind=ComplexCorporateActionKind.INCORPORATION,
                quantity_factor=first_leg_factor,
                raw_payload=_raw_payload(event),
                fractional_resolution=frac_res,
                incorporation_spec=incorp_spec,
            )
            target_tickers = [source_ticker] + [
                leg["destination_ticker"] for leg in incorp_spec["legs"]
            ]
            for target_ticker in target_tickers:
                pair = (target_ticker, source_event_id)
                if pair in seen_event_ticker_pairs:
                    continue
                seen_event_ticker_pairs.add(pair)
                actions.setdefault(target_ticker, []).append(normalized_incorp)
            continue

        component_bonus = configured.get(int(event.id))
        if (
            _normalized_text(event.ticker).upper() == "KLBN11"
            and event_type_upper == "BONIFICACAO"
            and component_bonus is None
        ):
            # Never send a KLBN11 bonus through the homogeneous ticker factor.
            continue
        if component_bonus is not None:
            expected_unit = (
                str(component_bonus["unit_ticker"]).strip().upper(),
                str(component_bonus["unit_asset_type"]).strip().upper(),
            )
            if catalog_by_identity.get(expected_unit) != str(
                component_bonus["unit_isin_code"]
            ).strip().upper():
                continue
            if (
                event.isin_code
                and str(event.isin_code).strip().upper()
                != str(component_bonus["unit_isin_code"]).strip().upper()
            ):
                continue
            if any(
                catalog_by_identity.get(
                    (
                        str(component["ticker"]).strip().upper(),
                        str(component["asset_type"]).strip().upper(),
                    )
                )
                != str(component["isin_code"]).strip().upper()
                for component in component_bonus["components"]
            ):
                continue

        kind = _SUPPORTED_KINDS.get(event_type_upper)
        if kind is None:
            continue

        source, source_event_id = _source_identity(event)
        ticker = str(event.ticker).strip().upper()
        pair = (ticker, source_event_id)
        if pair in seen_event_ticker_pairs:
            continue
        seen_event_ticker_pairs.add(pair)
        actions.setdefault(ticker, []).append(
            NormalizedCorporateAction(
                source=source,
                source_event_id=source_event_id,
                ticker=ticker,
                event_date=_effective_date(event),
                kind=kind,
                quantity_factor=_quantity_factor(event),
                raw_payload=_raw_payload(event),
                fractional_resolution=(
                    None
                    if component_bonus is not None
                    else _fractional_resolution(event, evidence)
                ),
                component_bonus=component_bonus,
            )
        )

    return {
        ticker: tuple(
            sorted(
                rows_list,
                key=lambda item: (item.event_date, item.source_event_id),
            )
        )
        for ticker, rows_list in actions.items()
    }
