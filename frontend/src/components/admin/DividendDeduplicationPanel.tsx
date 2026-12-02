import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { AlertTriangle, CheckCircle2, Loader2, RefreshCw, Search, ShieldCheck } from 'lucide-react'
import api from '@/services/api'

interface TickerBreakdown {
  asset_id: number
  ticker: string
  asset_type: string
  total_events_before: number
  duplicates_to_delete?: number
  duplicates_deleted?: number
  rows_to_reclassify?: number
  rows_reclassified?: number
  total_events_after: number
  reasons: Record<string, number>
}

interface DuplicateSample {
  ticker: string
  reason: string
  deleted_id: number
  deleted_source?: string
  deleted_ex_date?: string
  deleted_payment_date?: string | null
  deleted_value?: number
  kept_id?: number | null
  kept_source?: string
  kept_ex_date?: string
  kept_payment_date?: string | null
  kept_value?: number
  ex_date?: string
  payment_date?: string | null
  value_per_unit?: number
  source?: string
  dividend_type: string
}

interface DeduplicationReport {
  dry_run: boolean
  filter_ticker: string | null
  total_asset_dividends_scanned: number
  assets_scanned: number
  affected_assets_count: number
  rows_to_delete?: number
  rows_deleted?: number
  rows_to_reclassify?: number
  rows_reclassified?: number
  rows_metadata_enriched?: number
  reasons_breakdown: Record<string, number>
  affected_portfolio_ids: number[]
  snapshot_rebuild_queued_portfolio_ids?: number[]
  per_ticker: TickerBreakdown[]
  samples: DuplicateSample[]
}

const REASON_LABELS: Record<string, string> = {
  cross_source_duplicate: 'Duplicata entre fontes (B3 x BRAPI)',
  yahoo_shadowed_by_authoritative: 'Yahoo sobreposto por fonte oficial',
  b3_wrong_share_class: 'Classe acionária B3 divergente (ex.: ON/PN em Unit)',
  same_source_payment_date_confirmed: 'Data de pagamento confirmada (preliminar x final)',
  same_source_value_updated: 'Valor atualizado (Selic / precisão)',
  same_source_aggregate_duplicate: 'Linha agregada redundante da mesma fonte',
  post_reclassify_identity_collision: 'Colisão após reclassificação de tipo',
}

export default function DividendDeduplicationPanel() {
  const [tickerFilter, setTickerFilter] = useState('')
  const [rebuildSnapshots, setRebuildSnapshots] = useState(true)
  const [report, setReport] = useState<DeduplicationReport | null>(null)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  const auditMutation = useMutation({
    mutationFn: () =>
      api
        .get<DeduplicationReport>('/admin/dividends/duplicates-audit', {
          params: {
            ticker: tickerFilter.trim().toUpperCase() || undefined,
            sample_limit: 50,
          },
        })
        .then(r => r.data),
    onSuccess: data => {
      setErrorMsg(null)
      setReport(data)
    },
    onError: () => {
      setErrorMsg('Falha ao executar auditoria de proventos duplicados.')
    },
  })

  const cleanupMutation = useMutation({
    mutationFn: (auditedTicker: string | null) =>
      api
        .post<DeduplicationReport>('/admin/dividends/deduplicate', null, {
          params: {
            dry_run: false,
            rebuild_snapshots: rebuildSnapshots,
            ticker: auditedTicker || undefined,
            sample_limit: 50,
          },
        })
        .then(r => r.data),
    onSuccess: data => {
      setErrorMsg(null)
      setReport(data)
    },
    onError: () => {
      setErrorMsg('Falha ao executar limpeza de proventos duplicados.')
    },
  })

  const isBusy = auditMutation.isPending || cleanupMutation.isPending
  const pendingDeletes = report?.dry_run ? (report.rows_to_delete ?? 0) : 0
  const pendingReclass = report?.dry_run ? (report.rows_to_reclassify ?? 0) : 0
  const hasPendingActions = pendingDeletes > 0 || pendingReclass > 0

  return (
    <div className="flex flex-col gap-3">
      <p className="text-xs leading-relaxed" style={{ color: 'var(--color-text-muted)' }}>
        Audite duplicidades em <code>asset_dividends</code> (cruzamento B3 × BRAPI, fallback Yahoo,
        classes incorretas em Units e atualizações de Selic/data de pagamento) sem alterar dados
        antes de aplicar a limpeza e recalcular os snapshots das carteiras afetadas.
      </p>

      <div className="flex flex-wrap items-center gap-2">
        <input
          type="text"
          value={tickerFilter}
          onChange={e => {
            setTickerFilter(e.target.value.toUpperCase())
            setReport(null)
            setErrorMsg(null)
          }}
          placeholder="Ticker opcional (ex.: WEGE3, MTRE3)"
          className="input text-xs w-56"
        />

        <button
          type="button"
          onClick={() => auditMutation.mutate()}
          disabled={isBusy}
          className="btn btn-secondary text-xs px-3 py-1.5"
        >
          {auditMutation.isPending ? <Loader2 size={13} className="animate-spin" /> : <Search size={13} />}
          Auditar duplicatas (somente leitura)
        </button>

        {report?.dry_run && hasPendingActions && (
          <button
            type="button"
            onClick={() => cleanupMutation.mutate(report.filter_ticker)}
            disabled={isBusy}
            className="btn btn-primary text-xs px-3 py-1.5"
          >
            {cleanupMutation.isPending ? <Loader2 size={13} className="animate-spin" /> : <RefreshCw size={13} />}
            Aplicar limpeza ({pendingDeletes} duplicatas{pendingReclass > 0 ? ` + ${pendingReclass} reclass.` : ''})
          </button>
        )}
      </div>

      <label className="flex items-center gap-2 text-xs cursor-pointer select-none" style={{ color: 'var(--color-text-muted)' }}>
        <input
          type="checkbox"
          checked={rebuildSnapshots}
          onChange={e => setRebuildSnapshots(e.target.checked)}
        />
        Recalcular automaticamente os snapshots e TWR das carteiras afetadas após a limpeza
      </label>

      {errorMsg && (
        <div
          className="rounded-lg p-2.5 text-xs flex items-center gap-2"
          style={{
            background: 'oklch(from var(--color-danger) l c h / 0.1)',
            color: 'var(--color-danger)',
            border: '1px solid oklch(from var(--color-danger) l c h / 0.25)',
          }}
        >
          <AlertTriangle size={14} />
          <span>{errorMsg}</span>
        </div>
      )}

      {report && (
        <div
          className="rounded-lg p-3 flex flex-col gap-3"
          style={{
            background: 'var(--color-surface-offset)',
            border: '1px solid var(--color-border)',
          }}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-semibold" style={{ color: 'var(--color-text)' }}>
              {report.dry_run ? (
                hasPendingActions ? (
                  <AlertTriangle size={14} style={{ color: 'var(--color-warning)' }} />
                ) : (
                  <ShieldCheck size={14} style={{ color: 'var(--color-success)' }} />
                )
              ) : (
                <CheckCircle2 size={14} style={{ color: 'var(--color-success)' }} />
              )}
              <span>
                {report.dry_run
                  ? hasPendingActions
                    ? 'Auditoria concluída — duplicatas detectadas (nenhuma alteração gravada)'
                    : 'Auditoria concluída — nenhuma duplicata encontrada'
                  : 'Limpeza aplicada com sucesso'}
              </span>
            </div>
            <span className="text-[11px]" style={{ color: 'var(--color-text-muted)' }}>
              {report.total_asset_dividends_scanned} eventos analisados em {report.assets_scanned} ativos
            </span>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
            <div className="rounded-md p-2" style={{ background: 'var(--color-surface)' }}>
              <div className="text-[11px]" style={{ color: 'var(--color-text-muted)' }}>Ativos afetados</div>
              <div className="font-semibold text-sm" style={{ color: 'var(--color-text)' }}>
                {report.affected_assets_count}
              </div>
            </div>
            <div className="rounded-md p-2" style={{ background: 'var(--color-surface)' }}>
              <div className="text-[11px]" style={{ color: 'var(--color-text-muted)' }}>
                {report.dry_run ? 'Duplicatas a remover' : 'Duplicatas removidas'}
              </div>
              <div className="font-semibold text-sm" style={{ color: 'var(--color-text)' }}>
                {report.dry_run ? (report.rows_to_delete ?? 0) : (report.rows_deleted ?? 0)}
              </div>
            </div>
            <div className="rounded-md p-2" style={{ background: 'var(--color-surface)' }}>
              <div className="text-[11px]" style={{ color: 'var(--color-text-muted)' }}>
                {report.dry_run ? 'Tipos a corrigir' : 'Tipos corrigidos'}
              </div>
              <div className="font-semibold text-sm" style={{ color: 'var(--color-text)' }}>
                {report.dry_run ? (report.rows_to_reclassify ?? 0) : (report.rows_reclassified ?? 0)}
              </div>
            </div>
            <div className="rounded-md p-2" style={{ background: 'var(--color-surface)' }}>
              <div className="text-[11px]" style={{ color: 'var(--color-text-muted)' }}>Carteiras impactadas</div>
              <div className="font-semibold text-sm" style={{ color: 'var(--color-text)' }}>
                {report.affected_portfolio_ids.length}
              </div>
            </div>
          </div>

          {!report.dry_run && (report.snapshot_rebuild_queued_portfolio_ids?.length ?? 0) > 0 && (
            <p className="text-xs" style={{ color: 'var(--color-success)' }}>
              Recálculo de snapshots e TWR enfileirado em background para{' '}
              {report.snapshot_rebuild_queued_portfolio_ids?.length} carteira(s).
            </p>
          )}

          {Object.keys(report.reasons_breakdown).length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {Object.entries(report.reasons_breakdown).map(([reason, count]) => (
                <span
                  key={reason}
                  className="text-[11px] px-2 py-0.5 rounded-full"
                  style={{
                    background: 'var(--color-surface)',
                    border: '1px solid var(--color-border)',
                    color: 'var(--color-text)',
                  }}
                >
                  {REASON_LABELS[reason] ?? reason}: <strong>{count}</strong>
                </span>
              ))}
            </div>
          )}

          {report.per_ticker.length > 0 && (
            <div className="overflow-x-auto max-h-56">
              <table className="w-full text-xs">
                <thead>
                  <tr style={{ color: 'var(--color-text-muted)', borderBottom: '1px solid var(--color-divider)' }}>
                    <th className="text-left py-1.5 pr-2">Ativo</th>
                    <th className="text-left py-1.5 pr-2">Classe</th>
                    <th className="text-right py-1.5 px-2">Antes</th>
                    <th className="text-right py-1.5 px-2">Duplicatas</th>
                    <th className="text-right py-1.5 pl-2">Depois</th>
                  </tr>
                </thead>
                <tbody>
                  {report.per_ticker.slice(0, 30).map(row => (
                    <tr key={row.asset_id} style={{ borderBottom: '1px solid var(--color-divider)' }}>
                      <td className="py-1.5 pr-2 font-semibold" style={{ color: 'var(--color-text)' }}>{row.ticker}</td>
                      <td className="py-1.5 pr-2" style={{ color: 'var(--color-text-muted)' }}>{row.asset_type}</td>
                      <td className="py-1.5 px-2 text-right tabular-nums">{row.total_events_before}</td>
                      <td className="py-1.5 px-2 text-right tabular-nums font-semibold" style={{ color: 'var(--color-warning)' }}>
                        {report.dry_run ? (row.duplicates_to_delete ?? 0) : (row.duplicates_deleted ?? 0)}
                      </td>
                      <td className="py-1.5 pl-2 text-right tabular-nums">{row.total_events_after}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
