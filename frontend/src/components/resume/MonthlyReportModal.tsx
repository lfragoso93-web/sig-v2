import { useState } from 'react'
import { Download, FileText } from 'lucide-react'
import Modal from '@/components/ui/Modal'
import api from '@/services/api'
import { getApiErrorMessage } from '@/utils/apiError'

const MONTHS = [
  { value: 1, label: 'Janeiro' },
  { value: 2, label: 'Fevereiro' },
  { value: 3, label: 'Março' },
  { value: 4, label: 'Abril' },
  { value: 5, label: 'Maio' },
  { value: 6, label: 'Junho' },
  { value: 7, label: 'Julho' },
  { value: 8, label: 'Agosto' },
  { value: 9, label: 'Setembro' },
  { value: 10, label: 'Outubro' },
  { value: 11, label: 'Novembro' },
  { value: 12, label: 'Dezembro' },
]

interface Props {
  portfolioId: number
  onClose: () => void
}

export default function MonthlyReportModal({ portfolioId, onClose }: Props) {
  const now = new Date()
  const defaultDate = new Date(now.getFullYear(), now.getMonth() - 1, 1)
  const [year, setYear] = useState(defaultDate.getFullYear())
  const [month, setMonth] = useState(defaultDate.getMonth() + 1)
  const [downloading, setDownloading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const currentYear = now.getFullYear()
  const years = Array.from({ length: 6 }, (_, i) => currentYear - i)

  const handleDownload = async () => {
    setDownloading(true)
    setError(null)
    try {
      const response = await api.get<Blob>(
        `/portfolios/${portfolioId}/monthly-report/pdf`,
        {
          params: { year, month },
          responseType: 'blob',
        },
      )
      const blob = new Blob([response.data], { type: 'application/pdf' })
      const url = window.URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = `extrato_mensal_${year}_${String(month).padStart(2, '0')}.pdf`
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.URL.revokeObjectURL(url)
      onClose()
    } catch (err: unknown) {
      setError(getApiErrorMessage(err, 'Não foi possível gerar o extrato mensal em PDF.'))
    } finally {
      setDownloading(false)
    }
  }

  return (
    <Modal open title="Extrato Executivo Mensal (PDF)" onClose={onClose} size="md">
      <div className="flex flex-col gap-4">
        <div className="flex items-start gap-2.5 text-xs" style={{ color: 'var(--color-text-muted)' }}>
          <FileText className="w-4 h-4 shrink-0 mt-0.5" style={{ color: 'var(--color-primary)' }} />
          <p>
            Gere um relatório consolidado em PDF com evolução patrimonial, rentabilidade vs. CDI/IBOV/IPCA, alocação por classe, proventos recebidos e resumo fiscal do mês selecionado.
          </p>
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div className="flex flex-col gap-1">
            <label htmlFor="report-month" className="text-xs font-medium" style={{ color: 'var(--color-text-muted)' }}>
              Mês de referência
            </label>
            <select
              id="report-month"
              value={month}
              onChange={e => setMonth(Number(e.target.value))}
              className="input text-xs"
            >
              {MONTHS.map(m => (
                <option key={m.value} value={m.value}>{m.label}</option>
              ))}
            </select>
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor="report-year" className="text-xs font-medium" style={{ color: 'var(--color-text-muted)' }}>
              Ano
            </label>
            <select
              id="report-year"
              value={year}
              onChange={e => setYear(Number(e.target.value))}
              className="input text-xs"
            >
              {years.map(y => (
                <option key={y} value={y}>{y}</option>
              ))}
            </select>
          </div>
        </div>

        {error && (
          <p role="alert" className="text-xs" style={{ color: 'var(--color-danger, var(--color-error))' }}>
            {error}
          </p>
        )}

        <div className="flex items-center justify-end gap-2 pt-2">
          <button
            type="button"
            onClick={onClose}
            disabled={downloading}
            className="btn-secondary text-xs px-3 py-1.5"
          >
            Cancelar
          </button>
          <button
            type="button"
            onClick={handleDownload}
            disabled={downloading}
            className="btn-primary text-xs px-3 py-1.5 inline-flex items-center gap-1.5"
          >
            <Download className="w-3.5 h-3.5" />
            {downloading ? 'Gerando PDF...' : 'Baixar PDF'}
          </button>
        </div>
      </div>
    </Modal>
  )
}
