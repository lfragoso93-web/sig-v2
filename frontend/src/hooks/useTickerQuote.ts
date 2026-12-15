import { useQuery } from '@tanstack/react-query'
import api from '@/services/api'
import { useDebouncedValue } from './useDebouncedValue'

export interface TickerQuote {
  ticker:      string
  name:        string | null
  price:       number | null
  currency:    string
  asset_type:  string | null
  source:      string
  price_date:  string | null
}

interface HttpErrorLike {
  response?: { status?: number }
}

/**
 * Hook com debounce de 600 ms e cache via TanStack Query.
 * Consulta /assets/quote/{ticker}?date=YYYY-MM-DD quando a data nao for hoje.
 */
export function useTickerQuote(
  ticker: string,
  enabled = true,
  date?: string,
  assetType?: string,
) {
  const normalized = ticker.trim().toUpperCase()
  const debouncedTicker = useDebouncedValue(normalized, 600)
  const isReady = Boolean(enabled && debouncedTicker.length >= 2)

  const today = new Date().toISOString().split('T')[0]
  const useDate = date && date !== today ? date : undefined

  const query = useQuery<{ quote: TickerQuote | null; errorMessage: string | null }>({
    queryKey: ['ticker-quote', debouncedTicker, useDate ?? 'latest', assetType ?? 'any'],
    enabled: isReady,
    retry: false,
    staleTime: 2 * 60 * 1000,
    queryFn: async ({ signal }) => {
      try {
        const qs = new URLSearchParams()
        if (useDate) qs.set('date', useDate)
        if (assetType) qs.set('asset_type', assetType)
        const queryStr = qs.toString()
        const res = await api.get<TickerQuote>(
          `/assets/quote/${debouncedTicker}${queryStr ? `?${queryStr}` : ''}`,
          { signal }
        )
        return { quote: res.data, errorMessage: null }
      } catch (error: unknown) {
        const status = (error as HttpErrorLike)?.response?.status
        if (status === 404) {
          return { quote: null, errorMessage: 'Ativo não encontrado no catálogo.' }
        }
        return { quote: null, errorMessage: 'Não foi possível consultar a cotação. Tente novamente.' }
      }
    },
  })

  return {
    quote: isReady ? (query.data?.quote ?? null) : null,
    loading: isReady && (query.isLoading || query.isFetching),
    error: isReady ? (query.data?.errorMessage ?? null) : null,
  }
}
