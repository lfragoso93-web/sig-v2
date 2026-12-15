import api from './api'

export interface ProventosSummary {
  total_recebido: number
  total_liquido_recebido: number
  total_bruto_recebido: number
  total_a_receber: number
  total_liquido_a_receber: number
  total_bruto_a_receber: number
  total_12m: number
  media_mensal_12m: number
  eventos_nao_cash: number
}

export type ProventoStatus = 'RECEBIDO' | 'PENDENTE' | 'CANCELADO' | 'A_RECEBER'

export type ProventoType =
  | 'DIVIDENDO'
  | 'JCP'
  | 'RENDIMENTO'
  | 'AMORTIZACAO'
  | 'BONIFICACAO'
  | 'SUBSCRICAO'
  | 'OUTROS'

export interface ProventoDistribution {
  ticker: string
  asset_type: string
  total: number
  percentage: number
}

export interface ProventosAssetClassAmount {
  asset_type: string
  label: string
  value: number
}

export interface ProventosMonthDetail {
  month: number
  total: number
  by_asset_class: ProventosAssetClassAmount[]
}

export interface ProventosHistoricoMes {
  year: number
  months: (number | null)[]
  total: number
  media: number
  month_details: ProventosMonthDetail[]
}

export interface ProventoItem {
  id: number
  ticker: string
  asset_type: string
  dividend_type: ProventoType
  is_cash: boolean
  status: ProventoStatus
  record_date: string | null
  ex_date: string
  payment_date: string | null
  approved_on: string | null
  quantity: number
  value_per_unit: number
  gross_value_per_unit: number | null
  factor: number | null
  complete_factor: number | null
  total_value: number
  net_value: number
  isin_code: string | null
  asset_issued: string | null
  related_to: string | null
  remarks: string | null
}

export interface ProventosListResponse {
  total: number
  page: number
  page_size: number
  items: ProventoItem[]
}

export interface ProventosFilters {
  status?: string
  year?: number
  asset_type?: string
  dividend_type?: string
}

export interface ProventoCalendarEvent {
  id: number
  ticker: string
  asset_type: string
  dividend_type: ProventoType
  status: ProventoStatus
  record_date: string | null
  ex_date: string
  payment_date: string | null
  quantity: number
  value_per_unit: number
  gross_value: number
  net_value: number
}

export interface ProventoForecastMonth {
  year: number
  month: number
  label: string
  confirmed_net: number
  projected_net: number
  total_estimated_net: number
  confirmed_events_count: number
}

export interface ProventoForecastAsset {
  ticker: string
  asset_type: string
  current_quantity: number
  trailing_12m_net_per_unit: number
  projected_annual_net: number
  projected_monthly_avg: number
  confirmed_upcoming_net: number
  payment_months: number[]
}

export interface ProventosCalendarForecast {
  reference_date: string
  months_ahead: number
  confirmed_upcoming_total: number
  next_payment_date: string | null
  next_payment_total: number
  projected_12m_total: number
  projected_monthly_avg: number
  covered_positions_count: number
  total_eligible_positions_count: number
  methodology_note: string
  upcoming_events: ProventoCalendarEvent[]
  forecast_months: ProventoForecastMonth[]
  by_asset: ProventoForecastAsset[]
}

export const proventosService = {
  getSummary: (portfolioId: number, params?: ProventosFilters) =>
    api.get<ProventosSummary>(`/portfolios/${portfolioId}/proventos/summary`, { params }).then(r => r.data),

  getDistribuicao: (
    portfolioId: number,
    months = 12,
    params?: ProventosFilters,
  ) =>
    api.get<ProventoDistribution[]>(`/portfolios/${portfolioId}/proventos/distribuicao`, {
      params: { ...params, months },
    }).then(r => r.data),

  getHistoricoMensal: (portfolioId: number, params?: ProventosFilters) =>
    api.get<ProventosHistoricoMes[]>(`/portfolios/${portfolioId}/proventos/historico-mensal`, {
      params,
    }).then(r => r.data),

  getList: (
    portfolioId: number,
    params?: ProventosFilters & { page?: number; page_size?: number },
  ) => api.get<ProventosListResponse>(`/portfolios/${portfolioId}/proventos`, { params }).then(r => r.data),

  getCalendarForecast: (
    portfolioId: number,
    params?: { months_ahead?: number; asset_type?: string },
  ) =>
    api
      .get<ProventosCalendarForecast>(`/portfolios/${portfolioId}/proventos/calendario-previsao`, {
        params,
      })
      .then(r => r.data),
}
