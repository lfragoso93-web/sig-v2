import React, { Suspense, lazy } from 'react'
import ReactDOM from 'react-dom/client'
import { createBrowserRouter, RouterProvider, Navigate, Outlet } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ThemeProvider } from '@/contexts/ThemeContext'
import { AuthProvider, useAuth } from '@/contexts/AuthContext'
import LegalAcceptanceModal from '@/components/legal/LegalAcceptanceModal'
import ErrorBoundary from '@/components/ui/ErrorBoundary'
import '@/index.css'
import '@/styles/entry-fixes.css'

// Layouts
import AppLayout  from '@/components/layout/AppLayout'
import AuthLayout from '@/components/layout/AuthLayout'
import ProtectedRoute, { OnboardingRoute } from '@/router/ProtectedRoute'
import { LEGACY_PORTFOLIO_ROUTE_REDIRECTS } from '@/router/portfolioRoutes'

// Lazy-loaded pages (code splitting por rota para manter o bundle inicial enxuto)
const LoginPage                 = lazy(() => import('@/pages/auth/LoginPage'))
const RegisterPage              = lazy(() => import('@/pages/auth/RegisterPage'))
const Landing                   = lazy(() => import('@/pages/Landing'))
const PublicCatalogPage         = lazy(() => import('@/pages/PublicCatalogPage'))
const ResumePage                = lazy(() => import('@/pages/ResumePage'))
const PatrimonioPage            = lazy(() => import('@/pages/PatrimonioPage'))
const EsqueceuSenha             = lazy(() => import('@/pages/EsqueceuSenha'))
const GoogleCallbackPage        = lazy(() => import('@/pages/auth/GoogleCallbackPage'))
const OidcCallbackPage          = lazy(() => import('@/pages/auth/OidcCallbackPage'))
const RentabilidadePage         = lazy(() => import('@/pages/RentabilidadePage'))
const Transacoes                = lazy(() => import('@/pages/Transacoes'))
const Configuracoes             = lazy(() => import('@/pages/Configuracoes'))
const ProventosPage             = lazy(() => import('@/pages/ProventosPage'))
const IRPFPage                  = lazy(() => import('@/pages/IRPFPage'))
const MetasPage                 = lazy(() => import('@/pages/MetasPage'))
const AnalisePage               = lazy(() => import('@/pages/AnalisePage'))
const IncomeCalculatorPage      = lazy(() => import('@/pages/IncomeCalculatorPage'))
const FixedIncomeCalculatorPage = lazy(() => import('@/pages/FixedIncomeCalculatorPage'))
const AssetComparisonPage      = lazy(() => import('@/pages/AssetComparisonPage'))
const AssetAnalysisPage        = lazy(() => import('@/pages/AssetAnalysisPage'))
const CarteirasRecomendadasPage = lazy(() => import('@/pages/CarteirasRecomendadasPage'))
const WelcomePage               = lazy(() => import('@/pages/WelcomePage'))
const RendaVariavelPage         = lazy(() => import('@/pages/patrimonio/RendaVariavelPage'))
const TesouroDiretoPage         = lazy(() => import('@/pages/patrimonio/TesouroDiretoPage'))
const RendaFixaPage             = lazy(() => import('@/pages/patrimonio/RendaFixaPage'))
const HelpPage                  = lazy(() => import('@/pages/HelpPage'))

function RouteSuspense({ children }: { children: React.ReactNode }) {
  return (
    <Suspense
      fallback={
        <div className="page-container">
          <div className="skeleton" style={{ height: 120, borderRadius: 'var(--radius-lg)' }} />
        </div>
      }
    >
      {children}
    </Suspense>
  )
}

// Aplica o tema salvo ANTES do primeiro render para evitar flash (fonte única: sig_theme)
;(function applyTheme() {
  try {
    let theme = localStorage.getItem('sig_theme')
    if (theme !== 'dark' && theme !== 'light') {
      const legacy = JSON.parse(localStorage.getItem('sig-app') ?? '{}')
      theme = legacy?.state?.theme === 'light' ? 'light' : 'dark'
    }
    document.documentElement.setAttribute('data-theme', theme)
    document.documentElement.classList.toggle('dark', theme === 'dark')
  } catch {
    document.documentElement.setAttribute('data-theme', 'dark')
    document.documentElement.classList.add('dark')
  }
})()

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 1000 * 60 * 2,
      gcTime: 1000 * 60 * 10,
      refetchOnWindowFocus: false,
      retry: 1,
    },
  },
})

function GlobalLegalGate() {
  const { user } = useAuth()
  if (!user?.requires_legal_acceptance) return null
  return <LegalAcceptanceModal open mode="blocking" />
}

/** Wrapper raiz com todos os providers e ErrorBoundary global */
function Providers() {
  return (
    <ErrorBoundary>
      <ThemeProvider>
        <AuthProvider>
          <Outlet />
          <GlobalLegalGate />
        </AuthProvider>
      </ThemeProvider>
    </ErrorBoundary>
  )
}

const router = createBrowserRouter([
  {
    element: <Providers />,
    children: [
      // Landing e Consulta Pública de Ativos (sem login, sem IA)
      { path: '/', element: <RouteSuspense><Landing /></RouteSuspense> },
      { path: '/ativos', element: <RouteSuspense><PublicCatalogPage /></RouteSuspense> },
      { path: '/ativos/:ticker', element: <RouteSuspense><PublicCatalogPage /></RouteSuspense> },

      // Auth
      {
        path: '/auth',
        element: <AuthLayout />,
        children: [
          { index: true,            element: <Navigate to="login" replace /> },
          { path: 'login',          element: <RouteSuspense><LoginPage /></RouteSuspense> },
          { path: 'registro',       element: <RouteSuspense><RegisterPage /></RouteSuspense> },
          { path: 'esqueceu-senha', element: <RouteSuspense><EsqueceuSenha /></RouteSuspense> },
          { path: 'redefinir-senha', element: <RouteSuspense><EsqueceuSenha /></RouteSuspense> },
          { path: 'google/callback', element: <RouteSuspense><GoogleCallbackPage /></RouteSuspense> },
          { path: 'oidc/callback',   element: <RouteSuspense><OidcCallbackPage /></RouteSuspense> },
        ],
      },

      // Atalhos legados
      { path: '/login',    element: <Navigate to="/auth/login"    replace /> },
      { path: '/register', element: <Navigate to="/auth/registro" replace /> },

      // Welcome — onboarding (protegido, sem verificar onboarding para evitar loop)
      {
        path: '/welcome',
        element: <OnboardingRoute><RouteSuspense><WelcomePage /></RouteSuspense></OnboardingRoute>,
      },

      // App protegido (redireciona para /welcome se onboarding incompleto)
      {
        path: '/carteira',
        element: <ProtectedRoute><AppLayout /></ProtectedRoute>,
        children: [
          { index: true,           element: <RouteSuspense><ResumePage /></RouteSuspense> },
          { path: 'rentabilidade', element: <RouteSuspense><RentabilidadePage /></RouteSuspense> },
          { path: 'transacoes',    element: <RouteSuspense><Transacoes /></RouteSuspense> },
          { path: 'proventos',     element: <RouteSuspense><ProventosPage /></RouteSuspense> },
          { path: 'metas',         element: <RouteSuspense><MetasPage /></RouteSuspense> },
          { path: 'analise',       element: <RouteSuspense><AnalisePage /></RouteSuspense> },
          { path: 'ferramentas/rendimentos', element: <RouteSuspense><IncomeCalculatorPage /></RouteSuspense> },
          { path: 'ferramentas/renda-fixa', element: <RouteSuspense><FixedIncomeCalculatorPage /></RouteSuspense> },
          { path: 'ferramentas/comparador', element: <RouteSuspense><AssetComparisonPage /></RouteSuspense> },
          { path: 'ferramentas/analise-ativos', element: <RouteSuspense><AssetAnalysisPage /></RouteSuspense> },
          { path: 'ferramentas/recomendacoes', element: <RouteSuspense><CarteirasRecomendadasPage /></RouteSuspense> },
          { path: 'recomendacoes', element: <Navigate to="/carteira/ferramentas/recomendacoes" replace /> },
          { path: 'irpf',          element: <RouteSuspense><IRPFPage /></RouteSuspense> },
          { path: 'configuracoes', element: <RouteSuspense><Configuracoes /></RouteSuspense> },
          { path: 'ajuda',         element: <RouteSuspense><HelpPage /></RouteSuspense> },
          { path: 'patrimonio',                element: <RouteSuspense><PatrimonioPage /></RouteSuspense> },
          { path: 'patrimonio/renda-variavel', element: <RouteSuspense><RendaVariavelPage /></RouteSuspense> },
          { path: 'patrimonio/tesouro',        element: <RouteSuspense><TesouroDiretoPage /></RouteSuspense> },
          { path: 'patrimonio/renda-fixa',     element: <RouteSuspense><RendaFixaPage /></RouteSuspense> },
        ],
      },

      // Compatibilidade com URLs antigas fora do contexto da carteira.
      {
        path: '/metas',
        element: <Navigate to={LEGACY_PORTFOLIO_ROUTE_REDIRECTS['/metas']} replace />,
      },
      {
        path: '/irpf',
        element: <Navigate to={LEGACY_PORTFOLIO_ROUTE_REDIRECTS['/irpf']} replace />,
      },

      // Catch-all
      { path: '*', element: <Navigate to="/" replace /> },
    ],
  },
])

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </React.StrictMode>,
)
