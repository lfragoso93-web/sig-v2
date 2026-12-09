import { useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import {
  ArrowLeft,
  ArrowRight,
  Building2,
  Calendar,
  Moon,
  Search,
  Sun,
  TrendingDown,
  TrendingUp,
} from 'lucide-react'
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import api from '@/services/api'
import LogoSGI from '@/components/ui/LogoSGI'
import AssetLogo from '@/components/ui/AssetLogo'
import { useTheme } from '@/contexts/ThemeContext'
import { useAuthStore } from '@/store/authStore'

interface PublicAssetSearchItem {
  id: number
  ticker: string
  name: string
  asset_type: string
  sector: string | null
  currency: string
}

interface PublicAssetOverview {
  asset: PublicAssetSearchItem
  quote: {
    price: number | null
    date: string | null
    change_1y_pct: number | null
    change_30d_pct?: number | null
    min_52w?: number | null
    max_52w?: number | null
    dy_12m_est?: number | null
  }
  fundamentals: Record<string, string | number | boolean>
  price_history: { date: string; close: number }[]
  dividends: {
    ex_date: string | null
    payment_date: string | null
    amount_per_share: number | null
    dividend_type: string
  }[]
  corporate_events: {
    event_type: string
    effective_date: string | null
    quantity_factor: number | null
    description: string | null
  }[]
}

const ASSET_CLASS_FILTERS = [
  { key: '', label: 'Todos' },
  { key: 'ACAO', label: 'Ações' },
  { key: 'FII', label: 'FIIs' },
  { key: 'ETF_NACIONAL', label: 'ETFs BR' },
  { key: 'BDR', label: 'BDRs' },
  { key: 'STOCK', label: 'Stocks EUA' },
  { key: 'ETF_INTERNACIONAL', label: 'ETFs EUA' },
  { key: 'CRIPTO', label: 'Cripto' },
  { key: 'TESOURO_DIRETO', label: 'Tesouro' },
]

const POPULAR_TICKERS = ['PETR4', 'VALE3', 'ITUB4', 'MXRF11', 'HGLG11', 'BOVA11', 'IVVB11', 'AAPL']

const FUNDAMENTAL_LABELS: Record<string, { label: string; kind: 'pct' | 'num' | 'money' | 'int' | 'text' }> = {
  pe: { label: 'P/L', kind: 'num' },
  pe_ratio: { label: 'P/L', kind: 'num' },
  p_l: { label: 'P/L', kind: 'num' },
  pb: { label: 'P/VP', kind: 'num' },
  pvp: { label: 'P/VP', kind: 'num' },
  pb_ratio: { label: 'P/VP', kind: 'num' },
  p_vp: { label: 'P/VP', kind: 'num' },
  dividend_yield: { label: 'Dividend Yield (12m)', kind: 'pct' },
  dividend_yield_1m: { label: 'DY (último mês)', kind: 'pct' },
  dy_12m: { label: 'DY (12m)', kind: 'pct' },
  total_paid_12m: { label: 'Proventos pagos (12m)', kind: 'money' },
  payments_count_12m: { label: 'Pagamentos (12m)', kind: 'int' },
  last_payment_date: { label: 'Último pagamento', kind: 'text' },
  frequency: { label: 'Frequência', kind: 'text' },
  roe: { label: 'ROE', kind: 'pct' },
  roa: { label: 'ROA', kind: 'pct' },
  roic: { label: 'ROIC', kind: 'pct' },
  net_margin: { label: 'Margem Líquida', kind: 'pct' },
  operating_margin: { label: 'Margem Operacional', kind: 'pct' },
  gross_margin: { label: 'Margem Bruta', kind: 'pct' },
  ebitda_margin: { label: 'Margem EBITDA', kind: 'pct' },
  net_debt_to_ebitda: { label: 'Dív. Líq. / EBITDA', kind: 'num' },
  enterprise_to_ebitda: { label: 'EV / EBITDA', kind: 'num' },
  ev_ebitda: { label: 'EV / EBITDA', kind: 'num' },
  eps: { label: 'LPA', kind: 'money' },
  lpa: { label: 'LPA', kind: 'money' },
  book_value: { label: 'VPA', kind: 'money' },
  vpa: { label: 'VPA', kind: 'money' },
  nav_per_share: { label: 'Valor Patrimonial / Cota', kind: 'money' },
  peg_ratio: { label: 'PEG Ratio', kind: 'num' },
  beta: { label: 'Beta', kind: 'num' },
  market_cap: { label: 'Valor de Mercado', kind: 'money' },
  enterprise_value: { label: 'Enterprise Value', kind: 'money' },
  net_revenue: { label: 'Receita Líquida', kind: 'money' },
  net_income: { label: 'Lucro Líquido', kind: 'money' },
  ebitda: { label: 'EBITDA', kind: 'money' },
  net_debt: { label: 'Dívida Líquida', kind: 'money' },
  total_debt: { label: 'Dívida Bruta', kind: 'money' },
  free_cash_flow: { label: 'Fluxo de Caixa Livre', kind: 'money' },
  vacancy_rate: { label: 'Vacância', kind: 'pct' },
  physical_vacancy: { label: 'Vacância Física', kind: 'pct' },
  financial_vacancy: { label: 'Vacância Financeira', kind: 'pct' },
  last_dividend: { label: 'Último Provento', kind: 'money' },
  patrimonio_liquido: { label: 'Patrimônio Líquido', kind: 'money' },
  net_worth: { label: 'Patrimônio Líquido', kind: 'money' },
  share_holders: { label: 'Cotistas', kind: 'int' },
  shares_outstanding: { label: 'Cotas Emitidas', kind: 'int' },
  properties_count: { label: 'Imóveis', kind: 'int' },
  total_area_m2: { label: 'Área Bruta Locável (m²)', kind: 'int' },
  employees: { label: 'Funcionários', kind: 'int' },
  sector: { label: 'Setor', kind: 'text' },
  industry: { label: 'Indústria', kind: 'text' },
  segment: { label: 'Segmento', kind: 'text' },
  segment_type: { label: 'Tipo de Fundo', kind: 'text' },
  management_type: { label: 'Gestão', kind: 'text' },
  administrator: { label: 'Administrador', kind: 'text' },
  administrator_name: { label: 'Administrador', kind: 'text' },
  manager: { label: 'Gestor', kind: 'text' },
  cnpj: { label: 'CNPJ', kind: 'text' },
  expense_ratio: { label: 'Taxa de Adm.', kind: 'pct' },
  indexer: { label: 'Indexador', kind: 'text' },
  maturity_date: { label: 'Vencimento', kind: 'text' },
}

const SKIP_GRID_KEYS = new Set(['description', 'website', 'administrator_cnpj'])

function formatCurrency(val: number | null | undefined, currency = 'BRL') {
  if (val === null || val === undefined || Number.isNaN(val)) return '—'
  return new Intl.NumberFormat('pt-BR', {
    style: 'currency',
    currency: currency === 'USD' ? 'USD' : 'BRL',
    maximumFractionDigits: Math.abs(val) >= 1_000_000 ? 0 : 2,
  }).format(val)
}

function formatDateBr(iso: string | null | undefined) {
  if (!iso) return '—'
  const parts = iso.slice(0, 10).split('-')
  if (parts.length !== 3) return iso
  return `${parts[2]}/${parts[1]}/${parts[0]}`
}

function formatFundamental(key: string, value: string | number | boolean, currency: string) {
  if (typeof value === 'boolean') return value ? 'Sim' : 'Não'
  const meta = FUNDAMENTAL_LABELS[key]
  if (!meta) {
    if (typeof value === 'number') return value.toLocaleString('pt-BR', { maximumFractionDigits: 2 })
    return String(value)
  }
  if (meta.kind === 'text' || typeof value === 'string') {
    if (key === 'last_payment_date') return formatDateBr(String(value))
    return String(value)
  }
  if (meta.kind === 'int') {
    return Math.round(value).toLocaleString('pt-BR')
  }
  if (meta.kind === 'pct') {
    return `${value.toFixed(2).replace('.', ',')}%`
  }
  if (meta.kind === 'money') {
    if (Math.abs(value) >= 1_000_000_000) {
      return `${currency === 'USD' ? 'US$' : 'R$'} ${(value / 1_000_000_000).toFixed(2).replace('.', ',')} bi`
    }
    if (Math.abs(value) >= 1_000_000) {
      return `${currency === 'USD' ? 'US$' : 'R$'} ${(value / 1_000_000).toFixed(1).replace('.', ',')} mi`
    }
    return formatCurrency(value, currency)
  }
  return value.toFixed(2).replace('.', ',')
}

export default function PublicAssetsPage() {
  const { ticker } = useParams<{ ticker?: string }>()
  const navigate = useNavigate()
  const { theme, toggleTheme } = useTheme()
  const token = useAuthStore((s) => s.token)

  const [query, setQuery] = useState('')
  const [assetType, setAssetType] = useState('')
  const [range, setRange] = useState<'30D' | '90D' | '1A'>('1A')

  const { data: searchResults = [], isFetching: isSearching } = useQuery<PublicAssetSearchItem[]>({
    queryKey: ['public-assets-search', query, assetType],
    queryFn: () =>
      api
        .get<PublicAssetSearchItem[]>('/public/assets/search', {
          params: { q: query, asset_type: assetType || undefined, limit: 24 },
        })
        .then((r) => r.data),
    enabled: !ticker,
    staleTime: 60_000,
  })

  const {
    data: detail,
    isLoading: isLoadingDetail,
    isError: isDetailError,
  } = useQuery<PublicAssetOverview>({
    queryKey: ['public-asset-overview', ticker?.toUpperCase()],
    queryFn: () =>
      api
        .get<PublicAssetOverview>(`/public/assets/${encodeURIComponent(ticker!.toUpperCase())}`)
        .then((r) => r.data),
    enabled: Boolean(ticker),
    staleTime: 120_000,
    retry: false,
  })

  const filteredHistory = useMemo(() => {
    const history = detail?.price_history ?? []
    if (!history.length) return []
    const sliceCount = range === '30D' ? 22 : range === '90D' ? 66 : history.length
    return history.slice(-sliceCount)
  }, [detail?.price_history, range])

  const dividendChartData = useMemo(() => {
    return [...(detail?.dividends ?? [])]
      .reverse()
      .filter((d) => d.amount_per_share !== null)
      .map((d) => ({
        date: formatDateBr(d.payment_date || d.ex_date),
        amount: d.amount_per_share ?? 0,
      }))
  }, [detail?.dividends])

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    const clean = query.trim().toUpperCase()
    if (!clean) return
    const exact = searchResults.find((item) => item.ticker.toUpperCase() === clean)
    if (exact) {
      navigate(`/ativos/${exact.ticker}`)
    } else if (searchResults.length === 1) {
      navigate(`/ativos/${searchResults[0].ticker}`)
    } else if (/^[A-Z0-9]{4,10}$/.test(clean)) {
      navigate(`/ativos/${clean}`)
    }
  }

  return (
    <div
      className="min-h-screen flex flex-col"
      style={{ background: 'var(--color-bg)', color: 'var(--color-text)' }}
    >
      {/* Topbar pública sóbria */}
      <header
        className="sticky top-0 z-30 border-b"
        style={{
          background: 'var(--color-surface)',
          borderColor: 'var(--color-border)',
        }}
      >
        <div className="max-w-6xl mx-auto px-4 sm:px-6 h-14 flex items-center justify-between gap-4">
          <div className="flex items-center gap-6">
            <Link to="/" className="flex items-center gap-2 shrink-0">
              <LogoSGI size={28} />
            </Link>
            <nav className="hidden sm:flex items-center gap-4 text-sm">
              <Link
                to="/ativos"
                className="font-medium transition-colors"
                style={{ color: 'var(--color-primary)' }}
              >
                Consultar Ativos
              </Link>
              <Link
                to="/"
                className="transition-colors hover:opacity-80"
                style={{ color: 'var(--color-text-muted)' }}
              >
                Sobre o SGI
              </Link>
            </nav>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={toggleTheme}
              aria-label="Alternar tema"
              className="p-2 rounded-lg border transition-colors"
              style={{
                borderColor: 'var(--color-border)',
                color: 'var(--color-text-muted)',
                background: 'var(--color-surface-2)',
              }}
            >
              {theme === 'dark' ? <Sun size={15} /> : <Moon size={15} />}
            </button>
            {token ? (
              <Link to="/carteira" className="btn btn-primary text-xs px-3 py-1.5">
                Abrir minha carteira
              </Link>
            ) : (
              <>
                <Link to="/auth/login" className="btn btn-secondary text-xs px-3 py-1.5">
                  Entrar
                </Link>
                <Link to="/auth/registro" className="btn btn-primary text-xs px-3 py-1.5">
                  Criar conta
                </Link>
              </>
            )}
          </div>
        </div>
      </header>

      <main className="flex-1 max-w-6xl w-full mx-auto px-4 sm:px-6 py-8">
        {!ticker ? (
          /* ── Modo Catálogo / Busca Pública ─────────────────────────── */
          <div className="space-y-6">
            <div className="max-w-2xl space-y-2">
              <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight">
                Consulta Pública de Ativos
              </h1>
              <p className="text-sm" style={{ color: 'var(--color-text-muted)' }}>
                Pesquise cotações históricas, indicadores básicos, proventos e eventos corporativos
                de ativos listados para fazer sua própria análise — sem necessidade de cadastro.
              </p>
            </div>

            <form onSubmit={handleSearchSubmit} className="flex flex-col sm:flex-row gap-2 max-w-2xl">
              <div className="relative flex-1">
                <Search
                  size={16}
                  className="absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none"
                  style={{ color: 'var(--color-text-muted)' }}
                />
                <input
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Digite o ticker ou nome (ex: PETR4, MXRF11, IVVB11, AAPL)..."
                  className="input w-full pl-9 pr-3 py-2.5 text-sm"
                />
              </div>
              <button type="submit" className="btn btn-primary px-5 py-2.5 text-sm shrink-0">
                Consultar
              </button>
            </form>

            {/* Filtros de classe */}
            <div className="flex flex-wrap gap-1.5">
              {ASSET_CLASS_FILTERS.map((f) => {
                const active = assetType === f.key
                return (
                  <button
                    key={f.key || 'all'}
                    type="button"
                    onClick={() => setAssetType(f.key)}
                    className="px-3 py-1.5 rounded-md text-xs font-medium border transition-colors"
                    style={{
                      background: active ? 'var(--color-primary)' : 'var(--color-surface)',
                      color: active ? '#ffffff' : 'var(--color-text-muted)',
                      borderColor: active ? 'var(--color-primary)' : 'var(--color-border)',
                    }}
                  >
                    {f.label}
                  </button>
                )
              })}
            </div>

            {/* Atalhos populares */}
            {!query && !assetType && (
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <span style={{ color: 'var(--color-text-muted)' }}>Mais buscados:</span>
                {POPULAR_TICKERS.map((tk) => (
                  <Link
                    key={tk}
                    to={`/ativos/${tk}`}
                    className="px-2.5 py-1 rounded border font-mono hover:border-[var(--color-primary)] transition-colors"
                    style={{
                      background: 'var(--color-surface)',
                      borderColor: 'var(--color-border)',
                      color: 'var(--color-text)',
                    }}
                  >
                    {tk}
                  </Link>
                ))}
              </div>
            )}

            {/* Grade de resultados */}
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
              {isSearching && searchResults.length === 0 ? (
                Array.from({ length: 6 }).map((_, idx) => (
                  <div
                    key={idx}
                    className="h-20 rounded-lg border animate-pulse"
                    style={{
                      background: 'var(--color-surface)',
                      borderColor: 'var(--color-border)',
                    }}
                  />
                ))
              ) : searchResults.length === 0 ? (
                <div
                  className="col-span-full rounded-lg border p-8 text-center text-sm"
                  style={{
                    background: 'var(--color-surface)',
                    borderColor: 'var(--color-border)',
                    color: 'var(--color-text-muted)',
                  }}
                >
                  Nenhum ativo encontrado para essa busca.
                </div>
              ) : (
                searchResults.map((item) => (
                  <Link
                    key={item.id}
                    to={`/ativos/${item.ticker}`}
                    className="rounded-lg border p-4 flex items-center justify-between gap-3 transition-colors hover:border-[var(--color-primary)]"
                    style={{
                      background: 'var(--color-surface)',
                      borderColor: 'var(--color-border)',
                    }}
                  >
                    <div className="flex items-center gap-3 min-w-0">
                      <AssetLogo ticker={item.ticker} assetType={item.asset_type} size={36} />
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="font-semibold font-mono text-sm">{item.ticker}</span>
                          <span
                            className="text-[10px] px-1.5 py-0.5 rounded font-medium"
                            style={{
                              background: 'var(--color-surface-2)',
                              color: 'var(--color-text-muted)',
                            }}
                          >
                            {item.asset_type.replace('_', ' ')}
                          </span>
                        </div>
                        <p
                          className="text-xs truncate mt-0.5"
                          style={{ color: 'var(--color-text-muted)' }}
                        >
                          {item.name}
                        </p>
                      </div>
                    </div>
                    <ArrowRight size={15} style={{ color: 'var(--color-text-muted)' }} />
                  </Link>
                ))
              )}
            </div>
          </div>
        ) : (
          /* ── Modo Detalhe Básico do Ativo (Sem IA) ─────────────────── */
          <div className="space-y-6">
            <div className="flex items-center justify-between flex-wrap gap-3">
              <Link
                to="/ativos"
                className="inline-flex items-center gap-1.5 text-xs font-medium hover:underline"
                style={{ color: 'var(--color-text-muted)' }}
              >
                <ArrowLeft size={14} /> Voltar para a busca de ativos
              </Link>
              <form
                onSubmit={(e) => {
                  e.preventDefault()
                  const tk = query.trim().toUpperCase()
                  if (tk) {
                    setQuery('')
                    navigate(`/ativos/${tk}`)
                  }
                }}
                className="flex items-center gap-2"
              >
                <input
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Ir para outro ticker..."
                  className="input text-xs py-1.5 px-3 w-44 font-mono uppercase"
                />
                <button type="submit" className="btn btn-secondary text-xs py-1.5 px-3">
                  Buscar
                </button>
              </form>
            </div>

            {isLoadingDetail ? (
              <div className="space-y-4">
                <div
                  className="h-28 rounded-lg border animate-pulse"
                  style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}
                />
                <div
                  className="h-72 rounded-lg border animate-pulse"
                  style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}
                />
              </div>
            ) : isDetailError || !detail ? (
              <div
                className="rounded-lg border p-8 text-center space-y-3"
                style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}
              >
                <p className="text-sm font-medium">
                  Não encontramos o ativo <span className="font-mono">{ticker.toUpperCase()}</span> no catálogo.
                </p>
                <Link to="/ativos" className="btn btn-primary text-xs inline-flex">
                  Explorar ativos disponíveis
                </Link>
              </div>
            ) : (
              <>
                {/* Cabeçalho do ativo */}
                <section
                  className="rounded-lg border p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4"
                  style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}
                >
                  <div className="flex items-center gap-3.5">
                    <AssetLogo
                      ticker={detail.asset.ticker}
                      assetType={detail.asset.asset_type}
                      size={46}
                    />
                    <div>
                      <div className="flex items-center gap-2 flex-wrap">
                        <h1 className="text-xl sm:text-2xl font-semibold font-mono">
                          {detail.asset.ticker}
                        </h1>
                        <span
                          className="text-[11px] px-2 py-0.5 rounded font-medium"
                          style={{
                            background: 'var(--color-surface-2)',
                            color: 'var(--color-text-muted)',
                          }}
                        >
                          {detail.asset.asset_type.replace('_', ' ')}
                        </span>
                        {detail.asset.sector && (
                          <span
                            className="text-[11px] inline-flex items-center gap-1"
                            style={{ color: 'var(--color-text-muted)' }}
                          >
                            <Building2 size={12} /> {detail.asset.sector}
                          </span>
                        )}
                      </div>
                      <p className="text-sm mt-0.5" style={{ color: 'var(--color-text-muted)' }}>
                        {detail.asset.name}
                      </p>
                    </div>
                  </div>

                  <div className="sm:text-right">
                    <div className="text-2xl font-semibold tabular-nums">
                      {formatCurrency(detail.quote.price, detail.asset.currency)}
                    </div>
                    <div className="flex sm:justify-end items-center gap-2 text-xs mt-1">
                      {detail.quote.change_1y_pct !== null && (
                        <span
                          className="inline-flex items-center gap-1 font-medium tabular-nums"
                          style={{
                            color:
                              detail.quote.change_1y_pct >= 0
                                ? 'var(--color-success)'
                                : 'var(--color-notification)',
                          }}
                        >
                          {detail.quote.change_1y_pct >= 0 ? (
                            <TrendingUp size={13} />
                          ) : (
                            <TrendingDown size={13} />
                          )}
                          {detail.quote.change_1y_pct >= 0 ? '+' : ''}
                          {detail.quote.change_1y_pct.toFixed(2).replace('.', ',')}% (1A)
                        </span>
                      )}
                      {detail.quote.date && (
                        <span style={{ color: 'var(--color-text-muted)' }}>
                          Ref. {formatDateBr(detail.quote.date)}
                        </span>
                      )}
                    </div>
                  </div>
                </section>

                {/* Faixa de resumo de mercado (52 semanas, 30D, DY 12m) */}
                {(detail.quote.min_52w !== null && detail.quote.min_52w !== undefined) && (
                  <section className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                    <div
                      className="rounded-lg border p-3.5"
                      style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}
                    >
                      <div className="text-[11px]" style={{ color: 'var(--color-text-muted)' }}>
                        Mínima 52 semanas
                      </div>
                      <div className="text-sm font-semibold tabular-nums mt-0.5">
                        {formatCurrency(detail.quote.min_52w, detail.asset.currency)}
                      </div>
                    </div>
                    <div
                      className="rounded-lg border p-3.5"
                      style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}
                    >
                      <div className="text-[11px]" style={{ color: 'var(--color-text-muted)' }}>
                        Máxima 52 semanas
                      </div>
                      <div className="text-sm font-semibold tabular-nums mt-0.5">
                        {formatCurrency(detail.quote.max_52w, detail.asset.currency)}
                      </div>
                    </div>
                    <div
                      className="rounded-lg border p-3.5"
                      style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}
                    >
                      <div className="text-[11px]" style={{ color: 'var(--color-text-muted)' }}>
                        Variação 30 dias
                      </div>
                      <div
                        className="text-sm font-semibold tabular-nums mt-0.5"
                        style={{
                          color:
                            detail.quote.change_30d_pct === null || detail.quote.change_30d_pct === undefined
                              ? 'var(--color-text)'
                              : detail.quote.change_30d_pct >= 0
                              ? 'var(--color-success)'
                              : 'var(--color-notification)',
                        }}
                      >
                        {detail.quote.change_30d_pct !== null && detail.quote.change_30d_pct !== undefined
                          ? `${detail.quote.change_30d_pct >= 0 ? '+' : ''}${detail.quote.change_30d_pct
                              .toFixed(2)
                              .replace('.', ',')}%`
                          : '—'}
                      </div>
                    </div>
                    <div
                      className="rounded-lg border p-3.5"
                      style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}
                    >
                      <div className="text-[11px]" style={{ color: 'var(--color-text-muted)' }}>
                        DY 12m (estimado)
                      </div>
                      <div className="text-sm font-semibold tabular-nums mt-0.5">
                        {detail.quote.dy_12m_est !== null && detail.quote.dy_12m_est !== undefined
                          ? `${detail.quote.dy_12m_est.toFixed(2).replace('.', ',')}%`
                          : '—'}
                      </div>
                    </div>
                  </section>
                )}

                {/* Gráfico de preço */}
                {filteredHistory.length > 1 && (
                  <section
                    className="rounded-lg border p-5 space-y-4"
                    style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}
                  >
                    <div className="flex items-center justify-between flex-wrap gap-2">
                      <h2 className="text-sm font-semibold">Histórico de Cotação</h2>
                      <div className="flex items-center gap-1">
                        {(['30D', '90D', '1A'] as const).map((r) => (
                          <button
                            key={r}
                            type="button"
                            onClick={() => setRange(r)}
                            className="px-2.5 py-1 rounded text-xs font-medium border"
                            style={{
                              background: range === r ? 'var(--color-primary)' : 'transparent',
                              color: range === r ? '#fff' : 'var(--color-text-muted)',
                              borderColor: range === r ? 'var(--color-primary)' : 'var(--color-border)',
                            }}
                          >
                            {r}
                          </button>
                        ))}
                      </div>
                    </div>

                    <div className="h-64 w-full">
                      <ResponsiveContainer width="100%" height="100%">
                        <AreaChart data={filteredHistory}>
                          <CartesianGrid strokeDasharray="3 3" stroke="var(--color-border)" opacity={0.5} />
                          <XAxis
                            dataKey="date"
                            tickFormatter={(v) => formatDateBr(v).slice(0, 5)}
                            tick={{ fontSize: 11, fill: 'var(--color-text-muted)' }}
                            minTickGap={28}
                          />
                          <YAxis
                            domain={['auto', 'auto']}
                            tick={{ fontSize: 11, fill: 'var(--color-text-muted)' }}
                            width={60}
                          />
                          <Tooltip
                            contentStyle={{
                              background: 'var(--color-surface)',
                              border: '1px solid var(--color-border)',
                              borderRadius: 8,
                              fontSize: 12,
                            }}
                            labelFormatter={(v) => formatDateBr(String(v))}
                            formatter={(val: unknown) => [
                              formatCurrency(Number(val), detail.asset.currency),
                              'Fechamento',
                            ]}
                          />
                          <Area
                            type="monotone"
                            dataKey="close"
                            stroke="var(--color-primary)"
                            strokeWidth={2}
                            fill="var(--color-primary)"
                            fillOpacity={0.12}
                          />
                        </AreaChart>
                      </ResponsiveContainer>
                    </div>
                  </section>
                )}

                {/* Indicadores fundamentalistas */}
                {Object.keys(detail.fundamentals).filter((k) => !SKIP_GRID_KEYS.has(k)).length > 0 && (
                  <section
                    className="rounded-lg border p-5 space-y-3"
                    style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}
                  >
                    <h2 className="text-sm font-semibold">Indicadores Fundamentalistas</h2>
                    <dl className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-3">
                      {Object.entries(detail.fundamentals)
                        .filter(([key]) => !SKIP_GRID_KEYS.has(key))
                        .map(([key, val]) => (
                          <div
                            key={key}
                            className="rounded-md border p-3"
                            style={{
                              background: 'var(--color-surface-2)',
                              borderColor: 'var(--color-border)',
                            }}
                          >
                            <dt className="text-[11px]" style={{ color: 'var(--color-text-muted)' }}>
                              {FUNDAMENTAL_LABELS[key]?.label ?? key}
                            </dt>
                            <dd className="text-sm font-semibold tabular-nums mt-0.5 break-words">
                              {formatFundamental(key, val, detail.asset.currency)}
                            </dd>
                          </div>
                        ))}
                    </dl>
                  </section>
                )}

                {/* Descrição / Perfil institucional */}
                {typeof detail.fundamentals.description === 'string' &&
                  detail.fundamentals.description.trim().length > 0 && (
                    <section
                      className="rounded-lg border p-5 space-y-2.5"
                      style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}
                    >
                      <h2 className="text-sm font-semibold">Sobre {detail.asset.ticker}</h2>
                      <p
                        className="text-xs sm:text-sm leading-relaxed whitespace-pre-line"
                        style={{ color: 'var(--color-text-muted)' }}
                      >
                        {detail.fundamentals.description}
                      </p>
                    </section>
                  )}

                {/* Proventos */}
                {detail.dividends.length > 0 && (
                  <section
                    className="rounded-lg border p-5 space-y-4"
                    style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}
                  >
                    <h2 className="text-sm font-semibold">Proventos Recentes</h2>
                    {dividendChartData.length > 1 && (
                      <div className="h-48 w-full">
                        <ResponsiveContainer width="100%" height="100%">
                          <BarChart data={dividendChartData}>
                            <CartesianGrid strokeDasharray="3 3" stroke="var(--color-border)" opacity={0.5} />
                            <XAxis
                              dataKey="date"
                              tick={{ fontSize: 10, fill: 'var(--color-text-muted)' }}
                              minTickGap={20}
                            />
                            <YAxis tick={{ fontSize: 11, fill: 'var(--color-text-muted)' }} width={52} />
                            <Tooltip
                              contentStyle={{
                                background: 'var(--color-surface)',
                                border: '1px solid var(--color-border)',
                                borderRadius: 8,
                                fontSize: 12,
                              }}
                              formatter={(val: unknown) => [
                                formatCurrency(Number(val), detail.asset.currency),
                                'Provento/cota',
                              ]}
                            />
                            <Bar dataKey="amount" fill="var(--color-primary)" radius={[4, 4, 0, 0]} />
                          </BarChart>
                        </ResponsiveContainer>
                      </div>
                    )}
                    <div className="table-scroll">
                      <table className="w-full text-xs">
                        <thead>
                          <tr
                            className="border-b text-left"
                            style={{ borderColor: 'var(--color-border)', color: 'var(--color-text-muted)' }}
                          >
                            <th className="py-2 pr-3 font-medium">Data Com</th>
                            <th className="py-2 pr-3 font-medium">Pagamento</th>
                            <th className="py-2 pr-3 font-medium">Tipo</th>
                            <th className="py-2 text-right font-medium">Valor</th>
                          </tr>
                        </thead>
                        <tbody>
                          {detail.dividends.slice(0, 12).map((d, i) => (
                            <tr
                              key={i}
                              className="border-b last:border-b-0"
                              style={{ borderColor: 'var(--color-border)' }}
                            >
                              <td className="py-2 pr-3 tabular-nums">{formatDateBr(d.ex_date)}</td>
                              <td className="py-2 pr-3 tabular-nums">{formatDateBr(d.payment_date)}</td>
                              <td className="py-2 pr-3">{d.dividend_type || 'Provento'}</td>
                              <td className="py-2 text-right font-medium tabular-nums">
                                {formatCurrency(d.amount_per_share, detail.asset.currency)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </section>
                )}

                {/* Eventos corporativos confirmados */}
                {detail.corporate_events.length > 0 && (
                  <section
                    className="rounded-lg border p-5 space-y-3"
                    style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}
                  >
                    <h2 className="text-sm font-semibold flex items-center gap-2">
                      <Calendar size={15} /> Eventos Corporativos Confirmados
                    </h2>
                    <div className="table-scroll">
                      <table className="w-full text-xs">
                        <thead>
                          <tr
                            className="border-b text-left"
                            style={{ borderColor: 'var(--color-border)', color: 'var(--color-text-muted)' }}
                          >
                            <th className="py-2 pr-3 font-medium">Data Efetiva</th>
                            <th className="py-2 pr-3 font-medium">Tipo</th>
                            <th className="py-2 pr-3 font-medium">Fator</th>
                            <th className="py-2 font-medium">Descrição</th>
                          </tr>
                        </thead>
                        <tbody>
                          {detail.corporate_events.map((ev, i) => (
                            <tr
                              key={i}
                              className="border-b last:border-b-0"
                              style={{ borderColor: 'var(--color-border)' }}
                            >
                              <td className="py-2 pr-3 tabular-nums">{formatDateBr(ev.effective_date)}</td>
                              <td className="py-2 pr-3 font-medium">{ev.event_type}</td>
                              <td className="py-2 pr-3 tabular-nums">
                                {ev.quantity_factor !== null ? ev.quantity_factor : '—'}
                              </td>
                              <td className="py-2" style={{ color: 'var(--color-text-muted)' }}>
                                {ev.description || '—'}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </section>
                )}

                {/* CTA discreto */}
                <section
                  className="rounded-lg border p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4"
                  style={{ background: 'var(--color-surface-2)', borderColor: 'var(--color-border)' }}
                >
                  <div>
                    <p className="text-sm font-semibold">
                      Acompanhe {detail.asset.ticker} na sua carteira consolidada
                    </p>
                    <p className="text-xs mt-0.5" style={{ color: 'var(--color-text-muted)' }}>
                      Preço médio ajustado por eventos corporativos, rentabilidade TWR, proventos e IRPF automático.
                    </p>
                  </div>
                  <Link
                    to={token ? '/carteira' : '/auth/registro'}
                    className="btn btn-primary text-xs px-4 py-2 shrink-0"
                  >
                    {token ? 'Ir para minha carteira' : 'Criar conta gratuita'}
                  </Link>
                </section>
              </>
            )}
          </div>
        )}
      </main>

      <footer
        className="border-t py-6 text-center text-xs"
        style={{ borderColor: 'var(--color-border)', color: 'var(--color-text-muted)' }}
      >
        SGI — Sistema de Gestão de Investimentos · Dados informativos para análise própria. Não constitui recomendação de investimento.
      </footer>
    </div>
  )
}
