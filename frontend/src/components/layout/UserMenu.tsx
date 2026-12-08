import { createPortal } from "react-dom"
import { useState, useRef, useEffect } from 'react'
import { BookOpen, ChevronDown, FileUp, LogOut, Settings } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { useAuthStore } from '@/store/authStore'
import { useAppStore } from '@/store/appStore'
import { usePortfolios } from '@/hooks/usePortfolios'
import ImportCSVModal from '@/components/modals/ImportCSVModal'

export default function UserMenu() {
  const user = useAuthStore((s) => s.user)
  const logout = useAuthStore((s) => s.logout)
  const { data: portfolios = [] } = usePortfolios()
  const selectedPortfolioId = useAppStore(s => s.selectedPortfolioId)
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const [showImport, setShowImport] = useState(false)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    function handler(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [])

  function handleLogout() {
    logout()
    navigate('/')
  }

  if (!user) return null

  const resolvedPortfolioId = portfolios.some(p => Number(p.id) === Number(selectedPortfolioId))
    ? selectedPortfolioId
    : (portfolios[0]?.id ?? null)

  const initials = user.name
    .split(' ')
    .slice(0, 2)
    .map(w => w[0].toUpperCase())
    .join('')

  return (
    <>
      <div ref={ref} style={{ position: 'relative' }}>
        <button
          onClick={() => setOpen(o => !o)}
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 'var(--space-2)',
            padding: 'var(--space-1) var(--space-2)',
            borderRadius: 'var(--radius-md)',
            border: '1px solid var(--color-border)',
            background: open ? 'var(--color-surface-offset)' : 'transparent',
            cursor: 'pointer',
            transition: 'background var(--transition-interactive)',
          }}
          aria-label="Menu do usuário"
          aria-expanded={open}
        >
          <div style={{
            width: '28px', height: '28px',
            borderRadius: 'var(--radius-full)',
            background: 'oklch(from var(--color-primary) l c h / 0.15)',
            color: 'var(--color-primary)',
            display: 'flex', alignItems: 'center', justifyContent: 'center',
            fontSize: '11px', fontWeight: 700, flexShrink: 0,
          }}>
            {initials}
          </div>

          <div style={{ textAlign: 'left', lineHeight: 1.2 }}>
            <p style={{ fontSize: 'var(--text-xs)', fontWeight: 600, color: 'var(--color-text)', margin: 0, maxWidth: '120px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {user.name}
            </p>
            <p style={{ fontSize: '10px', color: 'var(--color-text-muted)', margin: 0, maxWidth: '120px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {user.email}
            </p>
          </div>

          <ChevronDown size={12} style={{
            color: 'var(--color-text-muted)',
            transition: 'transform var(--transition-interactive)',
            transform: open ? 'rotate(180deg)' : 'rotate(0deg)',
            flexShrink: 0,
          }} />
        </button>

        {open && (
          <div className="glass-floating" style={{
            position: 'absolute', top: 'calc(100% + var(--space-2))', right: 0,
            minWidth: '220px',
            background: 'var(--glass-bg)',
            border: '1px solid var(--glass-border)',
            borderRadius: 'var(--radius-xl)',
            boxShadow: 'inset 0 1px 0 0 var(--glass-border-highlight), var(--shadow-floating)',
            overflow: 'hidden', zIndex: 100,
          }}>
            <div style={{
              padding: 'var(--space-3) var(--space-4)',
              borderBottom: '1px solid var(--color-divider)',
              background: 'var(--color-surface-offset)',
            }}>
              <p style={{ fontSize: 'var(--text-xs)', fontWeight: 600, color: 'var(--color-text)', margin: 0 }}>{user.name}</p>
              <p style={{ fontSize: '11px', color: 'var(--color-text-muted)', margin: 0, marginTop: '2px' }}>{user.email}</p>
            </div>

            <div style={{ padding: 'var(--space-1)' }}>
              <button
                onClick={() => { setOpen(false); navigate('/carteira/ajuda') }}
                style={{
                  width: '100%', display: 'flex', alignItems: 'center',
                  gap: 'var(--space-3)', padding: 'var(--space-2) var(--space-3)',
                  borderRadius: 'var(--radius-md)', border: 'none',
                  background: 'transparent', color: 'var(--color-text)',
                  fontSize: 'var(--text-xs)', cursor: 'pointer', textAlign: 'left',
                }}
                onMouseEnter={e => (e.currentTarget.style.background = 'var(--color-surface-offset)')}
                onMouseLeave={e => (e.currentTarget.style.background = 'transparent')}
              >
                <BookOpen size={14} style={{ color: 'var(--color-text-muted)', flexShrink: 0 }} />
                Ajuda
              </button>

              <button
                onClick={() => { setOpen(false); navigate('/carteira/configuracoes') }}
                style={{
                  width: '100%', display: 'flex', alignItems: 'center',
                  gap: 'var(--space-3)', padding: 'var(--space-2) var(--space-3)',
                  borderRadius: 'var(--radius-md)', border: 'none',
                  background: 'transparent', color: 'var(--color-text)',
                  fontSize: 'var(--text-xs)', cursor: 'pointer', textAlign: 'left',
                }}
                onMouseEnter={e => (e.currentTarget.style.background = 'var(--color-surface-offset)')}
                onMouseLeave={e => (e.currentTarget.style.background = 'transparent')}
              >
                <Settings size={14} style={{ color: 'var(--color-text-muted)', flexShrink: 0 }} />
                Configurações
              </button>

              <button
                disabled={!resolvedPortfolioId}
                onClick={() => {
                  if (!resolvedPortfolioId) return
                  setOpen(false)
                  setShowImport(true)
                }}
                title={resolvedPortfolioId ? 'Importar extratos da B3, notas de corretagem ou planilhas (CSV, XLSX, PDF)' : 'Crie ou selecione uma carteira para importar'}
                style={{
                  width: '100%', display: 'flex', alignItems: 'center',
                  gap: 'var(--space-3)', padding: 'var(--space-2) var(--space-3)',
                  borderRadius: 'var(--radius-md)', border: 'none',
                  background: 'transparent', color: resolvedPortfolioId ? 'var(--color-text)' : 'var(--color-text-faint)',
                  fontSize: 'var(--text-xs)', cursor: resolvedPortfolioId ? 'pointer' : 'not-allowed', textAlign: 'left',
                  opacity: resolvedPortfolioId ? 1 : 0.6,
                }}
                onMouseEnter={e => { if (resolvedPortfolioId) e.currentTarget.style.background = 'var(--color-surface-offset)' }}
                onMouseLeave={e => (e.currentTarget.style.background = 'transparent')}
              >
                <FileUp size={14} style={{ color: 'var(--color-text-muted)', flexShrink: 0 }} />
                Importar Extratos / Notas
              </button>

              <div style={{ height: '1px', background: 'var(--color-divider)', margin: 'var(--space-1) 0' }} />

              <button
                onClick={handleLogout}
                style={{
                  width: '100%', display: 'flex', alignItems: 'center',
                  gap: 'var(--space-3)', padding: 'var(--space-2) var(--space-3)',
                  borderRadius: 'var(--radius-md)', border: 'none',
                  background: 'transparent', color: 'var(--color-notification)',
                  fontSize: 'var(--text-xs)', fontWeight: 500, cursor: 'pointer', textAlign: 'left',
                }}
                onMouseEnter={e => (e.currentTarget.style.background = 'var(--color-notification-highlight)')}
                onMouseLeave={e => (e.currentTarget.style.background = 'transparent')}
              >
                <LogOut size={14} style={{ flexShrink: 0 }} />
                Sair
              </button>
            </div>
          </div>
        )}
      </div>

      {showImport && resolvedPortfolioId && typeof document !== 'undefined' && createPortal(
        <ImportCSVModal
          portfolioId={resolvedPortfolioId}
          onClose={() => setShowImport(false)}
        />,
        document.body
      )}
    </>
  )
}
