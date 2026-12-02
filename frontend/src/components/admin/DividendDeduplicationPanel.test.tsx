import { describe, expect, it, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import DividendDeduplicationPanel from './DividendDeduplicationPanel'
import api from '@/services/api'

vi.mock('@/services/api', () => ({
  default: {
    get: vi.fn(),
    post: vi.fn(),
  },
}))

const mockedApi = vi.mocked(api)

function renderPanel() {
  const qc = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  })
  return render(
    <QueryClientProvider client={qc}>
      <DividendDeduplicationPanel />
    </QueryClientProvider>,
  )
}

describe('DividendDeduplicationPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('runs read-only audit first and then applies cleanup with snapshot rebuild', async () => {
    mockedApi.get.mockResolvedValueOnce({
      data: {
        dry_run: true,
        filter_ticker: null,
        total_asset_dividends_scanned: 120,
        assets_scanned: 12,
        affected_assets_count: 2,
        rows_to_delete: 5,
        rows_to_reclassify: 1,
        reasons_breakdown: { cross_source_duplicate: 5 },
        affected_portfolio_ids: [1],
        per_ticker: [
          {
            asset_id: 10,
            ticker: 'WEGE3',
            asset_type: 'ACAO',
            total_events_before: 10,
            duplicates_to_delete: 3,
            rows_to_reclassify: 1,
            total_events_after: 7,
            reasons: { cross_source_duplicate: 3 },
          },
        ],
        samples: [],
      },
    } as never)

    mockedApi.post.mockResolvedValueOnce({
      data: {
        dry_run: false,
        filter_ticker: null,
        total_asset_dividends_scanned: 120,
        assets_scanned: 12,
        affected_assets_count: 2,
        rows_deleted: 5,
        rows_reclassified: 1,
        rows_metadata_enriched: 2,
        reasons_breakdown: { cross_source_duplicate: 5 },
        affected_portfolio_ids: [1],
        snapshot_rebuild_queued_portfolio_ids: [1],
        per_ticker: [],
        samples: [],
      },
    } as never)

    renderPanel()

    fireEvent.click(screen.getByText(/Auditar duplicatas/i))

    await waitFor(() => {
      expect(screen.getByText('WEGE3')).toBeDefined()
      expect(screen.getByText(/Aplicar limpeza \(5 duplicatas \+ 1 reclass\.\)/i)).toBeDefined()
    })

    fireEvent.click(screen.getByText(/Aplicar limpeza/i))

    await waitFor(() => {
      expect(screen.getByText(/Limpeza aplicada com sucesso/i)).toBeDefined()
      expect(screen.getByText(/Recálculo de snapshots e TWR enfileirado/i)).toBeDefined()
    })

    expect(mockedApi.post).toHaveBeenCalledWith(
      '/admin/dividends/deduplicate',
      null,
      expect.objectContaining({
        params: expect.objectContaining({
          dry_run: false,
          rebuild_snapshots: true,
        }),
      }),
    )
  })

  it('invalidates the audited report when ticker filter changes so scope cannot drift', async () => {
    mockedApi.get.mockResolvedValueOnce({
      data: {
        dry_run: true,
        filter_ticker: 'WEGE3',
        total_asset_dividends_scanned: 10,
        assets_scanned: 1,
        affected_assets_count: 1,
        rows_to_delete: 2,
        rows_to_reclassify: 0,
        reasons_breakdown: { cross_source_duplicate: 2 },
        affected_portfolio_ids: [1],
        per_ticker: [],
        samples: [],
      },
    } as never)

    renderPanel()

    const input = screen.getByPlaceholderText(/Ticker opcional/i)
    fireEvent.change(input, { target: { value: 'WEGE3' } })
    fireEvent.click(screen.getByText(/Auditar duplicatas/i))

    await waitFor(() => {
      expect(screen.getByText(/Aplicar limpeza \(2 duplicatas\)/i)).toBeDefined()
    })

    // Limpar o input deve invalidar a auditoria anterior e ocultar o botão de limpeza
    fireEvent.change(input, { target: { value: '' } })
    expect(screen.queryByText(/Aplicar limpeza/i)).toBeNull()
  })
})
