"""Exportadores PDF e CSV do IRPF canônico, no espelho das fichas da Receita Federal."""

from datetime import UTC, datetime
from io import BytesIO

from app.services.irpf_canonical_export_service import IrpfCanonicalExport

_STATUS_LABEL = {
    "darf_devida": "DARF a emitir",
    "acumulado_minimo": "Acumulado (< R$ 10) - nao emitir",
    "isento": "Isento (acoes <= R$ 20 mil)",
    "prejuizo": "Prejuizo a compensar",
    "compensado": "Prejuizo compensado",
    "sem_imposto": "Sem imposto",
}


def _today_label() -> str:
    return datetime.now(UTC).date().strftime("%d/%m/%Y")


def _brl(value) -> str:
    return (
        f"R$ {float(value or 0):,.2f}"
        .replace(",", "X")
        .replace(".", ",")
        .replace("X", ".")
    )


def _num(value) -> str:
    return (
        f"{float(value or 0):,.2f}"
        .replace(",", "X")
        .replace(".", ",")
        .replace("X", ".")
    )


def _qty(value) -> str:
    return (
        f"{float(value or 0):,.4f}"
        .replace(",", "X")
        .replace(".", ",")
        .replace("X", ".")
    )


def _date_br(iso: str | None) -> str:
    if not iso:
        return "-"
    try:
        y, m, d = iso.split("-")
        return f"{d}/{m}/{y}"
    except ValueError:
        return iso


def _checklist(report: IrpfCanonicalExport) -> list[list[str]]:
    rows = [["Ficha / Acao", "Valor", "Precisa DARF?"]]
    rows.append(["DARF Renda Variavel (Cod. 6015) no ano", _brl(report.total_payment_due_brl),
                 "SIM" if report.total_payment_due_brl > 0 else "NAO"])
    rows.append(["Isentos Cod. 09 - Dividendos de acoes",
                 _brl(sum(i.total_recebido for i in report.dividendos_acoes_br)), "NAO"])
    rows.append(["Isentos Cod. 26 - Rendimentos de FIIs",
                 _brl(sum(i.total_recebido for i in report.rendimentos_fii)), "NAO"])
    rows.append(["Isentos Cod. 20 - Lucro vendas acoes <= R$ 20 mil/mes",
                 _brl(report.lucro_isento_acoes_20k_brl), "NAO"])
    rows.append(["Isentos Cod. 12 - Renda Fixa isenta (LCI/LCA/CRI/CRA)",
                 _brl(sum(i.rendimento_brl for i in report.renda_fixa_isenta)), "NAO"])
    rows.append(["Exclusiva Cod. 10 - JCP (valor liquido)",
                 _brl(sum(i.total_liquido for i in report.jcp)), "NAO (retido na fonte)"])
    rows.append(["Exclusiva Cod. 06 - Renda Fixa / Tesouro (resgates)",
                 _brl(sum(i.rendimento_brl for i in report.renda_fixa_exclusiva)), "NAO (retido na fonte)"])
    if report.exterior.operacoes or report.dividendos_exterior:
        rows.append(["Exterior (Lei 14.754/2023) - resultado anual",
                     _brl(report.exterior.resultado_liquido_brl), "NAO (apuracao na DAA)"])
    rows.append(["Prejuizo acumulado operacoes comuns",
                 _brl(report.closing_common_loss_carryforward_total_brl), "-"])
    rows.append(["Prejuizo acumulado Day Trade",
                 _brl(report.closing_day_trade_loss_carryforward_brl), "-"])
    rows.append(["Imposto < R$ 10 acumulado p/ proximo ano",
                 _brl(report.closing_accumulated_tax_brl), "-"])
    return rows


def generate_irpf_pdf(report: IrpfCanonicalExport) -> bytes:
    """Gera PDF do relatorio IRPF canonico e retorna os bytes do arquivo."""

    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import cm
        from reportlab.platypus import (
            PageBreak,
            Paragraph,
            SimpleDocTemplate,
            Spacer,
            Table,
            TableStyle,
        )
    except ImportError as exc:
        raise RuntimeError(
            "reportlab nao instalado. Adicione 'reportlab' ao requirements.txt."
        ) from exc

    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer, pagesize=A4,
        rightMargin=1.5 * cm, leftMargin=1.5 * cm, topMargin=1.5 * cm, bottomMargin=1.5 * cm,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("T", parent=styles["Heading1"], fontSize=16, spaceAfter=10)
    h2 = ParagraphStyle("H2", parent=styles["Heading2"], fontSize=12, spaceAfter=6, spaceBefore=12)
    normal = styles["Normal"]
    small = ParagraphStyle("S", parent=normal, fontSize=7.5, leading=9)
    header_color = colors.HexColor("#1e3a5f")
    alternate_color = colors.HexColor("#f0f4f8")

    def table(data, widths=None):
        result = Table(data, colWidths=widths, repeatRows=1)
        result.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), header_color),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 7.5),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, alternate_color]),
            ("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ]))
        return result

    def note(text):
        return Paragraph(text, small)

    y = report.year
    story = [
        Paragraph(f"Relatorio IRPF - Ano-base {y}", title_style),
        Paragraph(f"Carteira ID: {report.portfolio_id} | Gerado em: {_today_label()}", normal),
        Spacer(1, 0.3 * cm),
        Paragraph("Resumo e Checklist da Declaracao", h2),
        table(_checklist(report), [10 * cm, 4 * cm, 4 * cm]),
        note("Renda Fixa, Tesouro Direto e JCP ja tem o IR retido na fonte e NUNCA geram DARF. "
             "Confira sempre os valores com o Informe de Rendimentos da corretora."),
    ]

    # Bens e Direitos
    story.extend([PageBreak(), Paragraph("Bens e Direitos", h2)])
    if report.bens_direitos:
        rows = [["Grupo", "Cod.", "Ativo", f"31/12/{y - 1}", f"31/12/{y}"]]
        for item in report.bens_direitos:
            rows.append([item.codigo_grupo, item.codigo_irpf, item.ticker,
                         _brl(item.situacao_anterior_brl), _brl(item.situacao_atual_brl)])
        story.append(table(rows, [1.5 * cm, 1.3 * cm, 7 * cm, 4 * cm, 4 * cm]))
        story.append(Spacer(1, 0.3 * cm))
        story.append(Paragraph("Discriminacoes (copiar no Programa IRPF)", h2))
        for item in report.bens_direitos:
            story.append(note(f"<b>{item.codigo_grupo}/{item.codigo_irpf} - {item.ticker}</b> "
                              f"({item.pais_codigo}): {item.discriminacao}"))
    else:
        story.append(Paragraph("Nenhuma posicao encontrada.", normal))

    # Rendimentos Isentos
    story.extend([PageBreak(), Paragraph("Rendimentos Isentos e Nao Tributaveis", h2)])
    rows = [["Cod.", "Ativo", "Descricao", "Valor"]]
    for i in report.dividendos_acoes_br:
        rows.append(["09", i.ticker, "Lucros e dividendos recebidos", _brl(i.total_recebido)])
    for i in report.rendimentos_fii:
        rows.append(["26", i.ticker, "Rendimentos de FII", _brl(i.total_recebido)])
    if report.lucro_isento_acoes_20k_brl > 0:
        rows.append(["20", "-", "Ganhos liquidos em acoes (vendas <= R$ 20 mil/mes)",
                     _brl(report.lucro_isento_acoes_20k_brl)])
    for i in report.renda_fixa_isenta:
        rows.append(["12", i.nome, f"Rendimento isento ({i.product_type})", _brl(i.rendimento_brl)])
    story.append(table(rows, [1.3 * cm, 5 * cm, 8 * cm, 3.5 * cm]) if len(rows) > 1
                 else Paragraph("Nenhum rendimento isento no ano.", normal))
    if report.amortizacoes_fii:
        story.append(note("Amortizacoes de FII (reduzem o custo em Bens e Direitos, nao sao rendimento): "
                          + ", ".join(f"{a.ticker} {_brl(a.total_recebido)}" for a in report.amortizacoes_fii)))

    # Tributacao Exclusiva
    story.append(Paragraph("Rendimentos Sujeitos a Tributacao Exclusiva (IR ja retido - sem DARF)", h2))
    rows = [["Cod.", "Ativo", "Bruto", "IR retido", "Valor a declarar"]]
    for j in report.jcp:
        rows.append(["10", j.ticker, _brl(j.total_bruto), _brl(j.ir_retido), _brl(j.total_liquido)])
    for r in report.renda_fixa_exclusiva:
        rows.append(["06", r.nome, _brl(r.valor_resgate_brl), "Na fonte", _brl(r.rendimento_brl)])
    story.append(table(rows, [1.3 * cm, 6 * cm, 3.5 * cm, 3 * cm, 4 * cm]) if len(rows) > 1
                 else Paragraph("Nenhum rendimento de tributacao exclusiva no ano.", normal))
    story.append(note("Cod. 06: confirme o rendimento liquido no Informe da instituicao financeira "
                      "(o valor aqui e estimado pelo principal aplicado)."))

    # Renda Variavel
    story.extend([PageBreak(), Paragraph("Renda Variavel - Apuracao Mensal (DARF Cod. 6015)", h2)])
    if report.ganhos_mensais:
        rows = [["Mes", "Vendas", "Resultado", "Isento", "Base", "IR bruto", "IRRF", "DARF", "Status"]]
        for m in report.ganhos_mensais:
            rows.append([m.mes, _brl(m.total_vendas), _brl(m.lucro_bruto), _brl(m.isencao_aplicada),
                         _brl(m.base_calculo), _brl(m.ir_devido_swing + m.ir_devido_day_trade),
                         _brl(m.ir_retido_fonte), _brl(m.ir_a_recolher),
                         _STATUS_LABEL.get(m.status_darf, m.status_darf)])
        story.append(table(rows))
        for m in report.ganhos_mensais:
            if m.ir_a_recolher > 0:
                story.append(note(f"{m.mes}: emitir DARF 6015 de {_brl(m.ir_a_recolher)} "
                                  f"com vencimento em {_date_br(m.vencimento_darf)}."))
    else:
        story.append(Paragraph("Nenhuma venda em bolsa no ano.", normal))

    # Exterior & Cripto
    if report.exterior.operacoes or report.dividendos_exterior or report.cripto_mensal:
        story.extend([PageBreak(), Paragraph("Exterior (Lei 14.754/2023) e Criptoativos", h2)])
        if report.exterior.operacoes:
            story.append(note(report.exterior.observacao))
            story.append(table([["Vendas", "Custo", "Resultado", "IR estimado DAA (15%)"],
                                [_brl(report.exterior.total_vendas_brl), _brl(report.exterior.total_custo_brl),
                                 _brl(report.exterior.resultado_liquido_brl),
                                 _brl(report.exterior.imposto_estimado_daa)]]))
        if report.dividendos_exterior:
            rows = [["Ativo", "Tipo", "Bruto", "Retido exterior", "Liquido"]]
            for d in report.dividendos_exterior:
                rows.append([d.ticker, d.asset_type, _brl(d.total_bruto_brl),
                             _brl(d.imposto_retido_brl), _brl(d.total_liquido_brl)])
            story.append(Spacer(1, 0.2 * cm))
            story.append(table(rows))
        if report.cripto_mensal:
            rows = [["Mes", "Vendas", "Resultado", "Isento (<= R$ 35 mil)?"]]
            for c in report.cripto_mensal:
                rows.append([c.mes, _brl(c.total_vendas_brl), _brl(c.lucro_bruto_brl),
                             "SIM" if c.isento_limite_35k else "NAO - apurar GCAP"])
            story.append(Spacer(1, 0.2 * cm))
            story.append(table(rows))

    document.build(story)
    return buffer.getvalue()


def generate_irpf_csv(report: IrpfCanonicalExport) -> str:
    """Gera CSV canonico com separador ponto-e-virgula para locale PT-BR."""

    import csv
    from io import StringIO

    buffer = StringIO()
    w = csv.writer(buffer, delimiter=";", quotechar='"', lineterminator="\n")
    y = report.year

    w.writerow(["RELATÓRIO IRPF", y])
    w.writerow(["Carteira ID", report.portfolio_id])
    w.writerow(["Gerado em", _today_label()])
    w.writerow([])
    w.writerow(["RESUMO E CHECKLIST DA DECLARAÇÃO"])
    for row in _checklist(report):
        w.writerow([c.replace("R$ ", "") if c.startswith("R$ ") else c for c in row])
    w.writerow([])

    w.writerow(["BENS E DIREITOS"])
    w.writerow(["Grupo", "Codigo", "Ticker", "Nome", "Pais", "Quantidade", "Custo Medio",
                f"Situacao 31/12/{y - 1}", f"Situacao 31/12/{y}", "Discriminacao"])
    for i in report.bens_direitos:
        w.writerow([i.codigo_grupo, i.codigo_irpf, i.ticker, i.nome, i.pais_codigo, _qty(i.quantidade),
                    _num(i.custo_medio), _num(i.situacao_anterior_brl), _num(i.situacao_atual_brl),
                    i.discriminacao])
    if report.bens_direitos:
        w.writerow(["TOTAL", "", "", "", "", "", "", _num(report.total_bens_direitos_anterior_brl),
                    _num(report.total_bens_direitos_brl), ""])
    w.writerow([])

    w.writerow(["RENDIMENTOS ISENTOS E NÃO TRIBUTÁVEIS"])
    w.writerow(["Codigo", "Ticker", "Descricao", "Valor"])
    for i in report.dividendos_acoes_br:
        w.writerow(["09", i.ticker, "Lucros e dividendos recebidos", _num(i.total_recebido)])
    for i in report.rendimentos_fii:
        w.writerow(["26", i.ticker, "Rendimentos de FII", _num(i.total_recebido)])
    if report.lucro_isento_acoes_20k_brl > 0:
        w.writerow(["20", "", "Ganhos liquidos em acoes (vendas <= R$ 20 mil/mes)",
                    _num(report.lucro_isento_acoes_20k_brl)])
    for i in report.renda_fixa_isenta:
        w.writerow(["12", i.nome, f"Rendimento isento ({i.product_type})", _num(i.rendimento_brl)])
    for a in report.amortizacoes_fii:
        w.writerow(["AMORT", a.ticker, "Amortizacao FII (reduz custo em Bens e Direitos)",
                    _num(a.total_recebido)])
    w.writerow([])

    w.writerow(["TRIBUTAÇÃO EXCLUSIVA NA FONTE (SEM DARF)"])
    w.writerow(["Codigo", "Ativo", "Bruto", "IR Retido", "Valor a declarar"])
    for j in report.jcp:
        w.writerow(["10", j.ticker, _num(j.total_bruto), _num(j.ir_retido), _num(j.total_liquido)])
    for r in report.renda_fixa_exclusiva:
        w.writerow(["06", r.nome, _num(r.valor_resgate_brl), "Na fonte", _num(r.rendimento_brl)])
    w.writerow([])

    w.writerow(["RENDA VARIÁVEL - APURAÇÃO MENSAL (DARF 6015)"])
    w.writerow(["Mes", "Vendas", "Resultado", "Lucro Isento", "Prejuizo Compensado", "Base Calculo",
                "IR Swing", "IR Day Trade", "IRRF", "DARF", "Saldo < R$10", "Vencimento", "Status"])
    for m in report.ganhos_mensais:
        w.writerow([m.mes, _num(m.total_vendas), _num(m.lucro_bruto), _num(m.isencao_aplicada),
                    _num(m.prejuizo_compensado_swing + m.prejuizo_compensado_day_trade),
                    _num(m.base_calculo), _num(m.ir_devido_swing), _num(m.ir_devido_day_trade),
                    _num(m.ir_retido_fonte), _num(m.ir_a_recolher), _num(m.saldo_acumulado_final),
                    _date_br(m.vencimento_darf) if m.ir_a_recolher > 0 else "",
                    _STATUS_LABEL.get(m.status_darf, m.status_darf)])
    w.writerow([])
    w.writerow(["OPERAÇÕES DETALHADAS"])
    w.writerow(["Data", "Ticker", "Tipo", "Quantidade", "Preco Venda", "Custo Medio",
                "Resultado", "Day Trade?", "Isento?", "Aliquota"])
    for m in report.ganhos_mensais:
        for s in m.vendas:
            w.writerow([s.data, s.ticker, s.asset_type, _qty(s.quantidade), _num(s.preco_venda),
                        _num(s.custo_aquisicao), _num(s.lucro_bruto),
                        "SIM" if s.is_day_trade else "NAO", "SIM" if s.is_isento else "NAO",
                        f"{s.aliquota * 100:.0f}%"])
    w.writerow([])

    if report.exterior.operacoes or report.dividendos_exterior:
        w.writerow(["EXTERIOR (LEI 14.754/2023 - DAA ANUAL 15%, SEM DARF MENSAL)"])
        w.writerow(["Vendas", "Custo", "Resultado", "IR estimado DAA"])
        w.writerow([_num(report.exterior.total_vendas_brl), _num(report.exterior.total_custo_brl),
                    _num(report.exterior.resultado_liquido_brl), _num(report.exterior.imposto_estimado_daa)])
        w.writerow(["Ativo", "Tipo", "Bruto", "Retido Exterior", "Liquido"])
        for d in report.dividendos_exterior:
            w.writerow([d.ticker, d.asset_type, _num(d.total_bruto_brl), _num(d.imposto_retido_brl),
                        _num(d.total_liquido_brl)])
        w.writerow([])

    if report.cripto_mensal:
        w.writerow(["CRIPTOATIVOS"])
        w.writerow(["Mes", "Vendas", "Resultado", "Isento <= R$ 35 mil"])
        for c in report.cripto_mensal:
            w.writerow([c.mes, _num(c.total_vendas_brl), _num(c.lucro_bruto_brl),
                        "SIM" if c.isento_limite_35k else "NAO"])

    return buffer.getvalue()
