import { useQuery } from '@tanstack/react-query'
import {
  rentabilidadeService,
  RentabilidadeKpis,
  RentabilidadeAtivo,
  RentabilidadeClasse,
  MonthlyBenchmarkResponse,
  DailyBenchmarkResponse,
} from '@/services/rentabilidadeService'

export type {
  RentabilidadeKpis,
  RentabilidadeAtivo,
  RentabilidadeClasse,
  MonthlyBenchmarkResponse,
  DailyBenchmarkResponse,
}

const STALE_2MIN = 2 * 60 * 1000
const STALE_30MIN = 30 * 60 * 1000

export function useRentabilidadeKpis(portfolioId: number | null) {
  return useQuery<RentabilidadeKpis>({
    queryKey: ['rentabilidade-kpis', portfolioId],
    queryFn: () => rentabilidadeService.getKpis(portfolioId!),
    enabled: !!portfolioId,
    staleTime: STALE_2MIN,
  })
}

export function useRentabilidadeAtivos(portfolioId: number | null) {
  return useQuery<RentabilidadeAtivo[]>({
    queryKey: ['rentabilidade-ativos', portfolioId],
    queryFn: () => rentabilidadeService.getAtivos(portfolioId!),
    enabled: !!portfolioId,
    staleTime: STALE_2MIN,
    placeholderData: [],
  })
}

export function useRentabilidadeClasses(portfolioId: number | null) {
  return useQuery<RentabilidadeClasse[]>({
    queryKey: ['rentabilidade-classes', portfolioId],
    queryFn: () => rentabilidadeService.getClasses(portfolioId!),
    enabled: !!portfolioId,
    staleTime: STALE_2MIN,
    placeholderData: [],
  })
}

export function useMonthlyBenchmarks(portfolioId: number | null, months: number, enabled = true) {
  return useQuery<MonthlyBenchmarkResponse>({
    queryKey: ['rentabilidade-benchmarks-monthly', portfolioId, months],
    queryFn: () => rentabilidadeService.getMonthlyBenchmarks(portfolioId!, months),
    enabled: Boolean(portfolioId) && enabled,
    staleTime: STALE_30MIN,
  })
}

export function useDailyBenchmarks(portfolioId: number | null, days: number, enabled = true) {
  return useQuery<DailyBenchmarkResponse>({
    queryKey: ['rentabilidade-benchmarks-daily', portfolioId, days],
    queryFn: () => rentabilidadeService.getDailyBenchmarks(portfolioId!, days),
    enabled: Boolean(portfolioId) && enabled,
    staleTime: STALE_30MIN,
  })
}
