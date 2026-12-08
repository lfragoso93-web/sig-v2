import { Suspense, lazy, useEffect, useLayoutEffect, useRef } from 'react'
import { Outlet, useLocation, useNavigationType } from 'react-router-dom'
import { useAppStore } from '@/store/appStore'
import Sidebar from './Sidebar'
import Topbar from './Topbar'
import BottomNav from './BottomNav'
import UpcomingCorporateEventNotice from '@/components/portfolio/UpcomingCorporateEventNotice'
import ErrorBoundary from '@/components/ui/ErrorBoundary'
import { findAnchorElement, resolveScrollRestoration } from '@/utils/scrollRestoration'

const AddTransactionModal = lazy(() => import('@/components/modals/AddTransactionModal'))

export default function AppLayout() {
  const sidebarOpen = useAppStore((s) => s.sidebarOpen)
  const closeSidebar = useAppStore((s) => s.closeSidebar)
  const transactionModalOpen = useAppStore((s) => s.transactionModal.open)
  const openTransactionModal = useAppStore((s) => s.openTransactionModal)
  const closeTransactionModal = useAppStore((s) => s.closeTransactionModal)
  const overlayRef = useRef<HTMLDivElement>(null)
  const mainRef = useRef<HTMLElement>(null)
  const scrollPositions = useRef(new Map<string, number>())
  const location = useLocation()
  const navigationType = useNavigationType()

  useEffect(() => {
    document.title = 'SGI - Sistema de Gestão de Investimentos'
  }, [])

  // Atalho de produtividade global: Alt+N abre o modal de Novo Lançamento
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.altKey && (e.key === 'n' || e.key === 'N') && !transactionModalOpen) {
        e.preventDefault()
        openTransactionModal()
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [openTransactionModal, transactionModalOpen])

  useEffect(() => {
    const el = overlayRef.current
    if (!el) return
    const handler = (e: MouseEvent) => { if (e.target === el) closeSidebar() }
    el.addEventListener('click', handler)
    return () => el.removeEventListener('click', handler)
  }, [closeSidebar])

  useEffect(() => {
    return () => {
      const el = mainRef.current
      if (el) scrollPositions.current.set(location.key, el.scrollTop)
    }
  }, [location.key])

  useLayoutEffect(() => {
    const el = mainRef.current
    if (!el) return

    const action = resolveScrollRestoration(
      navigationType,
      location.hash,
      scrollPositions.current.get(location.key),
    )

    if (action.kind === 'anchor') {
      const anchor = findAnchorElement(action.hash, el)
      if (anchor) anchor.scrollIntoView({ block: 'start' })
      return
    }

    el.scrollTo({ top: action.kind === 'restore' ? action.top : 0, left: 0 })
  }, [location.hash, location.key, location.pathname, navigationType])

  return (
    <div
      style={{
        display:       'flex',
        flexDirection: 'column',
        minHeight:     '100dvh',
        height:        '100dvh',
        overflow:      'hidden',
        background:    'var(--color-bg)',
      }}
    >
      <Topbar />

      <div style={{ display: 'flex', flexDirection: 'column', flex: 1, minHeight: 0, overflow: 'hidden', position: 'relative' }}>
        {sidebarOpen && (
          <div
            ref={overlayRef}
            style={{
              position: 'fixed', inset: 0, zIndex: 40,
              background: 'oklch(0.1 0.01 240 / 0.55)',
              backdropFilter: 'blur(2px)',
            }}
            className="lg:hidden"
            aria-hidden="true"
          />
        )}

        <Sidebar />

        <main
          ref={mainRef}
          style={{
            flex:       1,
            minWidth:   0,
            overflowY:  'auto',
            overflowX:  'clip',
            height:     '100%',
            background: 'var(--color-bg)',
            scrollPaddingBottom: 'calc(6.5rem + env(safe-area-inset-bottom, 0px))',
          }}
          className="lg:pb-0 pb-[calc(96px+env(safe-area-inset-bottom,0px))]"
        >
          <ErrorBoundary>
            <Outlet />
          </ErrorBoundary>
        </main>
      </div>

      <BottomNav />

      {transactionModalOpen && (
        <Suspense fallback={null}>
          <AddTransactionModal onClose={closeTransactionModal} />
        </Suspense>
      )}

      <UpcomingCorporateEventNotice />
    </div>
  )
}
