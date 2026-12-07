"""
Schemas do modulo IRPF.

Cobre:
  - Bens e Direitos (posicao em 31/12/(ano-1) e 31/12/(ano) com codigos RFB atuais)
  - Ganhos de Capital mensais (Renda Variavel BR unificada ao motor canonico)
  - Regimes especiais separados (Renda Fixa/Tesouro na fonte, Exterior Lei 14.754/2023, Cripto)
  - Rendimentos Isentos (Cod. 09 Acoes, Cod. 26 FIIs, Cod. 20 Vendas Isentas, Cod. 12 RF Isenta)
  - Tributacao Exclusiva na Fonte (Cod. 10 JCP, Cod. 06 Renda Fixa / Tesouro)
  - Resumo anual consolidado e contratos canonicos publicos versionados
"""
from decimal import Decimal

from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# Bens e Direitos
# ---------------------------------------------------------------------------


class BemDireito(BaseModel):
    """
    Posicao de um ativo em 31/12 do ano-base para declaracao.
    Segue a tabela vigente da Receita Federal (Grupo + Codigo de 2 digitos).
    """
    ticker:                str
    nome:                  str
    asset_type:            str
    codigo_irpf:           str           # Codigo de 2 digitos dentro do grupo (ex: "01", "03", "09")
    grupo_irpf:            str           # ex: "03 - Participacoes Societarias"
    quantidade:            float
    custo_medio:           float         # preco medio de aquisicao em BRL
    custo_total:           float         # quantidade * custo_medio em 31/12/(ano)
    moeda:                 str = "BRL"
    cnpj_fundo:            str | None = None
    country:               str | None = None
    codigo_grupo:          str = ""      # ex: "03", "04", "07", "08"
    descricao_codigo:      str = ""      # descricao oficial do codigo RFB
    pais_codigo:           str = "105 - Brasil"
    situacao_anterior_brl: float = 0.0   # custo total em 31/12/(ano-1)
    situacao_atual_brl:    float = 0.0   # custo total em 31/12/(ano)
    discriminacao:         str = ""      # texto pronto para copiar no Programa IRPF
    encerrada_no_ano:      bool = False  # True se tinha saldo em ano-1 e zerou no ano
    is_isento_ir:          bool | None = None


class IrpfAssetsAssessmentOut(BaseModel):
    schema_version: str
    portfolio_id: int
    year: int
    items: list[BemDireito]
    total_cost_brl: Decimal
    total_previous_cost_brl: Decimal = Decimal("0.00")


# ---------------------------------------------------------------------------
# Ganhos de Capital (Renda Variavel BR) e Regimes Separados
# ---------------------------------------------------------------------------


class VendaMensal(BaseModel):
    """
    Venda individual dentro de um mes para calculo de ganho de capital em bolsa BR.
    """
    ticker:            str
    asset_type:        str
    data:              str           # "YYYY-MM-DD"
    quantidade:        float
    preco_venda:       float         # por unidade em BRL
    custo_aquisicao:   float         # custo medio na data da venda em BRL
    lucro_bruto:       float         # resultado liquido realizado (ja deduzindo taxas)
    is_day_trade:      bool = False
    is_isento:         bool = False  # True somente para ACAO swing com vendas <= R$ 20k no mes
    ir_retido:         float = 0.0   # IRRF dedo-duro estimado (0,005% comum / 1% DT)
    aliquota:          float = 0.15  # 0.15 (ACAO/ETF/BDR) ou 0.20 (FII/FIAGRO/DT)
    grupo_fiscal:      str = ""      # "stocks", "etf", "bdr", "real_estate_funds", "day_trade"


class GanhoCapitalMensal(BaseModel):
    """
    Consolidado mensal de ganhos/perdas de Renda Variavel BR (DARF Codigo 6015).
    Valores 100% alinhados ao motor canonico de apuracao anual integrada.
    """
    mes:                           str      # "YYYY-MM"
    total_vendas:                  float
    total_custo:                   float
    lucro_bruto:                   float
    lucro_day_trade:               float
    lucro_swing_trade:             float
    isencao_aplicada:              float    # lucro isento em vendas de ACAO <= R$ 20k (Ficha Isentos Cod. 20)
    base_calculo:                  float    # lucro tributavel apos isencoes e compensacao de prejuizos
    aliquota_swing:                float    # 0.15 (acoes/ETFs/BDRs) ou 0.20 (FIIs)
    aliquota_day_trade:            float    # 0.20
    ir_devido_swing:               float
    ir_devido_day_trade:           float
    ir_retido_fonte:               float
    ir_a_recolher:                 float    # DARF efetivamente a emitir no mes (apos IRRF e minimo R$ 10)
    vendas:                        list[VendaMensal] = Field(default_factory=list)
    total_vendas_acoes_swing:      float = 0.0
    prejuizo_compensado_swing:     float = 0.0
    prejuizo_compensado_day_trade: float = 0.0
    ir_liquido_mes:                float = 0.0   # imposto liquido antes da regra do minimo R$ 10
    saldo_acumulado_final:         float = 0.0   # imposto < R$ 10 transportado para o mes seguinte
    status_darf:                   str = "sem_imposto"  # darf_devida | acumulado_minimo | isento | prejuizo | compensado | sem_imposto
    codigo_darf:                   str = "6015"
    vencimento_darf:               str | None = None


class ExteriorVendaItem(BaseModel):
    """Alienacao de ativo no exterior (STOCK / ETF_INTERNACIONAL — Lei 14.754/2023)."""
    ticker:          str
    asset_type:      str
    data:            str
    quantidade:      float
    valor_venda_brl: float
    custo_brl:       float
    lucro_bruto_brl: float


class ExteriorVendaResumo(BaseModel):
    """Consolidado anual de alienacoes no exterior (DAA anual 15%, sem DARF mensal)."""
    total_vendas_brl:       float = 0.0
    total_custo_brl:        float = 0.0
    resultado_liquido_brl:  float = 0.0
    imposto_estimado_daa:   float = 0.0   # 15% sobre ganho liquido anual positivo na DAA
    precisa_darf_mensal:    bool = False
    regime:                 str = "Lei 14.754/2023 — Apuracao Anual na DAA (15%)"
    observacao:             str = (
        "A partir de 2024, ganhos e perdas em aplicacoes no exterior sao apurados "
        "anualmente na Declaração de Ajuste Anual (15%), sem emissao de DARF mensal."
    )
    operacoes:              list[ExteriorVendaItem] = Field(default_factory=list)


class CriptoMensalResumo(BaseModel):
    """Consolidado mensal de alienacoes de criptoativos (regra propria fora da B3)."""
    mes:                  str
    total_vendas_brl:     float
    total_custo_brl:      float
    lucro_bruto_brl:      float
    isento_limite_35k:    bool
    regime:               str = "Criptoativos — Isencao ate R$ 35.000/mes (exchanges no Brasil)"
    observacao:           str = (
        "Vendas mensais ate R$ 35.000 em corretoras nacionais sao isentas. "
        "Acima disso, apure via GCAP (DARF Cod. 4600, aliquota a partir de 15%). "
        "Para exchanges no exterior, aplica-se a Lei 14.754/2023 (15% anual na DAA, sem isencao)."
    )
    operacoes:            list[ExteriorVendaItem] = Field(default_factory=list)


class IrpfCapitalGainsAssessmentOut(BaseModel):
    schema_version: str
    portfolio_id: int
    year: int
    months: list[GanhoCapitalMensal]
    total_sales_brl: Decimal
    total_gross_profit_brl: Decimal
    total_tax_due_brl: Decimal
    total_exempt_stock_profit_brl: Decimal = Decimal("0.00")
    exterior: ExteriorVendaResumo = Field(default_factory=ExteriorVendaResumo)
    cripto_mensal: list[CriptoMensalResumo] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Rendimentos
# ---------------------------------------------------------------------------


class RendimentoIsento(BaseModel):
    """
    Rendimento isento recebido no ano (Cod. 09 Acoes BR, Cod. 26 FIIs, etc.).
    """
    ticker:            str
    asset_type:        str
    total_recebido:    float
    quantidade_pgtos:  int
    nome:              str = ""
    codigo_ficha_irpf: str = "09"
    ficha_irpf:        str = "Rendimentos Isentos e Nao Tributaveis"
    descricao_codigo:  str = "09 - Lucros e dividendos recebidos"


class JCPItem(BaseModel):
    """
    Juros sobre Capital Proprio: tributado exclusivamente na fonte (15% — Cod. 10).
    NAO gera DARF; informar o valor liquido na ficha de Tributacao Exclusiva.
    """
    ticker:            str
    total_bruto:       float
    ir_retido:         float   # 15% ja retido na fonte pelo emissor/escriturador
    total_liquido:     float   # valor a informar na ficha Tributacao Exclusiva (Cod. 10)
    nome:              str = ""
    codigo_ficha_irpf: str = "10"
    precisa_darf:      bool = False


class RendimentoRendaFixaItem(BaseModel):
    """
    Resgate/rendimento de Renda Fixa ou Tesouro Direto.
    NUNCA gera DARF: ou e Tributacao Exclusiva na Fonte (Cod. 06) ou Isento (Cod. 12).
    """
    ticker:              str
    nome:                str
    asset_type:          str
    product_type:        str = ""
    emissor:             str | None = None
    data_resgate:        str
    valor_resgate_brl:   float
    custo_principal_brl: float
    rendimento_brl:      float
    is_isento:           bool
    codigo_ficha_irpf:   str          # "12" (isento) ou "06" (exclusiva na fonte)
    ficha_irpf:          str
    precisa_darf:        bool = False
    observacao:          str = ""


class RendimentoExteriorItem(BaseModel):
    """
    Dividendos/rendimentos de ativos no exterior (STOCK / ETF_INTERNACIONAL) ou BDRs.
    Nao entram em Dividendos Isentos do Brasil.
    """
    ticker:              str
    nome:                str = ""
    asset_type:          str
    moeda_origem:        str = "USD"
    total_bruto_brl:     float
    imposto_retido_brl:  float = 0.0
    total_liquido_brl:   float
    quantidade_pgtos:    int
    regime:              str = "Lei 14.754/2023 — Aplicacoes no Exterior (DAA 15%)"
    precisa_darf_mensal: bool = False
    observacao:          str = ""


class IrpfIncomeAssessmentOut(BaseModel):
    schema_version: str
    portfolio_id: int
    year: int
    dividends: list[RendimentoIsento]
    jcp: list[JCPItem]
    total_dividends_brl: Decimal
    total_jcp_gross_brl: Decimal
    total_jcp_withholding_brl: Decimal
    total_jcp_net_brl: Decimal
    dividendos_acoes_br: list[RendimentoIsento] = Field(default_factory=list)
    rendimentos_fii: list[RendimentoIsento] = Field(default_factory=list)
    amortizacoes_fii: list[RendimentoIsento] = Field(default_factory=list)
    lucro_isento_acoes_20k_brl: Decimal = Decimal("0.00")
    renda_fixa_isenta: list[RendimentoRendaFixaItem] = Field(default_factory=list)
    renda_fixa_exclusiva: list[RendimentoRendaFixaItem] = Field(default_factory=list)
    dividendos_exterior: list[RendimentoExteriorItem] = Field(default_factory=list)
    total_renda_fixa_isenta_brl: Decimal = Decimal("0.00")
    total_renda_fixa_exclusiva_brl: Decimal = Decimal("0.00")
    total_dividendos_exterior_brl: Decimal = Decimal("0.00")


# ---------------------------------------------------------------------------
# Resumo
# ---------------------------------------------------------------------------


class IRPFResumo(BaseModel):
    """
    Totais anuais consolidados para o quadro-resumo da declaracao.
    """
    ano:                           int
    total_bens_direitos:           float   # custo total dos ativos em 31/12
    total_vendas_ano:              float
    lucro_tributavel_swing:        float
    lucro_tributavel_day_trade:    float
    ir_swing_trade_devido:         float
    ir_day_trade_devido:           float
    ir_retido_fonte_total:         float
    ir_a_recolher_total:           float   # saldo a pagar
    total_dividendos_isentos:      float
    total_jcp_bruto:               float
    total_jcp_ir_retido:           float
    prejuizo_acumulado:            float   # prejuizo a compensar em meses futuros


# ---------------------------------------------------------------------------
# Envelope de resposta
# ---------------------------------------------------------------------------


class IRPFReportOut(BaseModel):
    """
    Resposta completa do endpoint GET /{portfolio_id}/irpf/{year}.
    """
    portfolio_id:    int
    ano:             int
    bens_direitos:   list[BemDireito] = []
    ganhos_mensais:  list[GanhoCapitalMensal] = []
    dividendos:      list[RendimentoIsento] = []
    jcp:             list[JCPItem] = []
    resumo:          IRPFResumo


# ---------------------------------------------------------------------------
# Apuracao anual canonica
# ---------------------------------------------------------------------------


class IrpfMonthlyAssessmentOut(BaseModel):
    competence_month: str
    swing_gross_tax_due_brl: Decimal
    swing_withholding_brl: Decimal
    swing_net_tax_due_brl: Decimal
    day_trade_gross_tax_due_brl: Decimal
    day_trade_withholding_brl: Decimal
    day_trade_net_tax_due_brl: Decimal
    total_net_tax_due_brl: Decimal
    payment_due_brl: Decimal
    closing_accumulated_tax_brl: Decimal
    darf_code: str = "6015"
    due_date: str | None = None
    exempt_stock_profit_brl: Decimal = Decimal("0.00")
    swing_loss_used_brl: Decimal = Decimal("0.00")
    day_trade_loss_used_brl: Decimal = Decimal("0.00")
    status: str = "sem_imposto"


class IrpfAnnualAssessmentOut(BaseModel):
    schema_version: str
    portfolio_id: int
    year: int
    monthly: list[IrpfMonthlyAssessmentOut]
    total_gross_tax_due_brl: Decimal
    total_withholding_brl: Decimal
    total_net_tax_due_brl: Decimal
    total_payment_due_brl: Decimal
    closing_accumulated_tax_brl: Decimal
    closing_common_withholding_balance_brl: Decimal
    closing_day_trade_withholding_balance_brl: Decimal
    closing_day_trade_loss_carryforward_brl: Decimal
    total_exempt_stock_profit_brl: Decimal = Decimal("0.00")
    closing_common_loss_carryforward_by_group: dict[str, Decimal] = Field(
        default_factory=dict
    )
    closing_common_loss_carryforward_total_brl: Decimal = Decimal("0.00")
