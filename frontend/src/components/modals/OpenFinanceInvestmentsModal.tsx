import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { CheckCircle2, ExternalLink, Landmark, RefreshCw, Sparkles, X } from 'lucide-react'
import api from '@/services/api'

interface OpenFinanceInvestment {
  id: string
  name: string
  code: string | null
  type: string
  subtype: string | null
  institution: string | null
  quantity: number
  balance: number
  amount: number
  due_date: string | null
  rate: number | null
  rate_type: string | null
  in_sgi_portfolio: boolean
}

interface OpenFinanceInvestmentsResponse {
  configured: boolean
  total_balance: number
  active_count: number
  by_type: Record<string, number>
  items: OpenFinanceInvestment[]
}

const TYPE_LABELS: Record<string, string> = {
  EQUITY: 'Renda Variável',
  FIXED_INCOME: 'Renda Fixa',
  MUTUAL_FUND: 'Fundos',
  ETF: 'ETFs',
  COE: 'COE',
  OTHER: 'Outros',
}

function fmtBRL(v: number) {
  return new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(v)
}

export default function OpenFinanceInvestmentsModal({ onClose }: { onClose: () => void }) {
  const [filterType, setFilterType] = useState<string>('ALL')
  const isStaging = window.location.hostname.includes('staging')
  const sgfUrl = isStaging
    ? 'https://sgf-staging.lfconsultoria.dpdns.org'
    : 'https://sgf.lfconsultoria.dpdns.org'

  const { data, isLoading, isFetching, isError, refetch } = useQuery<OpenFinanceInvestmentsResponse>({
    queryKey: ['sgi-open-finance-investments'],
    queryFn: async () => {
      const { data: resp } = await api.get('/open-finance/investments')
      return resp
    },
    staleTime: 60_000,
  })

  const filteredItems = (data?.items ?? []).filter(
    (it) => filterType === 'ALL' || it.type === filterType
  )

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
          maxWidth: 820,
          maxHeight: '85vh',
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
                Open Finance — Investimentos Ativos
              </h2>
              <p style={{ margin: 0, fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)' }}>
                Posições ativas lidas diretamente da sua conexão Meu Pluggy (somente leitura)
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

        <div style={{ padding: 20, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 16 }}>
          {isLoading && (
            <p style={{ fontSize: 'var(--text-sm)', color: 'var(--color-text-muted)', margin: 0 }}>
              Consultando investimentos ativos via Open Finance...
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
                exibir seus investimentos ativos aqui.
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
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: 10 }}>
                <div
                  style={{
                    padding: 12,
                    borderRadius: 'var(--radius-lg)',
                    border: '1px solid var(--color-border)',
                    background: 'var(--color-surface-2)',
                  }}
                >
                  <div style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)' }}>
                    Saldo Total (Open Finance)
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
                      {t === 'ALL' ? `Todos (${data.active_count})` : TYPE_LABELS[t] ?? t}
                    </button>
                  )
                })}
              </div>

              <div style={{ overflowX: 'auto' }}>
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 'var(--text-xs)' }}>
                  <thead>
                    <tr style={{ borderBottom: '1px solid var(--color-border)', textAlign: 'left', color: 'var(--color-text-muted)' }}>
                      <th style={{ padding: '8px 6px' }}>Ativo / Título</th>
                      <th style={{ padding: '8px 6px' }}>Tipo</th>
                      <th style={{ padding: '8px 6px', textAlign: 'right' }}>Qtd.</th>
                      <th style={{ padding: '8px 6px', textAlign: 'right' }}>Saldo Atual</th>
                      <th style={{ padding: '8px 6px' }}>Status SGI</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredItems.map((it) => (
                      <tr key={it.id} style={{ borderBottom: '1px solid var(--color-divider)' }}>
                        <td style={{ padding: '8px 6px' }}>
                          <div style={{ fontWeight: 600 }}>{it.name}</div>
                          <div style={{ fontSize: 11, color: 'var(--color-text-muted)' }}>
                            {[it.code, it.due_date ? `Venc. ${it.due_date}` : null, it.rate ? `${it.rate}% ${it.rate_type ?? ''}` : null]
                              .filter(Boolean)
                              .join(' · ')}
                          </div>
                        </td>
                        <td style={{ padding: '8px 6px', color: 'var(--color-text-muted)' }}>
                          {TYPE_LABELS[it.type] ?? it.type}
                        </td>
                        <td style={{ padding: '8px 6px', textAlign: 'right' }}>
                          {it.quantity > 0 ? it.quantity.toLocaleString('pt-BR', { maximumFractionDigits: 4 }) : '—'}
                        </td>
                        <td style={{ padding: '8px 6px', textAlign: 'right', fontWeight: 600 }}>
                          {fmtBRL(it.balance)}
                        </td>
                        <td style={{ padding: '8px 6px' }}>
                          {it.in_sgi_portfolio ? (
                            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4, color: 'var(--color-success)', fontWeight: 600 }}>
                              <CheckCircle2 size={13} /> Na carteira
                            </span>
                          ) : (
                            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4, color: 'var(--color-primary)', fontWeight: 600 }}>
                              <Sparkles size={13} /> Novo no Open Finance
                            </span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
