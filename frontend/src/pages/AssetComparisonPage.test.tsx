import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import AssetComparisonPage, { type ComparisonAiResponse } from './AssetComparisonPage'
import api from '@/services/api'

vi.mock('@/services/api', () => ({
  default: {
    get: vi.fn(),
    post: vi.fn(),
  },
}))

const mockAiResponse: ComparisonAiResponse = {
  compared_count: 2,
  distinct_classes: ['ACAO'],
  distinct_currencies: ['BRL'],
  executive_summary: 'ITUB4 lidera em ROE enquanto BBAS3 se destaca em DY e valuation descontado.',
  highlights: [
    {
      criterion: 'melhor_renda',
      label: 'Maior Dividend Yield',
      winner_ticker: 'BBAS3',
      metric_display: '10.20% a.a.',
      reason: 'Maior retorno em proventos.',
    },
  ],
  ranking: [
    {
      id: 1,
      rank: 1,
      ticker: 'ITUB4',
      name: 'Itaú Unibanco',
      asset_type: 'ACAO',
      currency: 'BRL',
      last_price: 35.0,
      last_price_updated_at: '2026-12-01T18:00:00Z',
      coverage_status: 'FULL',
      score: 84,
      verdict_label: 'Fundamentos Sólidos e Consistentes',
      summary: 'Excelente consistência operacional com ROE elevado.',
      valuation_reading: 'P/L 8.5x.',
      investor_profile_fit: 'Qualidade e renda.',
      pros: ['ROE acima de 20%'],
      cons: ['Múltiplo superior a pares estatais'],
      reports_count: 1,
      latest_report_title: 'ITR 3T26',
      metrics: {
        pe: 8.5,
        pvp: 1.8,
        dy_pct: 7.0,
        roe_pct: 21.0,
        net_margin_pct: 19.5,
        vacancy_pct: null,
        return_30d_pct: 3.1,
        return_90d_pct: 8.4,
        return_1y_pct: 16.7,
        payments_count_12m: 12,
      },
    },
    {
      id: 2,
      rank: 2,
      ticker: 'BBAS3',
      name: 'Banco do Brasil',
      asset_type: 'ACAO',
      currency: 'BRL',
      last_price: 26.0,
      last_price_updated_at: '2026-12-01T18:00:00Z',
      coverage_status: 'FULL',
      score: 80,
      verdict_label: 'Fundamentos Sólidos e Consistentes',
      summary: 'Forte geração de dividendos e múltiplo descontado.',
      valuation_reading: 'P/L 4.5x.',
      investor_profile_fit: 'Renda passiva.',
      pros: ['DY acima de 10%'],
      cons: ['Maior exposição ao ciclo agro'],
      reports_count: 0,
      latest_report_title: null,
      metrics: {
        pe: 4.5,
        pvp: 0.85,
        dy_pct: 10.2,
        roe_pct: 18.0,
        net_margin_pct: 16.0,
        vacancy_pct: null,
        return_30d_pct: 1.2,
        return_90d_pct: 2.8,
        return_1y_pct: 4.0,
        payments_count_12m: 8,
      },
    },
  ],
  key_differences: ['BBAS3 negocia a 4,5x P/L versus 8,5x de ITUB4.'],
  scenario_guidance: ['Foco em renda passiva: BBAS3 lidera em DY.'],
  risk_warnings: [],
  provider_mode: 'llm:openrouter:openrouter/free',
  is_deterministic: false,
  generated_at: '2026-12-02T12:00:00Z',
  disclaimer: 'Comparativo informativo.',
}

describe('AssetComparisonPage AI tab', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(api.get).mockImplementation(async (_url, cfg) => {
      const q = String((cfg as { params?: { q?: string } })?.params?.q ?? '').toUpperCase()
      if (q === 'ITUB4') return { data: [{ id: 1, ticker: 'ITUB4', name: 'Itaú Unibanco', asset_type: 'ACAO', currency: 'BRL' }] }
      if (q === 'BBAS3') return { data: [{ id: 2, ticker: 'BBAS3', name: 'Banco do Brasil', asset_type: 'ACAO', currency: 'BRL' }] }
      return { data: [] }
    })
    vi.mocked(api.post).mockImplementation(async (url) => {
      if (url === '/assets/comparison/ai-analysis') return { data: mockAiResponse }
      return {
        data: [
          { id: 1, ticker: 'ITUB4', name: 'Itaú Unibanco', asset_type: 'ACAO', currency: 'BRL', last_price: 35, last_price_updated_at: null, enrichment: {} },
          { id: 2, ticker: 'BBAS3', name: 'Banco do Brasil', asset_type: 'ACAO', currency: 'BRL', last_price: 26, last_price_updated_at: null, enrichment: {} },
        ],
      }
    })
  })

  it('switches to the Comparative AI tab and renders ranking and highlights', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={['/carteira/ferramentas/comparador?tickers=ITUB4,BBAS3']}>
          <AssetComparisonPage />
        </MemoryRouter>
      </QueryClientProvider>
    )

    const aiTab = await screen.findByRole('tab', { name: /Análise Comparativa por IA/i })
    fireEvent.click(aiTab)

    expect(await screen.findByText('Diagnóstico Comparativo por IA')).toBeDefined()
    expect(screen.getByText(/IA · openrouter:openrouter\/free/i)).toBeDefined()
    expect(screen.getByText(/ITUB4 lidera em ROE/i)).toBeDefined()
    expect(screen.getByText('Maior Dividend Yield')).toBeDefined()
    expect(screen.getByText('84/100')).toBeDefined()
    expect(screen.getByText('80/100')).toBeDefined()
    await waitFor(() => {
      expect(api.post).toHaveBeenCalledWith('/assets/comparison/ai-analysis', { asset_ids: [1, 2] })
    })
  })
})
