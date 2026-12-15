import { useQuery } from '@tanstack/react-query'
import api from '@/services/api'
import { useDebouncedValue } from './useDebouncedValue'

interface TreasuryPriceResponse {
  slug:       string
  price:      number | null
  price_date: string
  source:     string
  rate:       number | null
}

/**
 * Busca o PU de um titulo do Tesouro Direto para uma data especifica.
 * Chama GET /assets/tesouro/price?slug={slug}&date={date}.
 * So dispara quando slug e date estao preenchidos.
 * Debounce de 400ms com cache e cancelamento via TanStack Query.
 */
export function useTreasuryPrice(slug: string, date: string, enabled = true) {
  const debouncedSlug = useDebouncedValue(slug, 400)
  const debouncedDate = useDebouncedValue(date, 400)
  const isReady = Boolean(enabled && debouncedSlug && debouncedDate)

  const query = useQuery<TreasuryPriceResponse>({
    queryKey: ['treasury-price', debouncedSlug, debouncedDate],
    enabled: isReady,
    retry: false,
    staleTime: 5 * 60 * 1000,
    queryFn: async ({ signal }) => {
      const res = await api.get<TreasuryPriceResponse>(
        `/assets/tesouro/price?slug=${encodeURIComponent(debouncedSlug)}&date=${debouncedDate}`,
        { signal }
      )
      return res.data
    },
  })

  return {
    price: isReady ? (query.data?.price ?? null) : null,
    rate: isReady ? (query.data?.rate ?? null) : null,
    loading: isReady && (query.isLoading || query.isFetching),
    error: isReady && query.error
      ? 'Não foi possível consultar o preço do título. Informe-o manualmente.'
      : null,
  }
}
