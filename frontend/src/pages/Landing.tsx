import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import {
  ArrowRight,
  BarChart3,
  Calculator,
  FileSpreadsheet,
  Globe2,
  Moon,
  Search,
  ShieldCheck,
  Sun,
  TrendingUp,
} from 'lucide-react'
import LogoSGI from '@/components/ui/LogoSGI'
import { useTheme } from '@/contexts/ThemeContext'
import { useAuthStore } from '@/store/authStore'

const POPULAR_TICKERS = ['PETR4', 'VALE3', 'ITUB4', 'MXRF11', 'HGLG11', 'IVVB11', 'AAPL']

const CORE_CAPABILITIES = [
  {
    icon: BarChart3,
    title: 'Patrimônio consolidado',
    description:
      'Ações, FIIs, ETFs, BDRs, Tesouro Direto, Renda Fixa, Stocks EUA e Cripto em uma única visão com preço médio auditável.',
  },
  {
    icon: TrendingUp,
    title: 'Rentabilidade real (TWR)',
    description:
      'Cálculo ponderado no tempo que isola aportes e retiradas, comparado diretamente com CDI, IBOV e IPCA.',
  },
  {
    icon: FileSpreadsheet,
    title: 'IRPF e DARF mensal',
    description:
      'Apuração mensal de ganho de capital, controle de isenção, compensação de prejuízos e fichas prontas de Bens e Direitos.',
  },
  {
    icon: Calculator,
    title: 'Eventos corporativos',
    description:
      'Desdobramentos, grupamentos, bonificações e incorporações projetados sobre o histórico sem adulterar suas notas originais.',
  },
  {
    icon: Globe2,
    title: 'Câmbio e ativos no exterior',
    description:
      'Posições em dólar convertidas pela PTAX do Banco Central, separando variação do ativo do efeito cambial.',
  },
  {
    icon: ShieldCheck,
    title: 'Privacidade e controle',
    description:
      'Autenticação em dois fatores (TOTP), importação via extrato B3/CSV e seus dados financeiros sob seu controle.',
  },
]

const ASSET_CLASSES = [
  'Ações B3',
  'Fundos Imobiliários (FIIs)',
  'Tesouro Direto',
  'Renda Fixa (CDB, LCI, LCA)',
  'ETFs Nacionais e EUA',
  'BDRs',
  'Stocks Americanas',
  'Criptomoedas',
]

export default function Landing() {
  const { theme, toggleTheme } = useTheme()
  const token = useAuthStore((s) => s.token)
  const navigate = useNavigate()
  const [tickerQuery, setTickerQuery] = useState('')

  const handleQuickSearch = (e: React.FormEvent) => {
    e.preventDefault()
    const clean = tickerQuery.trim().toUpperCase()
    if (!clean) {
      navigate('/ativos')
      return
    }
    navigate(`/ativos/${encodeURIComponent(clean)}`)
  }

  return (
    <div
      className="min-h-screen flex flex-col"
      style={{ background: 'var(--color-bg)', color: 'var(--color-text)' }}
    >
      {/* Navegação superior limpa */}
      <header
        className="sticky top-0 z-30 border-b"
        style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}
      >
        <div className="max-w-6xl mx-auto px-4 sm:px-6 h-14 flex items-center justify-between gap-4">
          <div className="flex items-center gap-6">
            <Link to="/" className="flex items-center gap-2 shrink-0">
              <LogoSGI size={28} />
            </Link>
            <nav className="hidden md:flex items-center gap-5 text-sm">
              <Link
                to="/ativos"
                className="font-medium transition-colors hover:opacity-80"
                style={{ color: 'var(--color-text)' }}
              >
                Consultar Ativos
              </Link>
              <a
                href="#recursos"
                className="transition-colors hover:opacity-80"
                style={{ color: 'var(--color-text-muted)' }}
              >
                Recursos
              </a>
              <a
                href="#classes"
                className="transition-colors hover:opacity-80"
                style={{ color: 'var(--color-text-muted)' }}
              >
                Classes
              </a>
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
              <Link to="/carteira" className="btn btn-primary text-xs px-3.5 py-2">
                Acessar carteira
              </Link>
            ) : (
              <>
                <Link to="/auth/login" className="btn btn-secondary text-xs px-3.5 py-2">
                  Entrar
                </Link>
                <Link to="/auth/registro" className="btn btn-primary text-xs px-3.5 py-2">
                  Criar conta
                </Link>
              </>
            )}
          </div>
        </div>
      </header>

      {/* Hero editorial focado em utilidade real */}
      <main className="flex-1">
        <section className="max-w-6xl mx-auto px-4 sm:px-6 pt-14 pb-16 sm:pt-20 sm:pb-20">
          <div className="max-w-3xl space-y-6">
            <p
              className="text-xs font-semibold uppercase tracking-wider"
              style={{ color: 'var(--color-primary)' }}
            >
              Sistema de Gestão de Investimentos
            </p>

            <h1 className="text-3xl sm:text-5xl font-semibold tracking-tight leading-[1.12]">
              Acompanhe sua carteira, proventos e IRPF com cálculo exato.
            </h1>

            <p
              className="text-base sm:text-lg leading-relaxed max-w-2xl"
              style={{ color: 'var(--color-text-muted)' }}
            >
              Consolide ativos no Brasil e no exterior, acompanhe sua rentabilidade real e consulte
              dados públicos de qualquer ativo listado antes de investir.
            </p>

            {/* Barra de consulta pública de ativos direto na página principal */}
            <div
              className="rounded-xl border p-4 sm:p-5 space-y-3"
              style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}
            >
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <span className="text-xs font-semibold">
                  Consultar ativo agora (acesso público, sem login)
                </span>
                <Link
                  to="/ativos"
                  className="text-xs font-medium inline-flex items-center gap-1 hover:underline"
                  style={{ color: 'var(--color-primary)' }}
                >
                  Ver catálogo completo <ArrowRight size={13} />
                </Link>
              </div>

              <form onSubmit={handleQuickSearch} className="flex flex-col sm:flex-row gap-2">
                <div className="relative flex-1">
                  <Search
                    size={16}
                    className="absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none"
                    style={{ color: 'var(--color-text-muted)' }}
                  />
                  <input
                    type="text"
                    value={tickerQuery}
                    onChange={(e) => setTickerQuery(e.target.value)}
                    placeholder="Buscar por ticker (ex: PETR4, MXRF11, IVVB11, AAPL)..."
                    className="input w-full pl-9 pr-3 py-2.5 text-sm"
                  />
                </div>
                <button type="submit" className="btn btn-primary px-5 py-2.5 text-sm shrink-0">
                  Analisar ativo
                </button>
              </form>

              <div className="flex flex-wrap items-center gap-1.5 text-xs">
                <span style={{ color: 'var(--color-text-muted)' }}>Exemplos:</span>
                {POPULAR_TICKERS.map((tk) => (
                  <Link
                    key={tk}
                    to={`/ativos/${tk}`}
                    className="px-2 py-0.5 rounded border font-mono hover:border-[var(--color-primary)] transition-colors"
                    style={{
                      background: 'var(--color-surface-2)',
                      borderColor: 'var(--color-border)',
                      color: 'var(--color-text)',
                    }}
                  >
                    {tk}
                  </Link>
                ))}
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-3 pt-1">
              <Link
                to={token ? '/carteira' : '/auth/registro'}
                className="btn btn-primary px-5 py-2.5 text-sm inline-flex items-center gap-2"
              >
                {token ? 'Ir para minha carteira' : 'Criar conta gratuita'}
                <ArrowRight size={15} />
              </Link>
              <Link to="/ativos" className="btn btn-secondary px-5 py-2.5 text-sm">
                Explorar ativos públicos
              </Link>
            </div>
          </div>
        </section>

        {/* Recursos principais */}
        <section
          id="recursos"
          className="border-t py-14 sm:py-16"
          style={{ borderColor: 'var(--color-border)', background: 'var(--color-surface)' }}
        >
          <div className="max-w-6xl mx-auto px-4 sm:px-6 space-y-8">
            <div className="max-w-2xl space-y-2">
              <h2 className="text-xl sm:text-2xl font-semibold tracking-tight">
                O que o SGI resolve no dia a dia do investidor
              </h2>
              <p className="text-sm" style={{ color: 'var(--color-text-muted)' }}>
                Cálculos determinísticos e auditáveis sobre o seu histórico real de movimentações.
              </p>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
              {CORE_CAPABILITIES.map((item) => {
                const Icon = item.icon
                return (
                  <div
                    key={item.title}
                    className="rounded-lg border p-5 space-y-2.5"
                    style={{ background: 'var(--color-bg)', borderColor: 'var(--color-border)' }}
                  >
                    <div
                      className="w-8 h-8 rounded-md flex items-center justify-center border"
                      style={{
                        background: 'var(--color-surface)',
                        borderColor: 'var(--color-border)',
                        color: 'var(--color-primary)',
                      }}
                    >
                      <Icon size={16} />
                    </div>
                    <h3 className="text-sm font-semibold">{item.title}</h3>
                    <p
                      className="text-xs leading-relaxed"
                      style={{ color: 'var(--color-text-muted)' }}
                    >
                      {item.description}
                    </p>
                  </div>
                )
              })}
            </div>
          </div>
        </section>

        {/* Classes suportadas */}
        <section id="classes" className="max-w-6xl mx-auto px-4 sm:px-6 py-14">
          <div
            className="rounded-xl border p-6 sm:p-8 flex flex-col lg:flex-row lg:items-center justify-between gap-6"
            style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}
          >
            <div className="space-y-2 max-w-xl">
              <h2 className="text-lg sm:text-xl font-semibold">
                Cobertura completa de classes de ativos
              </h2>
              <p className="text-xs sm:text-sm" style={{ color: 'var(--color-text-muted)' }}>
                Importe extratos da Área do Investidor da B3 ou notas de corretagem e mantenha toda
                a sua alocação sincronizada em um só lugar.
              </p>
            </div>
            <div className="flex flex-wrap gap-2 max-w-xl">
              {ASSET_CLASSES.map((cls) => (
                <span
                  key={cls}
                  className="px-3 py-1.5 rounded-md border text-xs font-medium"
                  style={{
                    background: 'var(--color-surface-2)',
                    borderColor: 'var(--color-border)',
                    color: 'var(--color-text)',
                  }}
                >
                  {cls}
                </span>
              ))}
            </div>
          </div>
        </section>
      </main>

      <footer
        className="border-t py-6"
        style={{ borderColor: 'var(--color-border)', background: 'var(--color-surface)' }}
      >
        <div className="max-w-6xl mx-auto px-4 sm:px-6 flex flex-col sm:flex-row items-center justify-between gap-3 text-xs">
          <span style={{ color: 'var(--color-text-muted)' }}>
            SGI &mdash; Sistema de Gestão de Investimentos
          </span>
          <div className="flex items-center gap-4" style={{ color: 'var(--color-text-muted)' }}>
            <Link to="/ativos" className="hover:underline">
              Consulta de Ativos
            </Link>
            <Link to="/auth/login" className="hover:underline">
              Entrar
            </Link>
            <Link to="/auth/registro" className="hover:underline">
              Criar conta
            </Link>
          </div>
        </div>
      </footer>
    </div>
  )
}
