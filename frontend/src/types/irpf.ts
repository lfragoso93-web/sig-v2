/**
 * Tipos TypeScript espelho dos schemas Pydantic do módulo IRPF.
 */

export interface BemDireito {
  ticker: string
  nome: string
  asset_type: string
  codigo_irpf: string
  grupo_irpf: string
  quantidade: number
  custo_medio: number
  custo_total: number
  moeda: string
  cnpj_fundo?: string | null
  country?: string | null
  codigo_grupo?: string
  descricao_codigo?: string
  pais_codigo?: string
  situacao_anterior_brl?: number
  situacao_atual_brl?: number
  discriminacao?: string
  encerrada_no_ano?: boolean
  is_isento_ir?: boolean | null
}

export interface VendaMensal {
  ticker: string
  asset_type: string
  data: string
  quantidade: number
  preco_venda: number
  custo_aquisicao: number
  lucro_bruto: number
  is_day_trade: boolean
  is_isento: boolean
  ir_retido: number
  aliquota?: number
  grupo_fiscal?: string
}

export type DarfStatus =
  | 'darf_devida'
  | 'acumulado_minimo'
  | 'isento'
  | 'prejuizo'
  | 'compensado'
  | 'sem_imposto'

export interface GanhoCapitalMensal {
  mes: string
  total_vendas: number
  total_custo: number
  lucro_bruto: number
  lucro_day_trade: number
  lucro_swing_trade: number
  isencao_aplicada: number
  base_calculo: number
  aliquota_swing: number
  aliquota_day_trade: number
  ir_devido_swing: number
  ir_devido_day_trade: number
  ir_retido_fonte: number
  ir_a_recolher: number
  vendas: VendaMensal[]
  total_vendas_acoes_swing?: number
  prejuizo_compensado_swing?: number
  prejuizo_compensado_day_trade?: number
  ir_liquido_mes?: number
  saldo_acumulado_final?: number
  status_darf?: DarfStatus | string
  codigo_darf?: string
  vencimento_darf?: string | null
}

export interface ExteriorVendaItem {
  ticker: string
  asset_type: string
  data: string
  quantidade: number
  valor_venda_brl: number
  custo_brl: number
  lucro_bruto_brl: number
}

export interface ExteriorVendaResumo {
  total_vendas_brl: number
  total_custo_brl: number
  resultado_liquido_brl: number
  imposto_estimado_daa: number
  precisa_darf_mensal: boolean
  regime: string
  observacao: string
  operacoes: ExteriorVendaItem[]
}

export interface CriptoMensalResumo {
  mes: string
  total_vendas_brl: number
  total_custo_brl: number
  lucro_bruto_brl: number
  isento_limite_35k: boolean
  regime: string
  observacao: string
  operacoes: ExteriorVendaItem[]
}

export interface RendimentoIsento {
  ticker: string
  asset_type: string
  total_recebido: number
  quantidade_pgtos: number
  nome?: string
  codigo_ficha_irpf?: string
  ficha_irpf?: string
  descricao_codigo?: string
}

export interface JCPItem {
  ticker: string
  total_bruto: number
  ir_retido: number
  total_liquido: number
  nome?: string
  codigo_ficha_irpf?: string
  precisa_darf?: boolean
}

export interface RendimentoRendaFixaItem {
  ticker: string
  nome: string
  asset_type: string
  product_type: string
  emissor?: string | null
  data_resgate: string
  valor_resgate_brl: number
  custo_principal_brl: number
  rendimento_brl: number
  is_isento: boolean
  codigo_ficha_irpf: string
  ficha_irpf: string
  precisa_darf: boolean
  observacao: string
}

export interface RendimentoExteriorItem {
  ticker: string
  nome?: string
  asset_type: string
  moeda_origem: string
  total_bruto_brl: number
  imposto_retido_brl: number
  total_liquido_brl: number
  quantidade_pgtos: number
  regime: string
  precisa_darf_mensal: boolean
  observacao: string
}

export interface IRPFResumo {
  ano: number
  total_bens_direitos: number
  total_vendas_ano: number
  lucro_tributavel_swing: number
  lucro_tributavel_day_trade: number
  ir_swing_trade_devido: number
  ir_day_trade_devido: number
  ir_retido_fonte_total: number
  ir_a_recolher_total: number
  total_dividendos_isentos: number
  total_jcp_bruto: number
  total_jcp_ir_retido: number
  prejuizo_acumulado: number
}

export interface IRPFReportOut {
  portfolio_id: number
  ano: number
  bens_direitos: BemDireito[]
  ganhos_mensais: GanhoCapitalMensal[]
  dividendos: RendimentoIsento[]
  jcp: JCPItem[]
  resumo: IRPFResumo
}

export interface IRPFCanonicalMonthlyAssessment {
  competence_month: string
  swing_gross_tax_due_brl: string
  swing_withholding_brl: string
  swing_net_tax_due_brl: string
  day_trade_gross_tax_due_brl: string
  day_trade_withholding_brl: string
  day_trade_net_tax_due_brl: string
  total_net_tax_due_brl: string
  payment_due_brl: string
  closing_accumulated_tax_brl: string
  darf_code?: string
  due_date?: string | null
  exempt_stock_profit_brl?: string
  swing_loss_used_brl?: string
  day_trade_loss_used_brl?: string
  status?: DarfStatus | string
}

export interface IRPFCanonicalAnnualAssessment {
  schema_version: 'irpf-annual-assessment.v1'
  portfolio_id: number
  year: number
  monthly: IRPFCanonicalMonthlyAssessment[]
  total_gross_tax_due_brl: string
  total_withholding_brl: string
  total_net_tax_due_brl: string
  total_payment_due_brl: string
  closing_accumulated_tax_brl: string
  closing_common_withholding_balance_brl: string
  closing_day_trade_withholding_balance_brl: string
  closing_day_trade_loss_carryforward_brl: string
  total_exempt_stock_profit_brl?: string
  closing_common_loss_carryforward_by_group?: Record<string, string>
  closing_common_loss_carryforward_total_brl?: string
}

export interface IRPFCanonicalAssetsAssessment {
  schema_version: 'irpf-assets-assessment.v1'
  portfolio_id: number
  year: number
  items: BemDireito[]
  total_cost_brl: string
  total_previous_cost_brl?: string
}

export interface IRPFCanonicalCapitalGainsAssessment {
  schema_version: 'irpf-capital-gains-assessment.v1'
  portfolio_id: number
  year: number
  months: GanhoCapitalMensal[]
  total_sales_brl: string
  total_gross_profit_brl: string
  total_tax_due_brl: string
  total_exempt_stock_profit_brl?: string
  exterior?: ExteriorVendaResumo
  cripto_mensal?: CriptoMensalResumo[]
}

export interface IRPFCanonicalIncomeAssessment {
  schema_version: 'irpf-income-assessment.v1'
  portfolio_id: number
  year: number
  dividends: RendimentoIsento[]
  jcp: JCPItem[]
  total_dividends_brl: string
  total_jcp_gross_brl: string
  total_jcp_withholding_brl: string
  total_jcp_net_brl: string
  dividendos_acoes_br?: RendimentoIsento[]
  rendimentos_fii?: RendimentoIsento[]
  amortizacoes_fii?: RendimentoIsento[]
  lucro_isento_acoes_20k_brl?: string
  renda_fixa_isenta?: RendimentoRendaFixaItem[]
  renda_fixa_exclusiva?: RendimentoRendaFixaItem[]
  dividendos_exterior?: RendimentoExteriorItem[]
  total_renda_fixa_isenta_brl?: string
  total_renda_fixa_exclusiva_brl?: string
  total_dividendos_exterior_brl?: string
}
