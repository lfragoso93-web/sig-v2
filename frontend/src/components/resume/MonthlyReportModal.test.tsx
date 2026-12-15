import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import MonthlyReportModal from './MonthlyReportModal'
import api from '@/services/api'

vi.mock('@/services/api', () => ({
  default: {
    get: vi.fn(),
  },
}))

describe('MonthlyReportModal', () => {
  it('permite selecionar mes/ano e baixa o PDF consolidado', async () => {
    const onClose = vi.fn()
    const createObjectURL = vi.fn(() => 'blob:mock-pdf')
    const revokeObjectURL = vi.fn()
    Object.defineProperty(window.URL, 'createObjectURL', { value: createObjectURL, writable: true })
    Object.defineProperty(window.URL, 'revokeObjectURL', { value: revokeObjectURL, writable: true })

    vi.mocked(api.get).mockResolvedValueOnce({ data: new Blob(['%PDF-1.4']) })

    render(<MonthlyReportModal portfolioId={5} onClose={onClose} />)

    fireEvent.change(screen.getByLabelText(/Mês de referência/i), { target: { value: '6' } })
    fireEvent.change(screen.getByLabelText(/Ano/i), { target: { value: '2026' } })
    fireEvent.click(screen.getByRole('button', { name: /Baixar PDF/i }))

    await waitFor(() => {
      expect(api.get).toHaveBeenCalledWith(
        '/portfolios/5/monthly-report/pdf',
        expect.objectContaining({
          params: { year: 2026, month: 6 },
          responseType: 'blob',
        }),
      )
      expect(onClose).toHaveBeenCalled()
    })
  })
})
