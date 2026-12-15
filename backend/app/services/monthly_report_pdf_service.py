"""Relatorio Mensal Consolidado em PDF ("Extrato Executivo") — 100% DB-first.

Agrega em memoria apenas leitores canonicos persistidos:
- Evolucao patrimonial e TWR mensal (`portfolio_snapshots`);
- Alocacao por classe de ativo (`portfolio_class_snapshots`);
- Benchmarks mensais persistidos CDI, IBOV e IPCA (`rentabilidade_benchmark_service`);
- Proventos recebidos no mes (`load_portfolio_dividend_entitlements`);
- Resumo fiscal mensal de vendas e DARF (`build_canonical_capital_gains`).
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
import io
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from dateutil.relativedelta import relativedelta
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access_context import PortfolioAccessContext
from app.core.asset_types import asset_type_label
from app.core.clock import SYSTEM_CLOCK, Clock
from app.models.portfolio_class_snapshot import PortfolioClassSnapshot
from app.models.portfolio_snapshot import PortfolioSnapshot
from app.repositories.portfolio_access_repository import get_accessible_portfolio
from app.services.canonical_dividend_entitlement import EntitlementReason
from app.services.canonical_dividend_entitlement_reader import (
    load_portfolio_dividend_entitlements,
)
from app.services.irpf_canonical_capital_gains_service import (
    build_canonical_capital_gains,
)
from app.services.rentabilidade_benchmark_service import (
    _ibov_monthly,
    _macro_monthly,
)

READ_PORTFOLIO_MONTHLY_REPORT = "read:portfolio_monthly_report"

_MONEY_STEP = Decimal("0.01")
_MONTH_NAMES_PT = (
    "",
    "Janeiro",
    "Fevereiro",
    "Março",
    "Abril",
    "Maio",
    "Junho",
    "Julho",
    "Agosto",
    "Setembro",
    "Outubro",
    "Novembro",
    "Dezembro",
)


def _round_money(value: Decimal | float) -> float:
    return float(Decimal(str(value)).quantize(_MONEY_STEP, rounding=ROUND_HALF_UP))


def _compound_daily_returns(returns_pct: list[Decimal]) -> float | None:
    if not returns_pct:
        return None
    factor = Decimal("1")
    for pct in returns_pct:
        factor *= Decimal("1") + (pct / Decimal("100"))
    return round(float((factor - Decimal("1")) * Decimal("100")), 2)


def _fmt_brl(value: float | None) -> str:
    if value is None:
        return "Indisponível"
    sign = "-" if value < 0 else ""
    abs_val = abs(value)
    formatted = f"{abs_val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{sign}R$ {formatted}"


def _fmt_pct(value: float | None, *, signed: bool = True) -> str:
    if value is None:
        return "Indisponível"
    prefix = "+" if signed and value > 0 else ""
    return f"{prefix}{value:.2f}%".replace(".", ",")


def _fmt_date(value: date | None) -> str:
    if value is None:
        return "—"
    return value.strftime("%d/%m/%Y")


async def build_monthly_report_data(
    db: AsyncSession,
    access: PortfolioAccessContext,
    *,
    year: int,
    month: int,
    clock: Clock = SYSTEM_CLOCK,
) -> dict[str, Any]:
    """Monta os dados canonicos do Extrato Executivo mensal em memoria."""
    portfolio = await get_accessible_portfolio(
        db,
        access,
        required_permission=READ_PORTFOLIO_MONTHLY_REPORT,
    )
    today = clock.today()
    month_start = date(year, month, 1)
    month_end = (month_start + relativedelta(months=1)) - timedelta(days=1)
    effective_end = min(month_end, today)
    month_key = f"{year:04d}-{month:02d}"

    # 1. Snapshots patrimoniais do mes + fechamento anterior
    month_snaps_res = await db.execute(
        select(PortfolioSnapshot)
        .where(
            PortfolioSnapshot.portfolio_id == portfolio.id,
            PortfolioSnapshot.snapshot_date >= month_start,
            PortfolioSnapshot.snapshot_date <= month_end,
        )
        .order_by(PortfolioSnapshot.snapshot_date.asc())
    )
    month_snaps = list(month_snaps_res.scalars().all())

    prev_snap_res = await db.execute(
        select(PortfolioSnapshot)
        .where(
            PortfolioSnapshot.portfolio_id == portfolio.id,
            PortfolioSnapshot.snapshot_date < month_start,
        )
        .order_by(PortfolioSnapshot.snapshot_date.desc())
        .limit(1)
    )
    prev_snap = prev_snap_res.scalar_one_or_none()

    closing_snap = month_snaps[-1] if month_snaps else None
    patrimony: dict[str, Any]
    if closing_snap is not None:
        closing_mv = Decimal(closing_snap.market_value)
        closing_cost = Decimal(closing_snap.cost_basis)
        prev_mv = Decimal(prev_snap.market_value) if prev_snap is not None else None
        delta_brl = (closing_mv - prev_mv) if prev_mv is not None else None
        delta_pct = (
            round(float((delta_brl / prev_mv) * Decimal("100")), 2)
            if (delta_brl is not None and prev_mv and prev_mv > 0)
            else None
        )
        net_flow = sum(
            (Decimal(s.net_external_flow) for s in month_snaps), Decimal(0)
        )
        twr_pct = _compound_daily_returns(
            [Decimal(s.daily_return_pct) for s in month_snaps]
        )
        patrimony = {
            "has_snapshot": True,
            "snapshot_date": closing_snap.snapshot_date,
            "market_value": _round_money(closing_mv),
            "cost_basis": _round_money(closing_cost),
            "unrealized_pnl": _round_money(closing_snap.unrealized_pnl),
            "realized_pnl": _round_money(closing_snap.realized_pnl),
            "previous_market_value": _round_money(prev_mv) if prev_mv is not None else None,
            "delta_brl": _round_money(delta_brl) if delta_brl is not None else None,
            "delta_pct": delta_pct,
            "net_external_flow": _round_money(net_flow),
            "twr_month_pct": twr_pct,
            "has_partial_prices": any(
                bool(getattr(s, "has_partial_prices", False)) for s in month_snaps
            ),
        }
    else:
        patrimony = {
            "has_snapshot": False,
            "snapshot_date": None,
            "market_value": None,
            "cost_basis": None,
            "unrealized_pnl": None,
            "realized_pnl": None,
            "previous_market_value": None,
            "delta_brl": None,
            "delta_pct": None,
            "net_external_flow": None,
            "twr_month_pct": None,
            "has_partial_prices": False,
        }

    # 2. Alocacao por classe no fechamento do mes
    allocation: list[dict[str, Any]] = []
    if closing_snap is not None:
        class_res = await db.execute(
            select(PortfolioClassSnapshot)
            .where(
                PortfolioClassSnapshot.portfolio_id == portfolio.id,
                PortfolioClassSnapshot.snapshot_date == closing_snap.snapshot_date,
            )
            .order_by(PortfolioClassSnapshot.market_value.desc())
        )
        class_rows = list(class_res.scalars().all())
        total_mv_alloc = sum(
            (Decimal(r.market_value) for r in class_rows if Decimal(r.market_value) > 0),
            Decimal(0),
        )
        for row in class_rows:
            mv = Decimal(row.market_value)
            if mv <= 0:
                continue
            pct = (
                round(float((mv / total_mv_alloc) * Decimal("100")), 2)
                if total_mv_alloc > 0
                else 0.0
            )
            allocation.append(
                {
                    "asset_type": row.asset_type,
                    "label": asset_type_label(row.asset_type),
                    "market_value": _round_money(mv),
                    "cost_basis": _round_money(row.cost_basis),
                    "unrealized_pnl": _round_money(row.unrealized_pnl),
                    "percentage": pct,
                }
            )

    # 3. Benchmarks do mes (DB-first; indisponivel permanece None)
    cdi_map = await _macro_monthly(db, "CDI", month_start, effective_end)
    ipca_map = await _macro_monthly(db, "IPCA", month_start, effective_end)
    ibov_map = await _ibov_monthly(db, month_start, effective_end)
    benchmarks = {
        "portfolio_twr_pct": patrimony["twr_month_pct"],
        "cdi_pct": round(cdi_map[month_key], 2) if month_key in cdi_map else None,
        "ibov_pct": round(ibov_map[month_key], 2) if month_key in ibov_map else None,
        "ipca_pct": round(ipca_map[month_key], 2) if month_key in ipca_map else None,
    }

    # 4. Proventos recebidos no mes
    entitlements = await load_portfolio_dividend_entitlements(db, portfolio.id)
    month_dividends: list[dict[str, Any]] = []
    div_gross_total = Decimal(0)
    div_net_total = Decimal(0)
    div_tax_total = Decimal(0)
    unavailable_fx_count = 0
    unavailable_fx_currencies: set[str] = set()
    for item in entitlements:
        if item.entitlement.reason is not EntitlementReason.ELIGIBLE:
            continue
        pay_dt = item.event.payment_date
        if pay_dt is None or pay_dt < month_start or pay_dt > effective_end:
            continue
        if item.entitlement.net_amount <= 0:
            continue
        currency = (item.entitlement.currency or "BRL").upper()
        if currency != "BRL":
            unavailable_fx_count += 1
            unavailable_fx_currencies.add(currency)
            continue
        gross = Decimal(item.entitlement.gross_amount)
        net = Decimal(item.entitlement.net_amount)
        tax = Decimal(item.entitlement.withholding_tax)
        div_gross_total += gross
        div_net_total += net
        div_tax_total += tax
        month_dividends.append(
            {
                "payment_date": pay_dt,
                "ticker": item.ticker.upper(),
                "dividend_type": str(
                    getattr(item.event.event_type, "value", item.event.event_type)
                ).upper(),
                "quantity": float(item.entitlement.eligible_quantity),
                "value_per_unit": float(item.event.value_per_unit),
                "gross_value": _round_money(gross),
                "net_value": _round_money(net),
            }
        )
    month_dividends.sort(key=lambda d: (d["payment_date"], d["ticker"]))

    # 5. Resumo fiscal mensal (Vendas & DARF)
    capital_gains = await build_canonical_capital_gains(db, portfolio.id, year)
    fiscal_month = next(
        (m for m in capital_gains.months if str(m.mes) == month_key),
        None,
    )
    fiscal = {
        "total_vendas": _round_money(fiscal_month.total_vendas) if fiscal_month else 0.0,
        "lucro_swing_trade": (
            _round_money(fiscal_month.lucro_swing_trade) if fiscal_month else 0.0
        ),
        "lucro_day_trade": (
            _round_money(fiscal_month.lucro_day_trade) if fiscal_month else 0.0
        ),
        "ir_devido": (
            _round_money(
                fiscal_month.ir_devido_swing + fiscal_month.ir_devido_day_trade
            )
            if fiscal_month
            else 0.0
        ),
        "ir_retido_fonte": (
            _round_money(fiscal_month.ir_retido_fonte) if fiscal_month else 0.0
        ),
        "ir_a_recolher": (
            _round_money(fiscal_month.ir_a_recolher) if fiscal_month else 0.0
        ),
    }

    return {
        "portfolio_id": portfolio.id,
        "portfolio_name": portfolio.name,
        "year": year,
        "month": month,
        "month_label": f"{_MONTH_NAMES_PT[month]} / {year}",
        "generated_at": today,
        "patrimony": patrimony,
        "allocation": allocation,
        "benchmarks": benchmarks,
        "dividends": {
            "total_gross": _round_money(div_gross_total),
            "total_net": _round_money(div_net_total),
            "total_tax": _round_money(div_tax_total),
            "count": len(month_dividends),
            "unavailable_fx_count": unavailable_fx_count,
            "unavailable_fx_currencies": sorted(unavailable_fx_currencies),
            "items": month_dividends,
        },
        "fiscal": fiscal,
    }


def render_monthly_report_pdf(data: dict[str, Any]) -> bytes:
    """Renderiza o Extrato Executivo Mensal em PDF com ReportLab."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import (
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=1.5 * cm,
        rightMargin=1.5 * cm,
        topMargin=1.4 * cm,
        bottomMargin=1.4 * cm,
        title=f"Extrato Mensal SGI — {data['portfolio_name']} ({data['month_label']})",
    )

    navy = colors.HexColor("#0f172a")
    indigo = colors.HexColor("#4f46e5")
    slate_bg = colors.HexColor("#f8fafc")
    border_col = colors.HexColor("#cbd5e1")
    muted = colors.HexColor("#475569")

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "SgiTitle",
        parent=styles["Heading1"],
        fontSize=15,
        textColor=colors.white,
        spaceAfter=2,
    )
    subtitle_style = ParagraphStyle(
        "SgiSubtitle",
        parent=styles["Normal"],
        fontSize=9,
        textColor=colors.HexColor("#cbd5e1"),
    )
    section_style = ParagraphStyle(
        "SgiSection",
        parent=styles["Heading2"],
        fontSize=11,
        textColor=navy,
        spaceBefore=12,
        spaceAfter=6,
    )
    body_style = ParagraphStyle(
        "SgiBody",
        parent=styles["Normal"],
        fontSize=8.5,
        textColor=muted,
        leading=12,
    )

    elements: list[Any] = []

    # Banner Header
    header_table = Table(
        [
            [
                Paragraph(
                    f"SGI — Extrato Executivo Mensal ({data['month_label']})",
                    title_style,
                )
            ],
            [
                Paragraph(
                    f"Carteira: <b>{xml_escape(str(data['portfolio_name']))}</b> &nbsp;|&nbsp; "
                    f"Emissão: {_fmt_date(data['generated_at'])} &nbsp;|&nbsp; "
                    f"Fonte: Dados Canônicos DB-First",
                    subtitle_style,
                )
            ],
        ],
        colWidths=[18 * cm],
    )
    header_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), navy),
                ("LEFTPADDING", (0, 0), (-1, -1), 12),
                ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                ("TOPPADDING", (0, 0), (-1, 0), 10),
                ("BOTTOMPADDING", (0, -1), (-1, -1), 10),
            ]
        )
    )
    elements.append(header_table)
    elements.append(Spacer(1, 0.4 * cm))

    # 1. Resumo Patrimonial
    pat = data["patrimony"]
    elements.append(Paragraph("1. Evolução Patrimonial e Performance", section_style))
    if not pat["has_snapshot"]:
        elements.append(
            Paragraph(
                "Sem snapshot patrimonial consolidado para este mês de referência.",
                body_style,
            )
        )
    else:
        kpi_rows = [
            ["Patrimônio no Fechamento", "Custo Investido", "Resultado Latente", "TWR no Mês"],
            [
                _fmt_brl(pat["market_value"]),
                _fmt_brl(pat["cost_basis"]),
                _fmt_brl(pat["unrealized_pnl"]),
                _fmt_pct(pat["twr_month_pct"]),
            ],
            ["Fechamento Anterior", "Variação no Mês", "Aportes Líquidos", "Data de Fechamento"],
            [
                _fmt_brl(pat["previous_market_value"]),
                (
                    f"{_fmt_brl(pat['delta_brl'])} ({_fmt_pct(pat['delta_pct'])})"
                    if pat["delta_brl"] is not None
                    else "Indisponível"
                ),
                _fmt_brl(pat["net_external_flow"]),
                _fmt_date(pat["snapshot_date"]),
            ],
        ]
        kpi_table = Table(kpi_rows, colWidths=[4.5 * cm] * 4)
        kpi_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), slate_bg),
                    ("BACKGROUND", (0, 2), (-1, 2), slate_bg),
                    ("TEXTCOLOR", (0, 0), (-1, 0), muted),
                    ("TEXTCOLOR", (0, 2), (-1, 2), muted),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTNAME", (0, 2), (-1, 2), "Helvetica-Bold"),
                    ("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"),
                    ("FONTNAME", (0, 3), (-1, 3), "Helvetica"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                    ("GRID", (0, 0), (-1, -1), 0.5, border_col),
                    ("PADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        elements.append(kpi_table)
        if pat["has_partial_prices"]:
            elements.append(Spacer(1, 0.15 * cm))
            elements.append(
                Paragraph(
                    "Observação: o fechamento deste mês possui cobertura parcial de cotações.",
                    body_style,
                )
            )

    # 2. Comparativo vs Benchmarks
    bench = data["benchmarks"]
    elements.append(Paragraph("2. Rentabilidade vs. Benchmarks no Mês", section_style))
    bench_table = Table(
        [
            ["Carteira (TWR)", "CDI", "IBOVESPA", "IPCA"],
            [
                _fmt_pct(bench["portfolio_twr_pct"]),
                _fmt_pct(bench["cdi_pct"]),
                _fmt_pct(bench["ibov_pct"]),
                _fmt_pct(bench["ipca_pct"]),
            ],
        ],
        colWidths=[4.5 * cm] * 4,
    )
    bench_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), indigo),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("GRID", (0, 0), (-1, -1), 0.5, border_col),
                ("PADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    elements.append(bench_table)

    # 3. Alocacao por Classe
    elements.append(Paragraph("3. Alocação por Classe de Ativo", section_style))
    alloc = data["allocation"]
    if not alloc:
        elements.append(
            Paragraph("Sem posições alocadas no fechamento deste mês.", body_style)
        )
    else:
        alloc_rows = [["Classe", "Valor de Mercado", "Custo", "Resultado", "Alocação"]]
        for item in alloc:
            alloc_rows.append(
                [
                    item["label"],
                    _fmt_brl(item["market_value"]),
                    _fmt_brl(item["cost_basis"]),
                    _fmt_brl(item["unrealized_pnl"]),
                    _fmt_pct(item["percentage"], signed=False),
                ]
            )
        alloc_table = Table(
            alloc_rows, colWidths=[5.2 * cm, 3.6 * cm, 3.4 * cm, 3.4 * cm, 2.4 * cm]
        )
        alloc_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), navy),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, slate_bg]),
                    ("GRID", (0, 0), (-1, -1), 0.4, border_col),
                    ("PADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        elements.append(alloc_table)

    # 4. Proventos Recebidos no Mes
    divs = data["dividends"]
    elements.append(Paragraph("4. Proventos Recebidos no Mês", section_style))
    elements.append(
        Paragraph(
            f"Total Líquido: <b>{_fmt_brl(divs['total_net'])}</b> &nbsp;|&nbsp; "
            f"Total Bruto: {_fmt_brl(divs['total_gross'])} &nbsp;|&nbsp; "
            f"IR Retido (JCP): {_fmt_brl(divs['total_tax'])} &nbsp;|&nbsp; "
            f"Eventos (BRL): {divs['count']}",
            body_style,
        )
    )
    if divs.get("unavailable_fx_count", 0) > 0:
        fx_list = ", ".join(divs.get("unavailable_fx_currencies", []))
        elements.append(
            Paragraph(
                f"Cobertura cambial parcial: {divs['unavailable_fx_count']} provento(s) "
                f"em moeda estrangeira ({fx_list}) sem taxa PTAX consolidada não foram "
                f"somados aos totais em BRL.",
                body_style,
            )
        )
    elements.append(Spacer(1, 0.2 * cm))
    if divs["items"]:
        div_rows = [["Pagamento", "Ativo", "Tipo", "Qtd", "Valor/Cota", "Líquido"]]
        for ev in divs["items"]:
            div_rows.append(
                [
                    _fmt_date(ev["payment_date"]),
                    ev["ticker"],
                    ev["dividend_type"],
                    f"{ev['quantity']:,.4f}".rstrip("0").rstrip("."),
                    _fmt_brl(ev["value_per_unit"]),
                    _fmt_brl(ev["net_value"]),
                ]
            )
        div_table = Table(
            div_rows,
            colWidths=[2.6 * cm, 2.8 * cm, 3.2 * cm, 2.8 * cm, 3.3 * cm, 3.3 * cm],
            repeatRows=1,
        )
        div_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), navy),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("ALIGN", (3, 0), (-1, -1), "RIGHT"),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, slate_bg]),
                    ("GRID", (0, 0), (-1, -1), 0.4, border_col),
                    ("PADDING", (0, 0), (-1, -1), 4.5),
                ]
            )
        )
        elements.append(div_table)

    # 5. Resumo Fiscal do Mes
    fiscal = data["fiscal"]
    elements.append(Paragraph("5. Resumo Fiscal Mensal (Vendas & DARF)", section_style))
    fiscal_table = Table(
        [
            ["Total de Vendas", "Swing Trade", "Day Trade", "IR Devido", "IRRF", "IR a Recolher (DARF)"],
            [
                _fmt_brl(fiscal["total_vendas"]),
                _fmt_brl(fiscal["lucro_swing_trade"]),
                _fmt_brl(fiscal["lucro_day_trade"]),
                _fmt_brl(fiscal["ir_devido"]),
                _fmt_brl(fiscal["ir_retido_fonte"]),
                _fmt_brl(fiscal["ir_a_recolher"]),
            ],
        ],
        colWidths=[3.0 * cm] * 6,
    )
    fiscal_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), slate_bg),
                ("TEXTCOLOR", (0, 0), (-1, 0), navy),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 7.8),
                ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
                ("GRID", (0, 0), (-1, -1), 0.5, border_col),
                ("PADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    elements.append(fiscal_table)
    elements.append(Spacer(1, 0.5 * cm))
    elements.append(
        Paragraph(
            "Documento informativo gerado automaticamente pelo SGI v2 a partir dos "
            "registros canônicos da carteira. Não substitui informes oficiais de "
            "instituições financeiras ou assessoria contábil.",
            body_style,
        )
    )

    doc.build(elements)
    return buffer.getvalue()
