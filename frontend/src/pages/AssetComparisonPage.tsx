import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import {
  AlertTriangle,
  ArrowRight,
  Award,
  CheckCircle2,
  Compass,
  FileText,
  Loader2,
  Plus,
  RefreshCw,
  Scale,
  Search,
  Sparkles,
  Table2,
  X,
} from 'lucide-react'
import api from '@/services/api'

type CatalogAsset = { id: number; ticker: string; name: string | null; asset_type: string; currency?: string }
type ComparisonAsset = CatalogAsset & {
  currency: string
  last_price: number | null
  last_price_updated_at: string | null
  enrichment: Record<string, unknown>
}

interface ComparisonAiHighlight {
  criterion: string
  label: string
  winner_ticker: string
  metric_display: string
  reason: string
}

interface ComparisonAiAssetCard {
  id: number
  rank: number
  ticker: string
  name: string
  asset_type: string
  currency: string
  last_price: number | null
  last_price_updated_at: string | null
  coverage_status: string
  score: number
  verdict_label: string
  summary: string
  valuation_reading: string
  investor_profile_fit: string
  pros: string[]
  cons: string[]
  reports_count: number
  latest_report_title: string | null
  metrics: {
    pe: number | null
    pvp: number | null
    dy_pct: number | null
    roe_pct: number | null
    net_margin_pct: number | null
    vacancy_pct: number | null
    return_30d_pct: number | null
    return_90d_pct: number | null
    return_1y_pct: number | null
    payments_count_12m: number | null
  }
}

export interface ComparisonAiResponse {
  compared_count: number
  distinct_classes: string[]
  distinct_currencies: string[]
  executive_summary: string
  highlights: ComparisonAiHighlight[]
  ranking: ComparisonAiAssetCard[]
  key_differences: string[]
  scenario_guidance: string[]
  risk_warnings: string[]
  provider_mode: string
  is_deterministic: boolean
  generated_at: string
  disclaimer: string
}

const sections: Array<{ key: string; title: string }> = [
  { key: 'stock_fundamentals', title: 'Fundamentos de ações' },
  { key: 'fii_indicators', title: 'Indicadores de FIIs' },
  { key: 'etf_indicators', title: 'Indicadores de ETFs' },
  { key: 'bdr_indicators', title: 'Indicadores de BDRs' },
  { key: 'crypto_indicators', title: 'Indicadores de criptoativos' },
  { key: 'treasury_indicators', title: 'Indicadores de Tesouro' },
  { key: 'international_profile', title: 'Perfil internacional' },
  { key: 'dividend_metrics', title: 'Proventos (12 meses)' },
]

const labels: Record<string, string> = {
  pe: 'P/L', forward_pe: 'P/L projetado', pb: 'P/VP', dividend_yield: 'Dividend yield', eps: 'LPA',
  market_cap: 'Valor de mercado', enterprise_value: 'Valor da firma', enterprise_to_ebitda: 'EV/EBITDA',
  net_revenue: 'Receita líquida', net_income: 'Lucro líquido', ebitda: 'EBITDA', net_margin: 'Margem líquida',
  operating_margin: 'Margem operacional', gross_margin: 'Margem bruta', roe: 'ROE', roa: 'ROA', net_debt: 'Dívida líquida',
  total_debt: 'Dívida total', free_cash_flow: 'Fluxo de caixa livre', book_value: 'Valor patrimonial', peg_ratio: 'PEG',
  beta: 'Beta', sector: 'Setor', industry: 'Indústria', description: 'Descrição', website: 'Site', employees: 'Funcionários',
  recommendation: 'Recomendação', target_price: 'Preço-alvo', pvp: 'P/VP', dividend_yield_1m: 'DY (1 mês)', net_worth: 'Patrimônio líquido',
  nav_per_share: 'Valor patrimonial por cota', share_holders: 'Cotistas', shares_outstanding: 'Cotas emitidas',
  physical_vacancy: 'Vacância física', financial_vacancy: 'Vacância financeira', properties_count: 'Imóveis', total_area_m2: 'Área total (m²)',
  segment: 'Segmento', segment_type: 'Tipo de segmento', management_type: 'Gestão', administrator_name: 'Administradora', administrator_cnpj: 'CNPJ da administradora',
  symbol: 'Código', benchmark: 'Índice de referência', expense_ratio: 'Taxa de administração', manager: 'Gestor', administrator: 'Administrador',
  dividend_policy: 'Política de proventos', net_assets: 'Patrimônio', category: 'Categoria', underlying_ticker: 'Ativo subjacente',
  underlying_company: 'Empresa subjacente', origin_market: 'Mercado de origem', origin_currency: 'Moeda de origem', depositary_bank: 'Banco depositário',
  ratio: 'Proporção do BDR', coin: 'Criptoativo', coin_name: 'Nome', price_usd: 'Preço (USD)', price_brl: 'Preço (BRL)',
  change_24h_pct: 'Variação 24h', volume_24h: 'Volume 24h', market_cap_brl: 'Valor de mercado (BRL)', market_cap_rank: 'Posição por valor de mercado',
  day_low: 'Mínima do dia', day_high: 'Máxima do dia', currency_rate_usd: 'Câmbio USD', bond_type: 'Tipo de título', name: 'Nome',
  indexer: 'Indexador', coupon_type: 'Cupom', maturity_date: 'Vencimento', duration_days: 'Prazo (dias)', buy_rate: 'Taxa de compra',
  sell_rate: 'Taxa de venda', buy_price: 'Preço de compra', sell_price: 'Preço de venda', base_price: 'Preço base', country: 'País', currency: 'Moeda',
  exchange: 'Bolsa', weburl: 'Site', market_cap_usd: 'Valor de mercado (USD)', consensus: 'Consenso', strong_buy: 'Compra forte', buy: 'Compra',
  hold: 'Manter', sell: 'Venda', strong_sell: 'Venda forte', total_paid_12m: 'Total pago', payments_count_12m: 'Pagamentos',
  last_payment_date: 'Último pagamento', frequency: 'Frequência', dy_12m: 'DY (12 meses)',
}

export function formatValue(value: unknown): string {
  if (value === null || value === undefined || value === '') return 'Indisponível'
  if (typeof value === 'boolean') return value ? 'Sim' : 'Não'
  if (typeof value === 'number') return new Intl.NumberFormat('pt-BR', { maximumSignificantDigits: 8 }).format(value)
  if (Array.isArray(value)) return value.length ? `${value.length} registros` : 'Sem registros'
  if (typeof value === 'object') return Object.entries(value as Record<string, unknown>).map(([key, item]) => `${labels[key] ?? key}: ${formatValue(item)}`).join(' · ')
  return String(value)
}

function formatMoney(value: number | null, currency: string): string {
  if (value == null) return 'Indisponível'
  try {
    return new Intl.NumberFormat('pt-BR', { style: 'currency', currency, maximumFractionDigits: 4 }).format(value)
  } catch {
    return `${formatValue(value)} ${currency}`
  }
}

function formatProviderBadge(mode?: string, isDeterministic?: boolean): string {
  if (!mode || isDeterministic || mode === 'deterministic-audit-engine') {
    return 'Motor Determinístico'
  }
  const clean = mode.replace(/^llm:/, '')
  return `IA · ${clean}`
}

function useSafeSearchParams() {
  try {
    return useSearchParams()
  } catch {
    return [new URLSearchParams(), () => {}] as const
  }
}

export default function AssetComparisonPage() {
  const [searchParams] = useSafeSearchParams()
  const initialTickersParam = searchParams.get('tickers') || searchParams.get('add') || ''
  const initializedParamRef = useRef<string | null>(null)

  const [search, setSearch] = useState('')
  const [assetTypeFilter, setAssetTypeFilter] = useState('')
  const [selected, setSelected] = useState<CatalogAsset[]>([])
  const [activeTab, setActiveTab] = useState<'table' | 'ai'>('table')
  const normalizedSearch = search.trim()

  // Carregar tickers iniciais da URL apenas na inicialização do parâmetro, sem reinserir ao remover
  useEffect(() => {
    if (initialTickersParam && initializedParamRef.current !== initialTickersParam) {
      initializedParamRef.current = initialTickersParam
      const tokens = initialTickersParam.split(',').map(t => t.trim().toUpperCase()).filter(Boolean)
      tokens.slice(0, 6).forEach(token => {
        api.get('/assets/search', { params: { q: token, limit: 3 } })
          .then(res => {
            const match = (res.data as CatalogAsset[]).find(a => a.ticker.toUpperCase() === token) || res.data[0]
            if (match) {
              setSelected(current => {
                if (current.some(item => item.id === match.id) || current.length >= 6) return current
                return [...current, match]
              })
            }
          })
          .catch(() => {})
      })
    }
  }, [initialTickersParam])

  const { data: matches = [], isFetching } = useQuery<CatalogAsset[]>({
    queryKey: ['asset-comparison-search', normalizedSearch, assetTypeFilter],
    queryFn: () => api.get('/assets/search', { params: { q: normalizedSearch, limit: 12, ...(assetTypeFilter ? { asset_type: assetTypeFilter } : {}) } }).then(response => response.data),
    enabled: normalizedSearch.length >= 2,
    staleTime: 60_000,
  })
  const selectedIds = selected.map(asset => asset.id)
  const { data: comparison = [], isFetching: loadingComparison, error } = useQuery<ComparisonAsset[]>({
    queryKey: ['asset-comparison', selectedIds],
    queryFn: () => api.post('/assets/comparison', { asset_ids: selectedIds }).then(response => response.data),
    enabled: selectedIds.length >= 2,
    staleTime: 60_000,
  })
  const {
    data: aiComparison,
    isFetching: loadingAiComparison,
    error: aiComparisonError,
    refetch: refetchAiComparison,
  } = useQuery<ComparisonAiResponse>({
    queryKey: ['asset-comparison-ai', selectedIds],
    queryFn: () => api.post('/assets/comparison/ai-analysis', { asset_ids: selectedIds }).then(response => response.data),
    enabled: selectedIds.length >= 2 && activeTab === 'ai',
    staleTime: 60_000,
    retry: false,
  })
  const comparisonById = useMemo(() => new Map(comparison.map(asset => [asset.id, asset])), [comparison])

  function addAsset(asset: CatalogAsset) {
    if (selected.length >= 6 || selected.some(item => item.id === asset.id)) return
    setSelected(current => [...current, asset])
    setSearch('')
  }

  return (
    <div className="page-container space-y-5">
      <header>
        <p className="mb-1 text-xs font-semibold uppercase tracking-[0.16em]" style={{ color: 'var(--color-primary)' }}>Ferramentas · Comparação</p>
        <h1 className="page-title">Comparar ativos</h1>
        <p className="mt-1 text-sm" style={{ color: 'var(--color-text-muted)' }}>
          Pesquise no catálogo, compare fundamentos lado a lado na tabela e gere uma análise comparativa por IA com preços persistidos e relatórios CVM/B3.
        </p>
      </header>

      <section className="card p-4 sm:p-5" aria-label="Selecionar ativos">
        <label htmlFor="asset-comparison-search" className="mb-2 block text-sm font-medium">Adicionar ativo ({selected.length}/6)</label>
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center max-w-2xl">
          <select
            aria-label="Filtrar por classe"
            className="input sm:w-48"
            value={assetTypeFilter}
            onChange={event => setAssetTypeFilter(event.target.value)}
          >
            <option value="">Todas as classes</option>
            <option value="ACAO">Ações B3</option>
            <option value="FII">FIIs</option>
            <option value="ETF_NACIONAL">ETFs Brasil</option>
            <option value="BDR">BDRs</option>
            <option value="STOCK">Stocks (EUA)</option>
            <option value="ETF_INTERNACIONAL">ETFs Internacionais</option>
            <option value="CRIPTO">Criptomoedas</option>
            <option value="TESOURO_DIRETO">Tesouro Direto</option>
          </select>
          <div className="relative flex-1">
            <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2" style={{ color: 'var(--color-text-faint)' }} />
            <input id="asset-comparison-search" className="input w-full pl-9" value={search} onChange={event => setSearch(event.target.value)} placeholder="Busque por ticker ou nome" autoComplete="off" />
          </div>
        </div>
        {normalizedSearch.length >= 2 && (
          <div className="mt-2 max-w-xl overflow-hidden rounded-lg border shadow-lg" style={{ borderColor: 'var(--color-border)', background: 'var(--color-surface)' }}>
            {isFetching ? <p className="p-3 text-sm" style={{ color: 'var(--color-text-muted)' }}>Buscando no catálogo…</p> : matches.filter(asset => !selectedIds.includes(asset.id)).map(asset => (
              <button
                key={asset.id}
                type="button"
                onClick={() => addAsset(asset)}
                disabled={selected.length >= 6}
                className="flex w-full items-center gap-2 border-b p-3 text-left text-sm last:border-0 transition-colors hover:bg-[var(--color-surface-offset)]"
                style={{ borderColor: 'var(--color-border)' }}
              >
                <Plus size={15} /><span className="font-semibold">{asset.ticker}</span><span>{asset.name}</span><span className="ml-auto text-xs" style={{ color: 'var(--color-text-muted)' }}>{asset.asset_type}</span>
              </button>
            ))}
            {!isFetching && matches.filter(asset => !selectedIds.includes(asset.id)).length === 0 && <p className="p-3 text-sm" style={{ color: 'var(--color-text-muted)' }}>Nenhum ativo disponível no catálogo.</p>}
          </div>
        )}
        {selected.length > 0 && <div className="mt-4 flex flex-wrap gap-2">{selected.map(asset => (
          <span key={asset.id} className="inline-flex items-center gap-2 rounded-full border px-3 py-1.5 text-sm" style={{ borderColor: 'var(--color-border)', background: 'var(--color-surface-2)' }}>
            <strong>{asset.ticker}</strong><span style={{ color: 'var(--color-text-muted)' }}>{asset.name}</span>
            <button type="button" aria-label={`Remover ${asset.ticker}`} onClick={() => setSelected(current => current.filter(item => item.id !== asset.id))}><X size={14} /></button>
          </span>
        ))}</div>}
      </section>

      {selected.length < 2 ? (
        <p className="text-sm" style={{ color: 'var(--color-text-muted)' }}>Selecione pelo menos dois ativos para iniciar a comparação.</p>
      ) : (
        <div className="space-y-4">
          {/* Abas de visualização: Tabela Comparativa vs Análise Comparativa por IA */}
          <div
            role="tablist"
            aria-label="Modos de comparação"
            className="inline-flex flex-wrap gap-1.5 rounded-xl border p-1"
            style={{ borderColor: 'var(--color-border)', background: 'var(--color-surface-2)' }}
          >
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'table'}
              onClick={() => setActiveTab('table')}
              className="inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-semibold transition-all"
              style={{
                background: activeTab === 'table' ? 'var(--color-surface)' : 'transparent',
                color: activeTab === 'table' ? 'var(--color-text)' : 'var(--color-text-muted)',
                boxShadow: activeTab === 'table' ? '0 1px 2px rgba(0,0,0,0.08)' : 'none',
              }}
            >
              <Table2 size={14} />
              Tabela Comparativa
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'ai'}
              onClick={() => setActiveTab('ai')}
              className="inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-semibold transition-all"
              style={{
                background: activeTab === 'ai' ? 'var(--color-primary)' : 'transparent',
                color: activeTab === 'ai' ? '#fff' : 'var(--color-text-muted)',
              }}
            >
              <Sparkles size={14} />
              Análise Comparativa por IA
            </button>
          </div>

          {activeTab === 'table' ? (
            <section className="card overflow-hidden" aria-label="Matriz de comparação">
              {loadingComparison && <p className="p-4 text-sm" style={{ color: 'var(--color-text-muted)' }}>Carregando dados disponíveis…</p>}
              {error && <p role="alert" className="p-4 text-sm text-red-500">Não foi possível carregar a comparação. Tente novamente.</p>}
              {!loadingComparison && (
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[640px] border-collapse text-sm">
                    <thead>
                      <tr>
                        <th className="sticky left-0 p-3 text-left" style={{ background: 'var(--color-surface-2)' }}>Dado</th>
                        {selected.map(asset => (
                          <th key={asset.id} className="min-w-44 p-3 text-left" style={{ background: 'var(--color-surface-2)' }}>
                            <div className="flex items-center justify-between gap-1.5">
                              <span className="font-bold">{asset.ticker}</span>
                              <Link
                                to={`/carteira/ferramentas/analise-ativos?ticker=${encodeURIComponent(asset.ticker)}`}
                                className="inline-flex items-center gap-1 text-[11px] font-semibold underline hover:no-underline"
                                style={{ color: 'var(--color-primary)' }}
                                title={`Ver análise completa de ${asset.ticker}`}
                              >
                                Análise <ArrowRight size={11} />
                              </Link>
                            </div>
                            <span className="block text-xs font-normal" style={{ color: 'var(--color-text-muted)' }}>{asset.name}</span>
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      <tr className="border-t" style={{ borderColor: 'var(--color-border)' }}>
                        <th className="sticky left-0 p-3 text-left" style={{ background: 'var(--color-surface)' }}>Classe / moeda</th>
                        {selected.map(asset => <td key={asset.id} className="p-3">{asset.asset_type} · {asset.currency ?? '—'}</td>)}
                      </tr>
                      <tr className="border-t" style={{ borderColor: 'var(--color-border)' }}>
                        <th className="sticky left-0 p-3 text-left" style={{ background: 'var(--color-surface)' }}>Último preço</th>
                        {selected.map(asset => {
                          const data = comparisonById.get(asset.id)
                          return (
                            <td key={asset.id} className="p-3">
                              {data?.last_price == null ? 'Indisponível' : `${formatValue(data.last_price)} ${data.currency}`}
                              <span className="block text-xs" style={{ color: 'var(--color-text-muted)' }}>
                                {data?.last_price_updated_at ? new Date(data.last_price_updated_at).toLocaleString('pt-BR') : 'Data indisponível'}
                              </span>
                            </td>
                          )
                        })}
                      </tr>
                      <tr className="border-t" style={{ borderColor: 'var(--color-border)' }}>
                        <th className="sticky left-0 p-3 text-left" style={{ background: 'var(--color-surface)' }}>Cobertura</th>
                        {selected.map(asset => <td key={asset.id} className="p-3">{formatValue(comparisonById.get(asset.id)?.enrichment.coverage_status)}</td>)}
                      </tr>
                      <tr className="border-t" style={{ borderColor: 'var(--color-border)' }}>
                        <th className="sticky left-0 p-3 text-left" style={{ background: 'var(--color-surface)' }}>Capacidades disponíveis</th>
                        {selected.map(asset => <td key={asset.id} className="p-3">{formatValue(comparisonById.get(asset.id)?.enrichment.capabilities)}</td>)}
                      </tr>
                      <tr className="border-t" style={{ borderColor: 'var(--color-border)' }}>
                        <th className="sticky left-0 p-3 text-left" style={{ background: 'var(--color-surface)' }}>Histórico de proventos em cache</th>
                        {selected.map(asset => {
                          const history = comparisonById.get(asset.id)?.enrichment.dividend_history
                          return (
                            <td key={asset.id} className="p-3">
                              {Array.isArray(history) && history.length ? (
                                <details>
                                  <summary className="cursor-pointer">{history.length} registros</summary>
                                  <pre className="mt-2 max-w-xs overflow-auto whitespace-pre-wrap text-xs">{JSON.stringify(history, null, 2)}</pre>
                                </details>
                              ) : 'Sem registros disponíveis'}
                            </td>
                          )
                        })}
                      </tr>
                    </tbody>
                    {sections.map(section => {
                      const rows = new Set<string>()
                      selected.forEach(asset => {
                        const value = comparisonById.get(asset.id)?.enrichment[section.key]
                        if (value && typeof value === 'object' && !Array.isArray(value)) Object.keys(value).forEach(key => rows.add(key))
                      })
                      if (!rows.size) return null
                      return (
                        <tbody key={section.key}>
                          <tr>
                            <th colSpan={selected.length + 1} className="p-3 text-left font-semibold" style={{ background: 'var(--color-surface-2)' }}>{section.title}</th>
                          </tr>
                          {[...rows].map(key => (
                            <tr key={key} className="border-t" style={{ borderColor: 'var(--color-border)' }}>
                              <th className="sticky left-0 p-3 text-left font-medium" style={{ background: 'var(--color-surface)' }}>{labels[key] ?? key}</th>
                              {selected.map(asset => {
                                const record = comparisonById.get(asset.id)?.enrichment[section.key] as Record<string, unknown> | null | undefined
                                return <td key={asset.id} className="p-3">{formatValue(record?.[key])}</td>
                              })}
                            </tr>
                          ))}
                        </tbody>
                      )
                    })}
                  </table>
                </div>
              )}
              <p className="border-t p-3 text-xs" style={{ color: 'var(--color-text-muted)', borderColor: 'var(--color-border)' }}>
                Campos indisponíveis não possuem valor armazenado no cache. Os indicadores exibidos são informativos e podem ter datas de referência diferentes.
              </p>
            </section>
          ) : (
            <section className="space-y-4" aria-label="Análise comparativa por IA">
              {loadingAiComparison && (
                <div className="card p-8 flex flex-col items-center justify-center gap-3 text-center">
                  <Loader2 size={24} className="animate-spin" style={{ color: 'var(--color-primary)' }} />
                  <div>
                    <p className="text-sm font-semibold">Gerando análise comparativa por IA…</p>
                    <p className="text-xs mt-1" style={{ color: 'var(--color-text-muted)' }}>
                      Cruzando cotações persistidas, múltiplos fundamentalistas, proventos e relatórios CVM/B3 em cache.
                    </p>
                  </div>
                </div>
              )}

              {aiComparisonError && !loadingAiComparison && (
                <div role="alert" className="card p-5 flex items-center justify-between gap-3 flex-wrap">
                  <p className="text-sm text-red-500">Não foi possível gerar a análise comparativa por IA no momento.</p>
                  <button type="button" onClick={() => refetchAiComparison()} className="btn btn-secondary text-xs py-1.5 px-3">
                    Tentar novamente
                  </button>
                </div>
              )}

              {aiComparison && !loadingAiComparison && (
                <>
                  {/* Síntese Executiva */}
                  <div className="card p-5 sm:p-6 space-y-4">
                    <div className="flex flex-wrap items-start justify-between gap-3 border-b pb-4" style={{ borderColor: 'var(--color-border)' }}>
                      <div className="flex items-center gap-3">
                        <div
                          className="flex h-10 w-10 items-center justify-center rounded-xl shrink-0"
                          style={{
                            background: 'oklch(from var(--color-primary) l c h / 0.14)',
                            color: 'var(--color-primary)',
                          }}
                        >
                          <Sparkles size={20} />
                        </div>
                        <div>
                          <div className="flex flex-wrap items-center gap-2">
                            <h2 className="text-lg font-bold">Diagnóstico Comparativo por IA</h2>
                            <span
                              className="rounded-full px-2.5 py-0.5 text-[11px] font-semibold"
                              style={{
                                background: aiComparison.is_deterministic
                                  ? 'var(--color-surface-2)'
                                  : 'oklch(from var(--color-primary) l c h / 0.15)',
                                color: aiComparison.is_deterministic
                                  ? 'var(--color-text-muted)'
                                  : 'var(--color-primary)',
                              }}
                            >
                              {formatProviderBadge(aiComparison.provider_mode, aiComparison.is_deterministic)}
                            </span>
                          </div>
                          <p className="text-xs mt-0.5" style={{ color: 'var(--color-text-muted)' }}>
                            Comparação direta de {aiComparison.compared_count} ativos com cotações reais do banco e fundamentos em cache.
                          </p>
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => refetchAiComparison()}
                        className="btn btn-secondary text-xs py-1.5 px-3 inline-flex items-center gap-1.5"
                      >
                        <RefreshCw size={13} /> Reanalisar
                      </button>
                    </div>

                    <p className="text-sm leading-relaxed" style={{ color: 'var(--color-text)' }}>
                      {aiComparison.executive_summary}
                    </p>

                    {/* Destaques por Critério */}
                    {aiComparison.highlights.length > 0 && (
                      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
                        {aiComparison.highlights.map(h => (
                          <div
                            key={h.criterion}
                            className="rounded-xl border p-3.5 space-y-1"
                            style={{ borderColor: 'var(--color-border)', background: 'var(--color-surface-offset)' }}
                          >
                            <div className="flex items-center gap-1.5 text-[11px] font-semibold" style={{ color: 'var(--color-primary)' }}>
                              <Award size={13} />
                              <span>{h.label}</span>
                            </div>
                            <div className="flex items-baseline justify-between gap-2">
                              <span className="text-base font-bold">{h.winner_ticker}</span>
                              <span className="text-xs font-semibold tabular-nums" style={{ color: 'var(--color-success)' }}>
                                {h.metric_display}
                              </span>
                            </div>
                            <p className="text-[11px] leading-snug" style={{ color: 'var(--color-text-muted)' }}>
                              {h.reason}
                            </p>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Ranking Comparativo por Ativo */}
                  <div className="grid gap-4 lg:grid-cols-2">
                    {aiComparison.ranking.map(card => (
                      <article
                        key={card.id}
                        className="card p-5 space-y-3.5"
                        style={{
                          borderColor: card.rank === 1 ? 'oklch(from var(--color-primary) l c h / 0.45)' : 'var(--color-border)',
                        }}
                      >
                        <div className="flex items-start justify-between gap-3">
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-2">
                              <span
                                className="inline-flex h-6 w-6 items-center justify-center rounded-full text-xs font-bold"
                                style={{
                                  background: card.rank === 1 ? 'var(--color-primary)' : 'var(--color-surface-2)',
                                  color: card.rank === 1 ? '#fff' : 'var(--color-text)',
                                }}
                              >
                                #{card.rank}
                              </span>
                              <h3 className="text-base font-bold">{card.ticker}</h3>
                              <span className="text-[11px] rounded-full px-2 py-0.5" style={{ background: 'var(--color-surface-2)', color: 'var(--color-text-muted)' }}>
                                {card.asset_type}
                              </span>
                              {card.reports_count > 0 && (
                                <span
                                  className="inline-flex items-center gap-1 text-[10px] rounded-full px-2 py-0.5 font-medium"
                                  style={{ background: 'oklch(from var(--color-primary) l c h / 0.12)', color: 'var(--color-primary)' }}
                                >
                                  <FileText size={10} /> {card.reports_count} rel.
                                </span>
                              )}
                            </div>
                            <p className="text-xs mt-1 truncate" style={{ color: 'var(--color-text-muted)' }}>{card.name}</p>
                          </div>

                          <div className="text-right shrink-0">
                            <span className="text-lg font-bold tabular-nums" style={{ color: 'var(--color-primary)' }}>
                              {card.score}/100
                            </span>
                            <span className="block text-xs font-semibold tabular-nums">
                              {formatMoney(card.last_price, card.currency)}
                            </span>
                          </div>
                        </div>

                        {/* Strip de Múltiplos */}
                        <div className="grid grid-cols-3 sm:grid-cols-5 gap-2 text-center text-xs">
                          <div className="rounded-lg p-2" style={{ background: 'var(--color-surface-2)' }}>
                            <span className="block text-[10px]" style={{ color: 'var(--color-text-muted)' }}>DY 12m</span>
                            <strong className="tabular-nums">{card.metrics.dy_pct != null ? `${card.metrics.dy_pct.toFixed(1)}%` : '—'}</strong>
                          </div>
                          <div className="rounded-lg p-2" style={{ background: 'var(--color-surface-2)' }}>
                            <span className="block text-[10px]" style={{ color: 'var(--color-text-muted)' }}>P/L</span>
                            <strong className="tabular-nums">{card.metrics.pe != null ? `${card.metrics.pe.toFixed(1)}x` : '—'}</strong>
                          </div>
                          <div className="rounded-lg p-2" style={{ background: 'var(--color-surface-2)' }}>
                            <span className="block text-[10px]" style={{ color: 'var(--color-text-muted)' }}>P/VP</span>
                            <strong className="tabular-nums">{card.metrics.pvp != null ? `${card.metrics.pvp.toFixed(2)}x` : '—'}</strong>
                          </div>
                          <div className="rounded-lg p-2" style={{ background: 'var(--color-surface-2)' }}>
                            <span className="block text-[10px]" style={{ color: 'var(--color-text-muted)' }}>
                              {card.asset_type === 'FII' ? 'Vacância' : 'ROE'}
                            </span>
                            <strong className="tabular-nums">
                              {card.asset_type === 'FII'
                                ? (card.metrics.vacancy_pct != null ? `${card.metrics.vacancy_pct.toFixed(1)}%` : '—')
                                : (card.metrics.roe_pct != null ? `${card.metrics.roe_pct.toFixed(1)}%` : '—')}
                            </strong>
                          </div>
                          <div className="rounded-lg p-2" style={{ background: 'var(--color-surface-2)' }}>
                            <span className="block text-[10px]" style={{ color: 'var(--color-text-muted)' }}>Ret. 12m</span>
                            <strong className="tabular-nums">
                              {card.metrics.return_1y_pct != null ? `${card.metrics.return_1y_pct > 0 ? '+' : ''}${card.metrics.return_1y_pct.toFixed(1)}%` : '—'}
                            </strong>
                          </div>
                        </div>

                        <p className="text-xs leading-relaxed" style={{ color: 'var(--color-text)' }}>
                          {card.summary}
                        </p>

                        <div className="grid gap-3 sm:grid-cols-2 text-xs">
                          <div className="rounded-lg border p-3 space-y-1.5" style={{ borderColor: 'var(--color-border)', background: 'var(--color-surface-offset)' }}>
                            <span className="flex items-center gap-1 font-semibold" style={{ color: 'var(--color-success)' }}>
                              <CheckCircle2 size={13} /> Pontos Fortes
                            </span>
                            <ul className="space-y-1">
                              {card.pros.slice(0, 3).map((item, idx) => (
                                <li key={idx}>• {item}</li>
                              ))}
                            </ul>
                          </div>
                          <div className="rounded-lg border p-3 space-y-1.5" style={{ borderColor: 'var(--color-border)', background: 'var(--color-surface-offset)' }}>
                            <span className="flex items-center gap-1 font-semibold" style={{ color: 'var(--color-gold)' }}>
                              <AlertTriangle size={13} /> Pontos de Atenção
                            </span>
                            <ul className="space-y-1">
                              {card.cons.slice(0, 3).map((item, idx) => (
                                <li key={idx}>• {item}</li>
                              ))}
                            </ul>
                          </div>
                        </div>

                        <div className="flex items-center justify-between pt-1 text-xs border-t" style={{ borderColor: 'var(--color-border)' }}>
                          <span style={{ color: 'var(--color-text-muted)' }}>{card.verdict_label}</span>
                          <Link
                            to={`/carteira/ferramentas/analise-ativos?ticker=${encodeURIComponent(card.ticker)}`}
                            className="inline-flex items-center gap-1 font-semibold hover:underline"
                            style={{ color: 'var(--color-primary)' }}
                          >
                            Ver análise completa <ArrowRight size={12} />
                          </Link>
                        </div>
                      </article>
                    ))}
                  </div>

                  {/* Diferenças, Leitura por Objetivo e Ressalvas */}
                  <div className="grid gap-4 md:grid-cols-3">
                    <div className="card p-4 space-y-2.5">
                      <div className="flex items-center gap-2 text-xs font-semibold" style={{ color: 'var(--color-primary)' }}>
                        <Scale size={14} />
                        <span>Principais Diferenças</span>
                      </div>
                      <ul className="space-y-2 text-xs leading-relaxed">
                        {aiComparison.key_differences.map((item, idx) => (
                          <li key={idx}>• {item}</li>
                        ))}
                      </ul>
                    </div>

                    <div className="card p-4 space-y-2.5">
                      <div className="flex items-center gap-2 text-xs font-semibold" style={{ color: 'var(--color-success)' }}>
                        <Compass size={14} />
                        <span>Leitura por Objetivo</span>
                      </div>
                      <ul className="space-y-2 text-xs leading-relaxed">
                        {aiComparison.scenario_guidance.map((item, idx) => (
                          <li key={idx}>• {item}</li>
                        ))}
                      </ul>
                    </div>

                    <div className="card p-4 space-y-2.5">
                      <div className="flex items-center gap-2 text-xs font-semibold" style={{ color: 'var(--color-gold)' }}>
                        <AlertTriangle size={14} />
                        <span>Ressalvas e Riscos</span>
                      </div>
                      {aiComparison.risk_warnings.length > 0 ? (
                        <ul className="space-y-2 text-xs leading-relaxed">
                          {aiComparison.risk_warnings.map((item, idx) => (
                            <li key={idx}>• {item}</li>
                          ))}
                        </ul>
                      ) : (
                        <p className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                          Ativos da mesma classe e moeda, com cobertura comparável no cache.
                        </p>
                      )}
                    </div>
                  </div>

                  <p className="text-xs px-1" style={{ color: 'var(--color-text-muted)' }}>
                    {aiComparison.disclaimer}
                  </p>
                </>
              )}
            </section>
          )}
        </div>
      )}
    </div>
  )
}
