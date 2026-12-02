import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import RentabilidadeChart from './RentabilidadeChart'

const mockUseDailyEvolution = vi.fn()
const mockUseMonthlyEvolution = vi.fn()
const mockUseMonthlyBenchmarks = vi.fn()
const mockUseDailyBenchmarks = vi.fn()

vi.mock('@/hooks/useEvolution', () => ({
  isDailyPeriod: (p: string) => p === '7d' || p === '15d' || p === '30d',
  useDailyEvolution: (...args: unknown[]) => mockUseDailyEvolution(...args),
  useMonthlyEvolution: (...args: unknown[]) => mockUseMonthlyEvolution(...args),
}))

vi.mock('@/hooks/useRentabilidade', () => ({
  useMonthlyBenchmarks: (...args: unknown[]) => mockUseMonthlyBenchmarks(...args),
  useDailyBenchmarks: (...args: unknown[]) => mockUseDailyBenchmarks(...args),
}))

describe('RentabilidadeChart', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockUseMonthlyEvolution.mockReturnValue({
      isLoading: false,
      data: [
        {
          period: '2026-02',
          date: '2026-02-28',
          market_value: 10500,
          monthly_return_pct: 2.0,
          accumulated_return_pct: 10.0,
          total_pnl: 500,
          net_external_flow: 0,
          dividends_day: 0,
          has_partial_prices: false,
          return_is_estimated: false,
        },
      ],
    })
    mockUseMonthlyBenchmarks.mockReturnValue({
      isLoading: false,
      data: {
        source: 'persisted_benchmark_history',
        start_date: '2025-03-01',
        end_date: '2026-03-01',
        availability: {
          IBOV: { available: true, status: 'available' },
          CDI: { available: true, status: 'available' },
          IPCA: { available: true, status: 'available' },
        },
        points: [
          { period: '2026-02', ibov_monthly_pct: 1.5, cdi_monthly_pct: 1.0, ipca_monthly_pct: 0.4 },
        ],
      },
    })
    mockUseDailyEvolution.mockReturnValue({
      isLoading: false,
      data: [
        {
          date: '2026-03-06',
          market_value: 10600,
          daily_return_pct: 0.95,
          accumulated_return_pct: 11.05,
          total_pnl: 600,
          net_external_flow: 100,
          dividends_day: 25,
          has_partial_prices: false,
          return_is_estimated: false,
        },
        {
          date: '2026-03-07',
          market_value: 10600,
          daily_return_pct: 0,
          accumulated_return_pct: 11.05,
          total_pnl: 600,
          net_external_flow: 0,
          dividends_day: 0,
          has_partial_prices: true,
          return_is_estimated: true,
        },
      ],
    })
    mockUseDailyBenchmarks.mockReturnValue({
      isLoading: false,
      data: {
        source: 'persisted_benchmark_history',
        start_date: '2026-02-28',
        end_date: '2026-03-07',
        availability: {
          IBOV: { available: true, status: 'available' },
          CDI: { available: true, status: 'available' },
          IPCA: { available: false, status: 'monthly_only' },
        },
        points: [
          { date: '2026-03-06', ibov_daily_pct: 0.5, cdi_daily_pct: 0.05, ipca_daily_pct: null },
        ],
      },
    })
  })

  it('switches to daily profitability table when selecting 7 dias and allows hiding idle weekends', () => {
    render(<RentabilidadeChart portfolioId={1} />)

    expect(screen.getByTestId('rentabilidade-crescimento-table')).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: '7 dias' }))

    expect(screen.getByTestId('rentabilidade-diaria-table')).toBeTruthy()
    expect(screen.getByText('Tabela de rentabilidade diária e acumulada')).toBeTruthy()
    expect(screen.getByText('Parcial')).toBeTruthy()

    // Toggle weekend filter hides Saturday 07/03/2026 (idle weekend)
    fireEvent.click(screen.getByLabelText(/Ocultar fins de semana sem movimentação/i))
    expect(screen.queryByText(/07\/03\/2026/)).toBeNull()
    expect(screen.getByText(/06\/03\/2026/)).toBeTruthy()
  })
})
