import { useQuery, useMutation } from '@tanstack/react-query'
import api from '@/services/api'

export interface AiExplanationMetadata {
  provider: string
  model: string
  is_mock_or_deterministic: boolean
  execution_time_ms: number
  disclaimer: string
}

export interface ContributionScenarioDto {
  amount: number
  description: string
  priority_class: string
  estimated_gap_reduction: string
}

export interface PortfolioAiAnalysisResponse {
  portfolio_id: number
  portfolio_name: string
  reference_date: string
  overall_health_score: number
  posture_label: string
  posture_summary: string
  executive_summary: string
  key_strengths: string[]
  attention_points: string[]
  rebalancing_strategy: string
  contribution_scenarios: ContributionScenarioDto[]
  metadata: AiExplanationMetadata
}

export interface ClassContributionAllocation {
  asset_type: string
  label: string
  current_value: number
  current_weight_pct: number
  target_weight_pct: number | null
  allocated_amount: number
  projected_value: number
  projected_weight_pct: number
  action_explanation: string
}

export type ContributionStrategy = 'patrimonio' | 'proventos' | 'performance'

export interface AssetContributionAllocation {
  ticker: string
  name: string
  asset_type: string
  current_quantity: number
  current_price: number
  current_value: number
  suggested_amount: number
  suggested_quantity: number
  reason: string
  price_source?: string
  price_updated_at?: string | null
  is_held_in_portfolio?: boolean
  currency?: string
}

export interface ContributionSimulationResponse {
  portfolio_id: number
  contribution_amount: number
  strategy: ContributionStrategy
  current_total_value: number
  projected_total_value: number
  suggested_allocations: ClassContributionAllocation[]
  suggested_assets: AssetContributionAllocation[]
  overall_impact_summary: string
  metadata: AiExplanationMetadata
}

export interface AiQuestionResponse {
  portfolio_id: number
  question: string
  answer: string
  key_metrics_referenced: string[]
  metadata: AiExplanationMetadata
}

export interface PortfolioClassAssetSnapshot {
  ticker: string
  name: string
  asset_type: string
  currency: string
  quantity: number
  average_price_brl: number
  current_price_brl: number | null
  current_price_native: number | null
  quote_updated_at: string | null
  invested_value: number
  current_value: number
  variation_pct: number | null
  weight_in_class_pct: number
  weight_in_portfolio_pct: number
  dividends_received: number
  fundamentals_highlights: string[]
  has_management_report: boolean
  latest_report_title: string | null
  latest_report_date: string | null
}

export interface PortfolioClassAiAnalysisResponse {
  portfolio_id: number
  portfolio_name: string
  asset_type: string
  label: string
  reference_date: string
  health_score: number
  current_value: number
  current_weight_pct: number
  target_weight_pct: number | null
  gap_weight_pct: number | null
  rebalance_action: string
  executive_summary: string
  key_strengths: string[]
  attention_points: string[]
  action_plan: string
  reports_coverage_summary: string
  assets: PortfolioClassAssetSnapshot[]
  metadata: AiExplanationMetadata
}

export interface PortfolioAssetPositionSummary {
  is_held: boolean
  quantity: number
  average_price_brl: number
  current_price_brl: number | null
  current_price_native: number | null
  currency: string
  quote_updated_at: string | null
  invested_value: number
  current_value: number
  variation_value: number
  variation_pct: number | null
  dividends_received: number
  weight_in_class_pct: number
  weight_in_portfolio_pct: number
  class_label: string
  class_current_weight_pct: number
  class_target_weight_pct: number | null
}

export interface PortfolioAssetAiAnalysisResponse {
  portfolio_id: number
  portfolio_name: string
  ticker: string
  name: string
  asset_type: string
  currency: string
  reference_date: string
  score: number
  verdict_label: string
  position: PortfolioAssetPositionSummary
  executive_summary: string
  portfolio_fit_analysis: string
  strengths: string[]
  attention_points: string[]
  report_confrontation: string[]
  fundamentals_highlights: string[]
  price_trend: Record<string, any>
  dividend_outlook: Record<string, any>
  latest_report_referenced: {
    title?: string | null
    reference_date?: string | null
    delivery_date?: string | null
    url?: string | null
    excerpt_preview?: string | null
  } | null
  reports_count: number
  news_count: number
  reports_refresh_pending: boolean
  metadata: AiExplanationMetadata
}

export function usePortfolioAiAnalysis(portfolioId: number | null) {
  return useQuery<PortfolioAiAnalysisResponse>({
    queryKey: ['portfolio-ai-analysis', portfolioId],
    queryFn: async () => {
      const response = await api.get<PortfolioAiAnalysisResponse>(
        `/portfolios/${portfolioId}/ai-analysis`
      )
      return response.data
    },
    enabled: !!portfolioId,
    staleTime: 60 * 1000,
  })
}

export function usePortfolioClassAiAnalysis(
  portfolioId: number | null,
  assetType: string | null,
) {
  return useQuery<PortfolioClassAiAnalysisResponse>({
    queryKey: ['portfolio-class-ai-analysis', portfolioId, assetType],
    queryFn: async () => {
      const response = await api.get<PortfolioClassAiAnalysisResponse>(
        `/portfolios/${portfolioId}/ai-analysis/class/${encodeURIComponent(assetType!)}`
      )
      return response.data
    },
    enabled: Boolean(portfolioId && assetType),
    staleTime: 60 * 1000,
  })
}

export function usePortfolioAssetAiAnalysis(
  portfolioId: number | null,
  ticker: string | null,
) {
  return useQuery<PortfolioAssetAiAnalysisResponse>({
    queryKey: ['portfolio-asset-ai-analysis', portfolioId, ticker],
    queryFn: async () => {
      const response = await api.get<PortfolioAssetAiAnalysisResponse>(
        `/portfolios/${portfolioId}/ai-analysis/asset/${encodeURIComponent(ticker!)}`
      )
      return response.data
    },
    enabled: Boolean(portfolioId && ticker),
    staleTime: 60 * 1000,
    refetchInterval: query => (query.state.data?.reports_refresh_pending ? 3500 : false),
  })
}

export interface SimulateContributionParams {
  amount: number
  strategy?: ContributionStrategy
}

export function useSimulateContribution(portfolioId: number | null) {
  return useMutation<ContributionSimulationResponse, Error, SimulateContributionParams | number>({
    mutationFn: async (params) => {
      if (!portfolioId) throw new Error('Carteira não selecionada')
      const payload = typeof params === 'number'
        ? { contribution_amount: params, strategy: 'patrimonio' }
        : { contribution_amount: params.amount, strategy: params.strategy || 'patrimonio' }

      const response = await api.post<ContributionSimulationResponse>(
        `/portfolios/${portfolioId}/ai-analysis/simulate-contribution`,
        payload
      )
      return response.data
    },
  })
}

export function useAskPortfolioAi(portfolioId: number | null) {
  return useMutation<AiQuestionResponse, Error, string>({
    mutationFn: async (question: string) => {
      if (!portfolioId) throw new Error('Carteira não selecionada')
      const response = await api.post<AiQuestionResponse>(
        `/portfolios/${portfolioId}/ai-analysis/ask`,
        { question }
      )
      return response.data
    },
  })
}
