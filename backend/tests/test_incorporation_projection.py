from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.models.transaction import OperationType
from app.services.corporate_action_engine import (
    ComplexCorporateActionKind,
    NormalizedCorporateAction,
)
from app.services.corporate_event_fractional_resolution import (
    FractionalResolution,
    FractionalResolutionPolicy,
)
from app.services.snapshot_position_projection import project_transaction_timelines


def _tx(
    tx_id: int,
    tx_date: date,
    ticker: str,
    op: OperationType,
    qty: str,
    price: str,
    asset_type: str = "FII",
):
    return SimpleNamespace(
        id=tx_id,
        date=tx_date,
        ticker=ticker,
        operation=op,
        quantity=Decimal(qty),
        price=Decimal(price),
        fees=Decimal("0"),
        asset_type=asset_type,
        currency="BRL",
        fx_rate=None,
    )


def _rbrf_rbrx_incorporation_action(
    policy: FractionalResolutionPolicy = FractionalResolutionPolicy.CASH_SETTLEMENT,
) -> NormalizedCorporateAction:
    spec = {
        "source_ticker": "RBRF11",
        "source_isin": "BRRBRFCTF006",
        "source_quantity_factor": "0",
        "source_cost_allocation": "0",
        "record_date": "2025-10-31",
        "legs": (
            {
                "destination_ticker": "RBRX11",
                "destination_isin": "BRRBRXCTF007",
                "destination_asset_type": "FII",
                "quantity_factor": "0.854379124850",
                "cost_allocation": "1",
                "evidence_reference": "Fato Relevante BTG/RBR Nov/2025",
            },
        ),
    }
    resolution = (
        FractionalResolution(
            policy=FractionalResolutionPolicy.CASH_SETTLEMENT,
            settlement_price=Decimal("8.397881618"),
            cash_treatment="ISSUER_AUCTION_SETTLEMENT",
        )
        if policy == FractionalResolutionPolicy.CASH_SETTLEMENT
        else FractionalResolution(policy=policy)
    )
    return NormalizedCorporateAction(
        source="issuer_official",
        source_event_id="b3-rbrf11-rbrx11-incorporacao-2025-11-26",
        ticker="RBRF11",
        event_date=date(2025, 11, 26),
        kind=ComplexCorporateActionKind.INCORPORATION,
        quantity_factor=Decimal("0.854379124850"),
        raw_payload={},
        fractional_resolution=resolution,
        incorporation_spec=spec,
    )


def test_rbrf11_to_rbrx11_incorporation_preserves_cost_and_settles_fraction() -> None:
    transactions = [
        _tx(1, date(2024, 11, 8), "RBRF11", OperationType.buy, "10", "6.81"),
        _tx(2, date(2024, 11, 14), "RBRF11", OperationType.buy, "10", "6.74"),
        _tx(3, date(2024, 12, 6), "RBRF11", OperationType.buy, "10", "6.54"),
        _tx(4, date(2025, 1, 3), "RBRF11", OperationType.buy, "20", "6.47"),
        _tx(5, date(2025, 7, 3), "RBRF11", OperationType.buy, "50", "7.05"),
        _tx(6, date(2025, 9, 1), "RBRF11", OperationType.buy, "20", "6.54"),
        _tx(7, date(2025, 12, 1), "RBRX11", OperationType.buy, "8", "7.72"),
        _tx(8, date(2026, 3, 16), "RBRX11", OperationType.buy, "20", "8.78"),
        _tx(9, date(2026, 5, 13), "RBRX11", OperationType.buy, "20", "8.65"),
    ]
    action = _rbrf_rbrx_incorporation_action()
    actions_by_ticker = {"RBRF11": (action,), "RBRX11": (action,)}

    timelines = project_transaction_timelines(
        transactions=transactions,
        actions_by_ticker=actions_by_ticker,
        target_date=date(2026, 6, 1),
    )

    rbrf_proj = timelines["RBRF11"][0]
    rbrx_proj = timelines["RBRX11"][0]

    # Source RBRF11 extinguished cleanly with zero realized loss and no taxable disposal.
    assert rbrf_proj.quantity == Decimal("0")
    assert rbrf_proj.total_cost == Decimal("0")
    assert rbrf_proj.realized_pnl == Decimal("0")
    assert rbrf_proj.realized_disposals == ()
    assert action.source_event_id in rbrf_proj.applied_event_ids

    # Destination RBRX11 holds 102 (incorporated) + 8 + 20 + 20 = 150 shares.
    assert rbrx_proj.quantity == Decimal("150")
    assert action.source_event_id in rbrx_proj.applied_event_ids
    assert len(rbrx_proj.corporate_action_cash_flows) == 1

    flow = rbrx_proj.corporate_action_cash_flows[0]
    assert abs(flow.fractional_quantity - Decimal("0.525494982")) < Decimal("0.000001")
    # Average price of 150 shares should be ~R$ 8.13 (NOT R$ 2.74!).
    assert Decimal("8.10") < rbrx_proj.average_price < Decimal("8.16")
    # Exact cost conservation: 102 whole cost + fraction cost + subsequent buys == 813.60 + 410.36
    subsequent_buys = Decimal("8") * Decimal("7.72") + Decimal("20") * Decimal("8.78") + Decimal("20") * Decimal("8.65")
    expected_total_cost = Decimal("813.60") + subsequent_buys
    assert abs((rbrx_proj.total_cost + flow.cost_basis_brl) - expected_total_cost) < Decimal("0.0001")


def test_incorporation_pending_settlement_tracks_pending_fraction() -> None:
    transactions = [
        _tx(1, date(2025, 1, 3), "RBRF11", OperationType.buy, "120", "6.78"),
    ]
    action = _rbrf_rbrx_incorporation_action(
        policy=FractionalResolutionPolicy.PENDING_SETTLEMENT
    )
    timelines = project_transaction_timelines(
        transactions=transactions,
        actions_by_ticker={"RBRF11": (action,), "RBRX11": (action,)},
        target_date=date(2025, 12, 1),
    )
    rbrx_proj = timelines["RBRX11"][0]
    assert rbrx_proj.quantity == Decimal("102")
    assert len(rbrx_proj.pending_corporate_action_fractions) == 1
    pending = rbrx_proj.pending_corporate_action_fractions[0]
    assert abs(pending.fractional_quantity - Decimal("0.525494982")) < Decimal("0.000001")
    assert abs((rbrx_proj.total_cost + pending.cost_basis_brl) - Decimal("813.60")) < Decimal("0.0001")


def test_open_quote_requirements_excludes_incorporated_source_after_effective_date() -> None:
    from app.services.portfolio_snapshot_twr_components import (
        build_open_quote_requirements,
    )
    from app.services.silent_price_coverage_service import (
        _is_in_pre_incorporation_suspension,
    )

    transactions = [
        _tx(1, date(2025, 1, 3), "RBRF11", OperationType.buy, "120", "6.78"),
        _tx(2, date(2025, 12, 1), "RBRX11", OperationType.buy, "8", "7.72"),
    ]
    action = _rbrf_rbrx_incorporation_action()
    actions_by_ticker = {"RBRF11": (action,), "RBRX11": (action,)}

    # Before effective_date (2025-11-26): RBRF11 is open, and inside B3 suspension window on 2025-10-15.
    reqs_before = build_open_quote_requirements(
        transactions, date(2025, 10, 15), actions_by_ticker=actions_by_ticker
    )
    assert [tk for tk, _ in reqs_before] == ["RBRF11"]
    assert _is_in_pre_incorporation_suspension("RBRF11", date(2025, 10, 15), actions_by_ticker) is True
    assert _is_in_pre_incorporation_suspension("RBRF11", date(2025, 6, 1), actions_by_ticker) is False

    # On/after effective_date (2025-11-26, e.g. 2026-09-15): RBRF11 is extinguished -> NOT required!
    reqs_after = build_open_quote_requirements(
        transactions, date(2026, 9, 15), actions_by_ticker=actions_by_ticker
    )
    assert [tk for tk, _ in reqs_after] == ["RBRX11"]

