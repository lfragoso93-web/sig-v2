import { useQuery } from '@tanstack/react-query'
import api from '@/services/api'
import { useDebouncedValue } from './useDebouncedValue'

export interface TickerSuggestion {
  ticker: string
  name:   string
  type:   string | null
}

/**
 * Hook com debounce de 500ms e cache via TanStack Query para buscar sugestoes de tickers da B3.
 * Chama GET /assets/suggest?q={q}&limit=10&asset_type={assetType}.
 * assetType: 'stock' | 'fund' | 'etf' | 'bdr' | undefined (todos)
 * So dispara quando enabled=true e q tiver >= 2 chars.
 */
export function useTickerSuggest(
  q:         string,
  enabled  = true,
  assetType?: string,
) {
  const trimmed = q.trim()
  const debouncedQ = useDebouncedValue(trimmed, 500)
  const isReady = Boolean(enabled && debouncedQ.length >= 2)

  const query = useQuery<TickerSuggestion[]>({
    queryKey: ['ticker-suggest', debouncedQ.toLowerCase(), assetType ?? 'all'],
    enabled: isReady,
    retry: false,
    staleTime: 5 * 60 * 1000,
    queryFn: async ({ signal }) => {
      const params = new URLSearchParams({
        q: debouncedQ,
        limit: '10',
        ...(assetType ? { asset_type: assetType } : {}),
      })
      const res = await api.get<TickerSuggestion[]>(`/assets/suggest?${params}`, { signal })
      return res.data
    },
  })

  return {
    items: isReady ? (query.data ?? []) : [],
    loading: isReady && (query.isLoading || query.isFetching),
    error: isReady && query.error
      ? 'Não foi possível consultar o catálogo de ativos. Tente novamente.'
      : null,
  }
}
