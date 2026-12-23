import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertCircle,
  CheckCircle2,
  Download,
  ExternalLink,
  Info,
  Landmark,
  RefreshCw,
  Sparkles,
  X,
} from 'lucide-react'
import api from '@/services/api'
import { useAppStore } from '@/store/appStore'
import { usePortfolios } from '@/hooks/usePortfolios'

interface OpenFinanceInvestment {
  id: string
  name: string
  code: string | null
  type: string
  subtype: string | null
  sgi_asset_type: string
  status: string
  is_active: boolean
  institution: string | null
  quantity: number
  sgi_quantity: number
  quantity_delta: number
  reconciliation_status: 'NEW' | 'MATCHED' | 'DELTA_BUY' | 'DELTA_SELL' | 'INACTIVE'
  balance: number
  amount: number
  issue_date: string | null
  due_date: string | null
  rate: number | null
  rate_type: string | null
  in_sgi_portfolio: boolean
}

interface OpenFinanceInvestmentsResponse {
  configured: boolean
  total_balance: number
  active_count: number
  inactive_count: number
  by_type: Record<string, number>
  items: OpenFinanceInvestment[]
}

interface ImportResult {
  imported_count: number
  skipped_count: number
  errors: { name: string; detail: string }[]
}

const TYPE_LABELS: Record<string, string> = {
  EQUITY: 'Renda Variável',
  FIXED_INCOME: 'Renda Fixa',
  MUTUAL_FUND: 'Fundos',
  ETF: 'ETFs',
  COE: 'COE',
  OTHER: 'Outros',
}

const SGI_TYPE_LABELS: Record<string, string> = {
  ACAO: 'Ação',
  FII: 'FII',
  BDR: 'BDR',
  ETF_NACIONAL: 'ETF Nacional',
  ETF_INTERNACIONAL: 'ETF Int.',
  TESOURO_DIRETO: 'Tesouro Direto',
  RENDA_FIXA: 'Renda Fixa',
  OUTRO: 'Outros',
}

function isSubscriptionRight(code: string | null) {
  return Boolean(code && /^[A-Z]{4}(12|13|14|15)$/.test(code.trim().toUpperCase()))
}

function fmtBRL(v: number) {
  return new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(v)
}

export default function OpenFinanceInvestmentsModal({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient()
  const { data: portfolios = [] } = usePortfolios()
  const selectedPortfolioId = useAppStore((s) => s.selectedPortfolioId)

  const defaultPortfolioId = useMemo(() => {
    if (portfolios.some((p) => Number(p.id) === Number(selectedPortfolioId))) {
      return Number(selectedPortfolioId)
    }
    return portfolios[0]?.id ?? null
  }, [portfolios, selectedPortfolioId])

  const [targetPortfolioId, setTargetPortfolioId] = useState<number | null>(null)
  const effectivePortfolioId = targetPortfolioId ?? defaultPortfolioId

  const [filterType, setFilterType] = useState<string>('ALL')
  const [includeInactive, setIncludeInactive] = useState<boolean>(false)
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set())
  const [importFeedback, setImportFeedback] = useState<ImportResult | null>(null)

  const isStaging = window.location.hostname.includes('staging')
  const sgfUrl = isStaging
    ? 'https://sgf-staging.lfconsultoria.dpdns.org'
    : 'https://sgf.lfconsultoria.dpdns.org'

  const { data, isLoading, isFetching, isError, refetch } = useQuery<OpenFinanceInvestmentsResponse>({
    queryKey: ['sgi-open-finance-investments', includeInactive, effectivePortfolioId],
    queryFn: async () => {
      const { data: resp } = await api.get('/open-finance/investments', {
        params: {
          include_inactive: includeInactive,
          ...(effectivePortfolioId ? { portfolio_id: effectivePortfolioId } : {}),
        },
      })
      return resp
    },
    staleTime: 60_000,
  })

  const invalidatePortfolioQueries = (portfolioId: number) => {
    queryClient.invalidateQueries({ queryKey: ['sgi-open-finance-investments'] })
    const keys = [
      'transactions',
      'portfolio-summary',
      'positions',
      'asset-distribution',
      'patrimonio-history',
      'summary',
      'rentabilidade-kpis',
      'rentabilidade-ativos',
      'rentabilidade-classes',
      'goals',
      'treasury',
    ]
    keys.forEach((key) => queryClient.invalidateQueries({ queryKey: [key, portfolioId] }))
  }

  const importMutation = useMutation<ImportResult, Error, OpenFinanceInvestment[]>({
    mutationFn: async (itemsToImport) => {
      if (!effectivePortfolioId) {
        throw new Error('Selecione uma carteira de destino antes de importar.')
      }
      const { data: resp } = await api.post('/open-finance/import', {
        portfolio_id: effectivePortfolioId,
        items: itemsToImport.map((it) => ({
          external_id: it.id,
          name: it.name,
          code: it.code,
          type: it.type,
          subtype: it.subtype,
          institution: it.institution,
          quantity: it.quantity,
          balance: it.balance,
          amount: it.amount,
          issue_date: it.issue_date,
          due_date: it.due_date,
          rate: it.rate,
          rate_type: it.rate_type,
          import_delta_only: it.reconciliation_status === 'DELTA_BUY',
        })),
      })
      return resp
    },
    onSuccess: (res) => {
      setImportFeedback(res)
      setSelectedIds(new Set())
      if (effectivePortfolioId) {
        invalidatePortfolioQueries(effectivePortfolioId)
      }
    },
  })

  const filteredItems = useMemo(
    () => (data?.items ?? []).filter((it) => filterType === 'ALL' || it.type === filterType),
    [data?.items, filterType]
  )

  const importableFiltered = useMemo(
    () =>
      filteredItems.filter(
        (it) =>
          it.is_active &&
          it.balance > 0 &&
          (it.reconciliation_status === 'NEW' || it.reconciliation_status === 'DELTA_BUY') &&
          !isSubscriptionRight(it.code)
      ),
    [filteredItems]
  )

  const toggleSelect = (id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const toggleSelectAll = () => {
    if (selectedIds.size === importableFiltered.length && importableFiltered.length > 0) {
      setSelectedIds(new Set())
    } else {
      setSelectedIds(new Set(importableFiltered.map((it) => it.id)))
    }
  }

  const handleImportSelected = () => {
    const items = (data?.items ?? []).filter((it) => selectedIds.has(it.id))
    if (items.length === 0) return
    setImportFeedback(null)
    importMutation.mutate(items)
  }

  const handleImportSingle = (item: OpenFinanceInvestment) => {
    setImportFeedback(null)
    importMutation.mutate([item])
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Open Finance — Investimentos"
      style={{
        position: 'fixed',
        inset: 0,
        zIndex: 80,
        background: 'oklch(0.1 0.01 240 / 0.6)',
        backdropFilter: 'blur(3px)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        padding: 16,
      }}
      onClick={onClose}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        style={{
          width: '100%',
          maxWidth: 920,
          maxHeight: '88vh',
          display: 'flex',
          flexDirection: 'column',
          background: 'var(--color-surface)',
          border: '1px solid var(--color-border)',
          borderRadius: 'var(--radius-xl)',
          boxShadow: 'var(--shadow-lg)',
          overflow: 'hidden',
        }}
      >
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            padding: '16px 20px',
            borderBottom: '1px solid var(--color-divider)',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <Landmark size={18} style={{ color: 'var(--color-primary)' }} />
            <div>
              <h2 style={{ margin: 0, fontSize: 'var(--text-base)', fontWeight: 700 }}>
                Open Finance — Investimentos
              </h2>
              <p style={{ margin: 0, fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)' }}>
                Consulte posições da sua conexão Meu Pluggy e importe novos ativos para a carteira
              </p>
            </div>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <button
              type="button"
              onClick={() => refetch()}
              disabled={isFetching}
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: 6,
                padding: '6px 12px',
                borderRadius: 'var(--radius-md)',
                border: '1px solid var(--color-border)',
                background: 'var(--color-surface-2)',
                color: 'var(--color-text)',
                fontSize: 'var(--text-xs)',
                cursor: 'pointer',
              }}
            >
              <RefreshCw size={13} className={isFetching ? 'animate-spin' : ''} />
              Atualizar
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label="Fechar"
              style={{
                padding: 6,
                borderRadius: 'var(--radius-md)',
                border: 'none',
                background: 'transparent',
                color: 'var(--color-text-muted)',
                cursor: 'pointer',
              }}
            >
              <X size={18} />
            </button>
          </div>
        </div>

        <div style={{ padding: 20, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 14 }}>
          {isLoading && (
            <p style={{ fontSize: 'var(--text-sm)', color: 'var(--color-text-muted)', margin: 0 }}>
              Consultando investimentos via Open Finance...
            </p>
          )}

          {isError && (
            <p style={{ fontSize: 'var(--text-sm)', color: 'var(--color-danger)', margin: 0 }}>
              Não foi possível consultar os investimentos do Open Finance agora. Tente novamente.
            </p>
          )}

          {data && !data.configured && (
            <div
              style={{
                padding: 20,
                borderRadius: 'var(--radius-lg)',
                border: '1px solid var(--color-border)',
                background: 'var(--color-surface-2)',
                display: 'flex',
                flexDirection: 'column',
                gap: 10,
              }}
            >
              <strong style={{ fontSize: 'var(--text-sm)' }}>
                Conexão Open Finance ainda não configurada
              </strong>
              <p style={{ margin: 0, fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)' }}>
                Configure sua conta gratuita do Meu Pluggy uma única vez na aba{' '}
                <strong>Importar</strong> do <strong>SG Finanças Pessoais</strong>. O{' '}
                <strong>SG Investimentos</strong> reutiliza automaticamente a mesma conexão para
                exibir e importar seus investimentos aqui.
              </p>
              <div>
                <a
                  href={sgfUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 6,
                    padding: '8px 14px',
                    borderRadius: 'var(--radius-md)',
                    background: 'var(--color-primary)',
                    color: '#fff',
                    fontSize: 'var(--text-xs)',
                    fontWeight: 600,
                    textDecoration: 'none',
                  }}
                >
                  Configurar no SG Finanças Pessoais
                  <ExternalLink size={13} />
                </a>
              </div>
            </div>
          )}

          {data && data.configured && (
            <>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: 10 }}>
                <div
                  style={{
                    padding: 12,
                    borderRadius: 'var(--radius-lg)',
                    border: '1px solid var(--color-border)',
                    background: 'var(--color-surface-2)',
                  }}
                >
                  <div style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)' }}>
                    Saldo Total (Ativos)
                  </div>
                  <div style={{ fontSize: 'var(--text-lg)', fontWeight: 700, marginTop: 4 }}>
                    {fmtBRL(data.total_balance)}
                  </div>
                </div>
                <div
                  style={{
                    padding: 12,
                    borderRadius: 'var(--radius-lg)',
                    border: '1px solid var(--color-border)',
                    background: 'var(--color-surface-2)',
                  }}
                >
                  <div style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)' }}>
                    Investimentos Ativos
                  </div>
                  <div style={{ fontSize: 'var(--text-lg)', fontWeight: 700, marginTop: 4 }}>
                    {data.active_count}
                  </div>
                </div>
                {Object.entries(data.by_type).map(([t, val]) => (
                  <div
                    key={t}
                    style={{
                      padding: 12,
                      borderRadius: 'var(--radius-lg)',
                      border: '1px solid var(--color-border)',
                      background: 'var(--color-surface-2)',
                    }}
                  >
                    <div style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)' }}>
                      {TYPE_LABELS[t] ?? t}
                    </div>
                    <div style={{ fontSize: 'var(--text-base)', fontWeight: 700, marginTop: 4 }}>
                      {fmtBRL(val)}
                    </div>
                  </div>
                ))}
              </div>

              {importFeedback && (
                <div
                  style={{
                    padding: '10px 14px',
                    borderRadius: 'var(--radius-md)',
                    border: `1px solid ${importFeedback.errors.length > 0 ? 'var(--color-warning)' : 'var(--color-success)'}`,
                    background: 'var(--color-surface-2)',
                    fontSize: 'var(--text-xs)',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 4,
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontWeight: 600 }}>
                    {importFeedback.errors.length > 0 ? (
                      <AlertCircle size={14} style={{ color: 'var(--color-warning)' }} />
                    ) : (
                      <CheckCircle2 size={14} style={{ color: 'var(--color-success)' }} />
                    )}
                    <span>
                      Importação concluída: {importFeedback.imported_count} importado(s),{' '}
                      {importFeedback.skipped_count} já existente(s)
                      {importFeedback.errors.length > 0
                        ? `, ${importFeedback.errors.length} com aviso`
                        : ''}
                      .
                    </span>
                  </div>
                  {importFeedback.errors.map((err, idx) => (
                    <div key={idx} style={{ color: 'var(--color-text-muted)', paddingLeft: 20 }}>
                      • <strong>{err.name}</strong>: {err.detail}
                    </div>
                  ))}
                </div>
              )}

              {importMutation.isError && (
                <div
                  style={{
                    padding: '10px 14px',
                    borderRadius: 'var(--radius-md)',
                    border: '1px solid var(--color-danger)',
                    color: 'var(--color-danger)',
                    fontSize: 'var(--text-xs)',
                  }}
                >
                  Erro ao importar: {importMutation.error?.message || 'tente novamente.'}
                </div>
              )}

              <div
                style={{
                  display: 'flex',
                  flexWrap: 'wrap',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: 10,
                  padding: '10px 12px',
                  borderRadius: 'var(--radius-lg)',
                  border: '1px solid var(--color-border)',
                  background: 'var(--color-surface-2)',
                }}
              >
                <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 10 }}>
                  <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 'var(--text-xs)' }}>
                    <span style={{ color: 'var(--color-text-muted)' }}>Carteira de destino:</span>
                    <select
                      value={effectivePortfolioId ?? ''}
                      onChange={(e) => {
                        setTargetPortfolioId(Number(e.target.value))
                        setSelectedIds(new Set())
                        setImportFeedback(null)
                      }}
                      style={{
                        padding: '4px 8px',
                        borderRadius: 'var(--radius-md)',
                        border: '1px solid var(--color-border)',
                        background: 'var(--color-surface)',
                        color: 'var(--color-text)',
                        fontSize: 'var(--text-xs)',
                      }}
                    >
                      {portfolios.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name}
                        </option>
                      ))}
                    </select>
                  </label>

                  {data.inactive_count > 0 && (
                    <label
                      style={{
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: 6,
                        fontSize: 'var(--text-xs)',
                        color: 'var(--color-text-muted)',
                        cursor: 'pointer',
                      }}
                    >
                      <input
                        type="checkbox"
                        checked={includeInactive}
                        onChange={(e) => setIncludeInactive(e.target.checked)}
                      />
                      Mostrar resgatados / zerados ({data.inactive_count})
                    </label>
                  )}
                </div>

                <button
                  type="button"
                  onClick={handleImportSelected}
                  disabled={selectedIds.size === 0 || importMutation.isPending || !effectivePortfolioId}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 6,
                    padding: '6px 12px',
                    borderRadius: 'var(--radius-md)',
                    border: 'none',
                    background:
                      selectedIds.size > 0 && !importMutation.isPending
                        ? 'var(--color-primary)'
                        : 'var(--color-border)',
                    color: selectedIds.size > 0 ? '#fff' : 'var(--color-text-muted)',
                    fontSize: 'var(--text-xs)',
                    fontWeight: 600,
                    cursor: selectedIds.size > 0 && !importMutation.isPending ? 'pointer' : 'not-allowed',
                  }}
                >
                  <Download size={13} />
                  {importMutation.isPending
                    ? 'Importando...'
                    : `Importar selecionados (${selectedIds.size})`}
                </button>
              </div>

              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                {['ALL', ...Object.keys(data.by_type)].map((t) => {
                  const active = filterType === t
                  return (
                    <button
                      key={t}
                      type="button"
                      onClick={() => setFilterType(t)}
                      style={{
                        padding: '5px 11px',
                        borderRadius: 'var(--radius-md)',
                        fontSize: 'var(--text-xs)',
                        fontWeight: active ? 600 : 500,
                        cursor: 'pointer',
                        border: active
                          ? '1px solid var(--color-primary)'
                          : '1px solid var(--color-border)',
                        background: active
                          ? 'oklch(from var(--color-primary) l c h / 0.14)'
                          : 'transparent',
                        color: active ? 'var(--color-primary)' : 'var(--color-text-muted)',
                      }}
                    >
                      {t === 'ALL' ? `Todos (${filteredItems.length})` : TYPE_LABELS[t] ?? t}
                    </button>
                  )
                })}
              </div>

              <div style={{ overflowX: 'auto' }}>
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 'var(--text-xs)' }}>
                  <thead>
                    <tr
                      style={{
                        borderBottom: '1px solid var(--color-border)',
                        textAlign: 'left',
                        color: 'var(--color-text-muted)',
                      }}
                    >
                      <th style={{ padding: '8px 6px', width: 28 }}>
                        <input
                          type="checkbox"
                          aria-label="Selecionar todos os novos ativos"
                          checked={
                            importableFiltered.length > 0 &&
                            selectedIds.size === importableFiltered.length
                          }
                          disabled={importableFiltered.length === 0}
                          onChange={toggleSelectAll}
                        />
                      </th>
                      <th style={{ padding: '8px 6px' }}>Ativo / Título</th>
                      <th style={{ padding: '8px 6px' }}>Tipo</th>
                      <th style={{ padding: '8px 6px', textAlign: 'right' }}>Qtd. (SGI / OF)</th>
                      <th style={{ padding: '8px 6px', textAlign: 'right' }}>Saldo Atual</th>
                      <th style={{ padding: '8px 6px' }}>Status</th>
                      <th style={{ padding: '8px 6px', textAlign: 'right' }}>Ação</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredItems.map((it) => {
                      const isDeltaBuy = it.reconciliation_status === 'DELTA_BUY'
                      const isDeltaSell = it.reconciliation_status === 'DELTA_SELL'
                      const canImport =
                        it.is_active &&
                        it.balance > 0 &&
                        (it.reconciliation_status === 'NEW' || isDeltaBuy)
                      return (
                        <tr
                          key={it.id}
                          style={{
                            borderBottom: '1px solid var(--color-divider)',
                            opacity: it.is_active ? 1 : 0.6,
                          }}
                        >
                          <td style={{ padding: '8px 6px' }}>
                            <input
                              type="checkbox"
                              disabled={!canImport}
                              checked={selectedIds.has(it.id)}
                              onChange={() => toggleSelect(it.id)}
                            />
                          </td>
                          <td style={{ padding: '8px 6px' }}>
                            <div style={{ fontWeight: 600 }}>{it.name}</div>
                            <div style={{ fontSize: 11, color: 'var(--color-text-muted)' }}>
                              {[
                                it.code,
                                it.subtype,
                                it.due_date ? `Venc. ${it.due_date}` : null,
                                it.rate ? `${it.rate}% ${it.rate_type ?? ''}` : null,
                              ]
                                .filter(Boolean)
                                .join(' · ')}
                            </div>
                          </td>
                          <td style={{ padding: '8px 6px', color: 'var(--color-text-muted)' }}>
                            {SGI_TYPE_LABELS[it.sgi_asset_type] ?? TYPE_LABELS[it.type] ?? it.type}
                          </td>
                          <td style={{ padding: '8px 6px', textAlign: 'right' }}>
                            {it.quantity > 0 ? (
                              <div>
                                <span>
                                  {it.sgi_quantity > 0
                                    ? `${it.sgi_quantity.toLocaleString('pt-BR', { maximumFractionDigits: 4 })} / `
                                    : ''}
                                  <strong>
                                    {it.quantity.toLocaleString('pt-BR', { maximumFractionDigits: 4 })}
                                  </strong>
                                </span>
                                {isDeltaBuy && (
                                  <div style={{ fontSize: 10, color: 'var(--color-primary)', fontWeight: 600 }}>
                                    +{it.quantity_delta.toLocaleString('pt-BR', { maximumFractionDigits: 4 })} novo
                                  </div>
                                )}
                                {isDeltaSell && (
                                  <div style={{ fontSize: 10, color: 'var(--color-warning)', fontWeight: 600 }}>
                                    {it.quantity_delta.toLocaleString('pt-BR', { maximumFractionDigits: 4 })} no OF
                                  </div>
                                )}
                              </div>
                            ) : (
                              '—'
                            )}
                          </td>
                          <td style={{ padding: '8px 6px', textAlign: 'right', fontWeight: 600 }}>
                            {fmtBRL(it.balance)}
                          </td>
                          <td style={{ padding: '8px 6px' }}>
                            {!it.is_active ? (
                              <span style={{ color: 'var(--color-text-muted)' }}>Resgatado / Zerado</span>
                            ) : isDeltaBuy ? (
                              <span
                                style={{
                                  display: 'inline-flex',
                                  alignItems: 'center',
                                  gap: 4,
                                  color: 'var(--color-primary)',
                                  fontWeight: 600,
                                }}
                              >
                                <Sparkles size={13} /> Novo aporte
                              </span>
                            ) : isDeltaSell ? (
                              <span
                                style={{
                                  display: 'inline-flex',
                                  alignItems: 'center',
                                  gap: 4,
                                  color: 'var(--color-warning)',
                                  fontWeight: 600,
                                }}
                              >
                                <AlertCircle size={13} /> Divergência
                              </span>
                            ) : it.in_sgi_portfolio ? (
                              <span
                                style={{
                                  display: 'inline-flex',
                                  alignItems: 'center',
                                  gap: 4,
                                  color: 'var(--color-success)',
                                  fontWeight: 600,
                                }}
                              >
                                <CheckCircle2 size={13} /> Conciliado
                              </span>
                            ) : (
                              <span
                                style={{
                                  display: 'inline-flex',
                                  alignItems: 'center',
                                  gap: 4,
                                  color: 'var(--color-primary)',
                                  fontWeight: 600,
                                }}
                              >
                                <Sparkles size={13} /> Novo
                              </span>
                            )}
                          </td>
                          <td style={{ padding: '8px 6px', textAlign: 'right' }}>
                            {canImport ? (
                              <button
                                type="button"
                                onClick={() => handleImportSingle(it)}
                                disabled={importMutation.isPending || !effectivePortfolioId}
                                style={{
                                  display: 'inline-flex',
                                  alignItems: 'center',
                                  gap: 4,
                                  padding: '4px 10px',
                                  borderRadius: 'var(--radius-md)',
                                  border: '1px solid var(--color-primary)',
                                  background: 'oklch(from var(--color-primary) l c h / 0.12)',
                                  color: 'var(--color-primary)',
                                  fontSize: 11,
                                  fontWeight: 600,
                                  cursor: importMutation.isPending ? 'wait' : 'pointer',
                                }}
                              >
                                <Download size={12} />
                                {isDeltaBuy
                                  ? `Importar +${it.quantity_delta.toLocaleString('pt-BR', { maximumFractionDigits: 4 })}`
                                  : 'Importar'}
                              </button>
                            ) : (
                              <span style={{ color: 'var(--color-text-muted)' }}>—</span>
                            )}
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>

              <div
                style={{
                  display: 'flex',
                  alignItems: 'flex-start',
                  gap: 8,
                  padding: '10px 12px',
                  borderRadius: 'var(--radius-md)',
                  background: 'var(--color-surface-2)',
                  fontSize: 11,
                  color: 'var(--color-text-muted)',
                }}
              >
                <Info size={14} style={{ flexShrink: 0, marginTop: 1 }} />
                <span>
                  O Open Finance retorna apenas as instituições conectadas no Meu Pluggy e posições
                  que o banco envia como <strong>ativas</strong>. Títulos de Renda Fixa já resgatados
                  (saldo R$ 0,00) ficam ocultos por padrão e podem ser consultados marcando{' '}
                  <strong>Mostrar resgatados / zerados</strong>.
                </span>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
