import { NavLink, useNavigate, useLocation } from 'react-router-dom'
import {
  LayoutDashboard, TrendingUp, ArrowLeftRight, Landmark, PieChart,
  Settings, Wallet,
  Plus, CheckCircle2, ChevronDown, Briefcase, X, FileText, Target, Calculator,
  Wrench, Search, Sparkles,
} from 'lucide-react'
import { usePortfolios, useCreatePortfolio } from '@/hooks/usePortfolios'
import { useAppStore } from '@/store/appStore'
import { useState, useEffect, useRef } from 'react'
import Modal from '@/components/ui/Modal'

const NAV_ITEMS = [
  { to: '/carteira',                icon: LayoutDashboard, label: 'Resumo'        },
  { to: '/carteira/patrimonio',     icon: Wallet,          label: 'Patrimônio'    },
  { to: '/carteira/rentabilidade',  icon: TrendingUp,      label: 'Rentabilidade' },
  { to: '/carteira/transacoes',     icon: ArrowLeftRight,  label: 'Transações'    },
  { to: '/carteira/proventos',      icon: Landmark,        label: 'Proventos'     },
  { to: '/carteira/metas',          icon: Target,          label: 'Metas'         },
  { to: '/carteira/analise',        icon: PieChart,        label: 'Análise'       },
  { to: '/carteira/irpf',           icon: FileText,        label: 'IRPF'          },
  { to: '/carteira/configuracoes',  icon: Settings,        label: 'Configurações' },
]

export default function Sidebar() {
  const { data: portfolios = [], refetch } = usePortfolios()
  const selectedPortfolioId = useAppStore((s) => s.selectedPortfolioId)
  const setSelectedPortfolio = useAppStore((s) => s.setSelectedPortfolio)
  const sidebarOpen = useAppStore((s) => s.sidebarOpen)
  const closeSidebar = useAppStore((s) => s.closeSidebar)
  const createPortfolio = useCreatePortfolio()
  const navigate  = useNavigate()
  const location  = useLocation()

  const [dropdownOpen, setDropdownOpen] = useState(false)
  const [modalOpen,    setModalOpen]    = useState(false)
  const [name,         setName]         = useState('')
  const [description,  setDescription]  = useState('')
  const [createdName,  setCreatedName]  = useState<string | null>(null)
  const [error,        setError]        = useState<string | null>(null)
  const [toolsOpen, setToolsOpen] = useState(false)
  const [desktopToolsOpen, setDesktopToolsOpen] = useState(false)
  const desktopToolsRef = useRef<HTMLDivElement>(null)

  const [mounted, setMounted] = useState(false)
  const [visible, setVisible] = useState(false)

  useEffect(() => {
    closeSidebar()
    setDesktopToolsOpen(false)
  }, [location.pathname, closeSidebar])

  useEffect(() => {
    document.body.style.overflow = sidebarOpen ? 'hidden' : ''
    return () => { document.body.style.overflow = '' }
  }, [sidebarOpen])

  useEffect(() => {
    if (sidebarOpen) {
      setMounted(true)
      requestAnimationFrame(() => setVisible(true))
    } else {
      setVisible(false)
      const t = setTimeout(() => setMounted(false), 260)
      return () => clearTimeout(t)
    }
  }, [sidebarOpen])

  useEffect(() => {
    if (!desktopToolsOpen) return
    const handleOutside = (e: MouseEvent) => {
      if (desktopToolsRef.current && !desktopToolsRef.current.contains(e.target as Node)) {
        setDesktopToolsOpen(false)
      }
    }
    document.addEventListener('mousedown', handleOutside)
    return () => document.removeEventListener('mousedown', handleOutside)
  }, [desktopToolsOpen])

  const selected = portfolios.find(p => Number(p.id) === Number(selectedPortfolioId))
  const isToolsRoute = location.pathname.startsWith('/carteira/ferramentas/')

  useEffect(() => {
    if (isToolsRoute) setToolsOpen(true)
  }, [isToolsRoute])

  const handleCreate = async () => {
    if (!name.trim()) { setError('Informe um nome.'); return }
    try {
      const p = await createPortfolio.mutateAsync({ name: name.trim(), description: description.trim() || undefined })
      await refetch()
      setSelectedPortfolio(p.id)
      navigate('/carteira')
      setCreatedName(p.name)
      setTimeout(() => { setCreatedName(null); setModalOpen(false); setName(''); setDescription('') }, 1800)
    } catch { setError('Erro ao criar carteira.') }
  }

  const NavItem = ({ to, icon: Icon, label, compact = false }: { to: string; icon: React.ElementType; label: string; compact?: boolean }) => (
    <NavLink
      to={to}
      end={to === '/carteira'}
      className="flex items-center rounded-lg font-medium transition-all whitespace-nowrap"
      style={({ isActive }) => ({
        padding:        compact ? '6px 11px' : '8px 11px',
        height:         compact ? 32 : undefined,
        gap:            compact ? 6.5 : 9,
        justifyContent: 'flex-start',
        fontSize:       compact ? 'var(--text-xs)' : 'var(--text-sm)',
        fontWeight:     isActive ? 600 : 480,
        background:     isActive
          ? 'oklch(from var(--color-primary) l c h / 0.12)'
          : 'transparent',
        color: isActive ? 'var(--color-primary)' : 'var(--color-text-muted)',
        border: isActive && compact
          ? '1px solid oklch(from var(--color-primary) l c h / 0.2)'
          : '1px solid transparent',
        transition: 'all 140ms cubic-bezier(0.16, 1, 0.3, 1)',
      })}
      onMouseEnter={e => {
        const el = e.currentTarget as HTMLElement
        if (!el.getAttribute('aria-current')) {
          el.style.background = 'oklch(from var(--color-text) l c h / 0.05)'
          el.style.color = 'var(--color-text)'
        }
      }}
      onMouseLeave={e => {
        const el = e.currentTarget as HTMLElement
        if (!el.getAttribute('aria-current')) {
          el.style.background = 'transparent'
          el.style.color = 'var(--color-text-muted)'
        }
      }}
    >
      <Icon size={compact ? 14 : 15} strokeWidth={1.85} style={{ flexShrink: 0 }} />
      <span className="truncate">{label}</span>
    </NavLink>
  )

  const mobileDrawerContent = (
    <div
      className="flex flex-col h-full overflow-hidden"
      style={{
        width:       'var(--sidebar-width, 256px)',
        background:  'var(--color-surface)',
        borderRight: '1px solid oklch(from var(--color-text) l c h / 0.07)',
        padding:     '10px',
        overflow:    'hidden',
      }}
    >
      <div className="lg:hidden relative mb-3">
        <button
          onClick={() => setDropdownOpen(o => !o)}
          className="w-full flex items-center justify-between rounded-xl transition-all"
          style={{
            padding:    '7px 11px',
            background: dropdownOpen
              ? 'oklch(from var(--color-primary) l c h / 0.09)'
              : 'oklch(from var(--color-text) l c h / 0.04)',
            border:     dropdownOpen
              ? '1px solid oklch(from var(--color-primary) l c h / 0.25)'
              : '1px solid oklch(from var(--color-text) l c h / 0.08)',
            color:      'var(--color-text)',
            minHeight:  36,
          }}
        >
          <div className="flex items-center gap-2 min-w-0">
            <Briefcase size={12} style={{ color: 'var(--color-primary)', flexShrink: 0 }} />
            <span className="truncate" style={{ fontSize: 'var(--text-xs)', fontWeight: 500 }}>
              {selected?.name ?? 'Selecionar carteira'}
            </span>
          </div>
          <ChevronDown
            size={12}
            style={{
              color:      'var(--color-text-muted)',
              flexShrink: 0,
              transform:  dropdownOpen ? 'rotate(180deg)' : 'rotate(0deg)',
              transition: 'transform 200ms ease',
            }}
          />
        </button>

        {dropdownOpen && (
          <div
            className="absolute left-0 right-0 z-50"
            style={{
              top:          'calc(100% + 6px)',
              background:   'var(--color-surface-2)',
              border:       '1px solid oklch(from var(--color-text) l c h / 0.08)',
              borderRadius: 'var(--radius-lg)',
              boxShadow:    'var(--shadow-lg)',
              overflow:     'hidden',
              padding:       6,
            }}
          >
            {portfolios.map(p => (
              <button
                key={p.id}
                onClick={() => { setSelectedPortfolio(p.id); setDropdownOpen(false) }}
                className="w-full flex items-center justify-between rounded-lg"
                style={{
                  padding:    '6px 10px',
                  fontSize:   'var(--text-xs)',
                  fontWeight: p.id === selectedPortfolioId ? 550 : 400,
                  color:      p.id === selectedPortfolioId ? 'var(--color-primary)' : 'var(--color-text)',
                  background: p.id === selectedPortfolioId
                    ? 'oklch(from var(--color-primary) l c h / 0.08)'
                    : 'transparent',
                }}
                onMouseEnter={e => { if (p.id !== selectedPortfolioId) e.currentTarget.style.background = 'oklch(from var(--color-text) l c h / 0.05)' }}
                onMouseLeave={e => { if (p.id !== selectedPortfolioId) e.currentTarget.style.background = 'transparent' }}
              >
                <span className="truncate">{p.name}</span>
                {p.id === selectedPortfolioId && <CheckCircle2 size={12} style={{ color: 'var(--color-primary)' }} />}
              </button>
            ))}
            <div style={{ borderTop: '1px solid oklch(from var(--color-text) l c h / 0.06)', paddingTop: 6, marginTop: 4 }}>
              <button
                onClick={() => { setModalOpen(true); setDropdownOpen(false) }}
                className="w-full flex items-center gap-2 rounded-lg"
                style={{ padding: '6px 10px', fontSize: 'var(--text-xs)', color: 'var(--color-primary)', fontWeight: 500 }}
                onMouseEnter={e => (e.currentTarget.style.background = 'oklch(from var(--color-primary) l c h / 0.07)')}
                onMouseLeave={e => (e.currentTarget.style.background = 'transparent')}
              >
                <Plus size={12} />
                Nova carteira
              </button>
            </div>
          </div>
        )}
      </div>

      <nav className="flex flex-col gap-0.5 flex-1 overflow-y-auto">
        {NAV_ITEMS.slice(0, 6).map(item => <NavItem key={item.to} {...item} />)}
        <div>
          <button
            type="button"
            aria-expanded={toolsOpen || isToolsRoute}
            aria-label="Ferramentas"
            className="flex w-full items-center rounded-lg font-medium transition-all"
            style={{
              padding: '8px 11px',
              gap: 9,
              justifyContent: 'flex-start',
              fontSize: 'var(--text-sm)',
              color: isToolsRoute ? 'var(--color-primary)' : 'var(--color-text-muted)',
              background: isToolsRoute ? 'oklch(from var(--color-primary) l c h / 0.11)' : 'transparent',
            }}
            onClick={() => setToolsOpen(open => !open)}
          >
            <Wrench size={15} strokeWidth={1.85} style={{ flexShrink: 0 }} />
            <span className="flex-1 truncate text-left">Ferramentas</span>
            <ChevronDown size={13} style={{ transform: toolsOpen || isToolsRoute ? 'rotate(180deg)' : undefined, transition: 'transform 180ms ease' }} />
          </button>
          {(toolsOpen || isToolsRoute) && (
            <div className="ml-3 flex flex-col gap-0.5 border-l pl-2 mt-0.5" style={{ borderColor: 'oklch(from var(--color-text) l c h / 0.09)' }}>
              <NavItem to="/carteira/ferramentas/rendimentos" icon={Calculator} label="Simulador de RF" />
              <NavItem to="/carteira/ferramentas/renda-fixa" icon={Calculator} label="Comparador de RF" />
              <NavItem to="/carteira/ferramentas/comparador" icon={PieChart} label="Comparar ativos" />
              <NavItem to="/carteira/ferramentas/analise-ativos" icon={Search} label="Análise de ativos" />
              <NavItem to="/carteira/ferramentas/recomendacoes" icon={Sparkles} label="Recomendações IA" />
            </div>
          )}
        </div>
        {NAV_ITEMS.slice(6).map(item => <NavItem key={item.to} {...item} />)}
      </nav>
    </div>
  )

  return (
    <>
      {/* Desktop Horizontal Top Navigation Bar */}
      <nav
        aria-label="Navegação principal"
        className="hidden lg:block w-full shrink-0"
        style={{
          background: 'var(--color-surface)',
          borderBottom: '1px solid oklch(from var(--color-text) l c h / 0.07)',
          position: 'relative',
          zIndex: 25,
        }}
      >
        <div
          style={{
            width: '100%',
            maxWidth: 'min(1600px, 100%)',
            marginInline: 'auto',
            padding: '0 clamp(1rem, 2.5vw, 2rem)',
            height: 42,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            gap: 4,
          }}
        >
          {NAV_ITEMS.slice(0, 6).map(item => (
            <NavItem key={item.to} {...item} compact />
          ))}

          {/* Dropdown de Ferramentas no Topbar Desktop */}
          <div ref={desktopToolsRef} className="relative">
            <button
              type="button"
              aria-expanded={desktopToolsOpen}
              aria-label="Ferramentas"
              onClick={() => setDesktopToolsOpen(o => !o)}
              className="flex items-center rounded-lg font-medium transition-all whitespace-nowrap"
              style={{
                padding: '6px 11px',
                height: 32,
                gap: 6,
                fontSize: 'var(--text-xs)',
                fontWeight: isToolsRoute ? 600 : 480,
                color: isToolsRoute || desktopToolsOpen ? 'var(--color-primary)' : 'var(--color-text-muted)',
                background: isToolsRoute || desktopToolsOpen
                  ? 'oklch(from var(--color-primary) l c h / 0.12)'
                  : 'transparent',
                border: isToolsRoute
                  ? '1px solid oklch(from var(--color-primary) l c h / 0.2)'
                  : '1px solid transparent',
              }}
              onMouseEnter={e => {
                if (!isToolsRoute && !desktopToolsOpen) {
                  e.currentTarget.style.background = 'oklch(from var(--color-text) l c h / 0.05)'
                  e.currentTarget.style.color = 'var(--color-text)'
                }
              }}
              onMouseLeave={e => {
                if (!isToolsRoute && !desktopToolsOpen) {
                  e.currentTarget.style.background = 'transparent'
                  e.currentTarget.style.color = 'var(--color-text-muted)'
                }
              }}
            >
              <Wrench size={14} strokeWidth={1.85} style={{ flexShrink: 0 }} />
              <span>Ferramentas</span>
              <ChevronDown
                size={12}
                style={{
                  transform: desktopToolsOpen ? 'rotate(180deg)' : 'rotate(0deg)',
                  transition: 'transform 160ms ease',
                }}
              />
            </button>

            {desktopToolsOpen && (
              <div
                style={{
                  position: 'absolute',
                  top: 'calc(100% + 6px)',
                  left: 0,
                  minWidth: 190,
                  background: 'var(--color-surface-2)',
                  border: '1px solid oklch(from var(--color-text) l c h / 0.1)',
                  borderRadius: 'var(--radius-lg)',
                  boxShadow: 'var(--shadow-lg)',
                  padding: 6,
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 2,
                  zIndex: 60,
                }}
              >
                <NavItem to="/carteira/ferramentas/rendimentos" icon={Calculator} label="Simulador de RF" compact />
                <NavItem to="/carteira/ferramentas/renda-fixa" icon={Calculator} label="Comparador de RF" compact />
                <NavItem to="/carteira/ferramentas/comparador" icon={PieChart} label="Comparar ativos" compact />
                <NavItem to="/carteira/ferramentas/analise-ativos" icon={Search} label="Análise de ativos" compact />
                <NavItem to="/carteira/ferramentas/recomendacoes" icon={Sparkles} label="Recomendações IA" compact />
              </div>
            )}
          </div>

          {NAV_ITEMS.slice(6).map(item => (
            <NavItem key={item.to} {...item} compact />
          ))}
        </div>
      </nav>

      {/* Mobile Slide-Over Drawer */}
      {mounted && (
        <>
          <div
            className="fixed inset-0 z-40 lg:hidden"
            style={{
              background:     'oklch(0 0 0 / 0.45)',
              backdropFilter: 'blur(4px)',
              opacity:        visible ? 1 : 0,
              transition:     'opacity 260ms ease',
            }}
            onClick={closeSidebar}
          />
          <aside
            className="fixed top-0 left-0 h-full z-50 lg:hidden flex flex-col"
            style={{
              transform:  visible ? 'translateX(0)' : 'translateX(-100%)',
              transition: 'transform 260ms cubic-bezier(0.16, 1, 0.3, 1)',
              boxShadow:  'var(--shadow-xl)',
            }}
          >
            <div style={{
              height:         'var(--topbar-height, 52px)',
              display:        'flex',
              alignItems:     'center',
              justifyContent: 'flex-end',
              padding:        '0 14px',
              borderBottom:   '1px solid oklch(from var(--color-text) l c h / 0.07)',
              background:     'var(--color-surface)',
              flexShrink:     0,
            }}>
              <button onClick={closeSidebar} className="btn-icon" aria-label="Fechar menu">
                <X size={15} />
              </button>
            </div>
            {mobileDrawerContent}
          </aside>
        </>
      )}

      <Modal
        open={modalOpen}
        title="Nova carteira"
        onClose={() => { setModalOpen(false); setName(''); setDescription(''); setError(null) }}
      >
        {createdName ? (
          <div className="flex flex-col items-center gap-3 py-4">
            <CheckCircle2 size={28} style={{ color: 'var(--color-success)' }} />
            <p style={{ fontSize: 'var(--text-sm)', fontWeight: 500 }}>Carteira "{createdName}" criada!</p>
          </div>
        ) : (
          <div className="flex flex-col gap-4">
            <div>
              <label className="block mb-1.5" style={{ fontSize: 'var(--text-xs)', fontWeight: 500, color: 'var(--color-text-muted)' }}>Nome *</label>
              <input className="input" placeholder="Ex: Carteira Principal" value={name}
                onChange={e => setName(e.target.value)} onKeyDown={e => e.key === 'Enter' && handleCreate()} autoFocus />
            </div>
            <div>
              <label className="block mb-1.5" style={{ fontSize: 'var(--text-xs)', fontWeight: 500, color: 'var(--color-text-muted)' }}>Descrição</label>
              <input className="input" placeholder="Opcional" value={description} onChange={e => setDescription(e.target.value)} />
            </div>
            {error && <p style={{ fontSize: 'var(--text-xs)', color: 'var(--color-notification)' }}>{error}</p>}
            <button onClick={handleCreate} disabled={createPortfolio.isPending} className="btn btn-primary w-full">
              {createPortfolio.isPending ? 'Criando...' : 'Criar carteira'}
            </button>
          </div>
        )}
      </Modal>
    </>
  )
}
