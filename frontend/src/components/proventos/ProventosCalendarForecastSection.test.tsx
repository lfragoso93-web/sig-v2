import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import ProventosCalendarForecastSection from './ProventosCalendarForecastSection'
import type { ProventosCalendarForecast } from '@/services/proventosService'

const mockForecast: ProventosCalendarForecast = {
  reference_date: '2026-06-10',
  months_ahead: 12,
  confirmed_upcoming_total: 120.5,
  next_payment_date: '2026-06-20',
  next_payment_total: 120.5,
  projected_12m_total: 2400,
  projected_monthly_avg: 200,
  covered_positions_count: 2,
  total_eligible_positions_count: 2,
  methodology_note: 'Projeção baseada nas posições abertas atuais.',
  upcoming_events: [
    {
      id: 1,
      ticker: 'MXRF11',
      asset_type: 'FII',
      dividend_type: 'RENDIMENTO',
      status: 'A_RECEBER',
      record_date: '2026-06-12',
      ex_date: '2026-06-15',
      payment_date: '2026-06-20',
      quantity: 1000,
      value_per_unit: 0.1205,
      gross_value: 120.5,
      net_value: 120.5,
    },
  ],
  forecast_months: [
    {
      year: 2026,
      month: 6,
      label: 'Jun/26',
      confirmed_net: 120.5,
      projected_net: 79.5,
      total_estimated_net: 200,
      confirmed_events_count: 1,
    },
  ],
  by_asset: [
    {
      ticker: 'MXRF11',
      asset_type: 'FII',
      current_quantity: 1000,
      trailing_12m_net_per_unit: 1.2,
      projected_annual_net: 1200,
      projected_monthly_avg: 100,
      confirmed_upcoming_net: 120.5,
      payment_months: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12],
    },
  ],
}

vi.mock('@/hooks/useProventos', () => ({
  useProventosCalendarForecast: () => ({
    data: mockForecast,
    isLoading: false,
    isError: false,
  }),
}))

describe('ProventosCalendarForecastSection', () => {
  it('renderiza KPIs, calendario confirmado, pagadores projetados e calcula meta mensal', () => {
    const onTickerClick = vi.fn()
    render(<ProventosCalendarForecastSection portfolioId={10} onTickerClick={onTickerClick} />)

    expect(screen.getByTestId('proventos-calendar-forecast')).toBeTruthy()
    expect(screen.getByText('Calendário de próximos proventos confirmados')).toBeTruthy()
    expect(screen.getAllByText('MXRF11').length).toBeGreaterThanOrEqual(2)
    expect(screen.getByText('Mensal (todos)')).toBeTruthy()

    // Interage com a meta de renda passiva mensal (R$ 400 -> 50.0% atingido)
    const goalInput = screen.getByLabelText(/Meta mensal/i)
    fireEvent.change(goalInput, { target: { value: '400' } })
    expect(screen.getAllByText(/50\.0%/).length).toBeGreaterThanOrEqual(1)

    // Clicar no ticker dispara callback
    fireEvent.click(screen.getAllByRole('button', { name: 'MXRF11' })[0])
    expect(onTickerClick).toHaveBeenCalledWith('MXRF11')
  })
})
