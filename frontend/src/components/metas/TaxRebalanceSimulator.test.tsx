import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import TaxRebalanceSimulator, { type TaxRebalanceResponse } from './TaxRebalanceSimulator'
import api from '@/services/api'

vi.mock('@/services/api', () => ({
  default: {
    post: vi.fn(),
  },
}))

const mockResponse: TaxRebalanceResponse = {
  reference_date: '2026-06-15',
  current_total_value: 100000,
  contribution_amount: 5000,
  projected_total_value: 105000,
  total_buy_suggested: 20000,
  total_sell_suggested: 15000,
  drift_before_pct: 40,
  drift_after_pct: 20,
  targets_sum_pct: 100,
  tax_summary: {
    acao_exemption_limit: 20000,
    acao_sales_used_month: 5000,
    acao_sales_suggested: 15000,
    acao_exemption_remaining: 0,
    cripto_exemption_limit: 35000,
    cripto_sales_used_month: 0,
    cripto_sales_suggested: 0,
    cripto_exemption_remaining: 35000,
    total_estimated_tax: 0,
    estimated_tax_saved: 750,
  },
  classes: [
    {
      asset_type: 'ACAO',
      label: 'Ações',
      current_value: 60000,
      current_pct: 60,
      target_pct: 30,
      projected_value: 45000,
      projected_pct: 42.9,
      suggested_buy: 0,
      suggested_sell: 15000,
      estimated_tax: 0,
    },
  ],
  actions: [
    {
      action: 'SELL',
      asset_type: 'ACAO',
      label: 'Ações',
      ticker: 'PETR4',
      suggested_amount: 15000,
      estimated_quantity: 500,
      estimated_gain: 5000,
      estimated_tax: 0,
      tax_status: 'ISENTO_ATE_20K',
      reason: 'Dentro da isenção mensal de R$ 20.000 para vendas de Ações BR.',
    },
  ],
  warnings: [],
}

describe('TaxRebalanceSimulator', () => {
  it('simula rebalanceamento e exibe ordens e economia de IR', async () => {
    vi.mocked(api.post).mockResolvedValueOnce({ data: mockResponse })
    const qc = new QueryClient({ defaultOptions: { mutations: { retry: false } } })

    render(
      <QueryClientProvider client={qc}>
        <TaxRebalanceSimulator portfolioId={9} />
      </QueryClientProvider>,
    )

    fireEvent.click(screen.getByRole('button', { name: /Simular Rebalanceamento/i }))

    await waitFor(() => {
      expect(api.post).toHaveBeenCalledWith(
        '/portfolios/9/rebalance/simulate',
        {
          contribution_amount: 5000,
          allow_sales: true,
          respect_tax_exemptions: true,
        },
      )
      expect(screen.getByText(/PETR4/)).toBeTruthy()
      expect(screen.getByText(/Isento \(≤ R\$ 20k\)/)).toBeTruthy()
    })
  })
})
