import { useQuery } from '@tanstack/react-query'
import api from '../services/api'
import { useAppStore } from '../store/appStore'
import { getApiErrorMessage } from '../utils/apiError'

export interface TreasuryItem {
  id: number
  portfolio_id: number
  brapi_name: string
  commercial_name?: string | null
  brapi_symbol?: string | null
  ticker?: string | null
  purchase_price?: number | null
  quantity?: number | null
  invested_value: number
  purchase_date: string
  maturity_date: string | null
  is_active: boolean
  current_price: number | null
  valor_atual: number | null
  lucro_prejuizo: number | null
  rentabilidade_pct: number | null
  created_at: string | null
}

export function useTreasury() {
  const portfolioId = useAppStore((s) => s.selectedPortfolioId)

  const query = useQuery<TreasuryItem[]>({
    queryKey: ['treasury', portfolioId],
    enabled: Boolean(portfolioId),
    queryFn: async ({ signal }) => {
      const { data } = await api.get<TreasuryItem[]>(
        `/portfolios/${portfolioId}/treasury`,
        { signal }
      )
      return data
    },
  })

  return {
    items: portfolioId ? (query.data ?? []) : [],
    loading: query.isLoading || query.isFetching,
    error: query.error
      ? getApiErrorMessage(query.error, 'Erro ao carregar Tesouro Direto')
      : null,
    refetch: query.refetch,
  }
}
