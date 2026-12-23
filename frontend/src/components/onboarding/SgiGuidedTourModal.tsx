import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  BarChart3,
  Bot,
  CalendarClock,
  ChevronLeft,
  ChevronRight,
  Compass,
  FileSpreadsheet,
  ShieldCheck,
  Sparkles,
  Wallet,
  X,
} from 'lucide-react'
import api from '@/services/api'
import { useAuth, User } from '@/contexts/AuthContext'

interface TourStep {
  title: string
  subtitle: string
  description: string
  tip: string
  route?: string
  routeLabel?: string
  icon: typeof Wallet
}

const SGI_TOUR_STEPS: TourStep[] = [
  {
    title: 'Bem-vindo ao SG Investimentos!',
    subtitle: 'Passo 1 de 7 · Visão Geral',
    description:
      'O SGI centraliza toda a sua carteira de investimentos (Ações, FIIs, ETFs, BDRs, Renda Fixa, Tesouro Direto e ativos internacionais) com cálculos precisos e atualizados.',
    tip: 'Você pode refazer este tour quando quiser pelo menu do seu usuário no canto superior direito.',
    icon: Sparkles,
  },
  {
    title: 'Painel da Carteira e Patrimônio',
    subtitle: 'Passo 2 de 7 · Dashboard',
    description:
      'Na tela principal você acompanha o patrimônio consolidado, o ganho/prejuízo do dia, a distribuição por classe de ativo e pode alternar entre múltiplas carteiras no seletor do topo.',
    tip: 'Use o botão de privacidade (olho) no topo se quiser ocultar os valores em reais ao abrir o app perto de outras pessoas.',
    route: '/carteira',
    routeLabel: 'Ver minha Carteira',
    icon: Wallet,
  },
  {
    title: 'Lançamentos, B3 e Open Finance',
    subtitle: 'Passo 3 de 7 · Como cadastrar ativos',
    description:
      'Adicione compras e vendas manualmente (atalho Alt+N), importe extratos da B3 (XLSX/PDF) e Notas de Corretagem Sinacor, ou puxe suas posições direto pelo Open Finance (Meu Pluggy) conectado no SGF.',
    tip: 'Na primeira vez, importar o arquivo de Posição ou Movimentações da Área do Investidor B3 é a forma mais rápida de começar.',
    route: '/carteira/transacoes',
    routeLabel: 'Ir para Lançamentos',
    icon: FileSpreadsheet,
  },
  {
    title: 'Rentabilidade Real e Análises',
    subtitle: 'Passo 4 de 7 · Performance',
    description:
      'Compare a rentabilidade ponderada pelo tempo (TWR) da sua carteira contra CDI, IPCA e IBOVESPA, identifique desvios de alocação e acompanhe a evolução mensal do seu patrimônio.',
    tip: 'A rentabilidade TWR elimina o efeito dos aportes e mostra o desempenho real das suas escolhas.',
    route: '/carteira/rentabilidade',
    routeLabel: 'Ver Rentabilidade',
    icon: BarChart3,
  },
  {
    title: 'Proventos e Apoio ao IRPF',
    subtitle: 'Passo 5 de 7 · Dividendos e Impostos',
    description:
      'Visualize dividendos, JCP e rendimentos previstos e recebidos, além de relatórios auxiliares para declaração anual de Imposto de Renda (Bens e Direitos, vendas mensais e isenção de R$ 20 mil).',
    tip: 'Lembre-se: os relatórios do SGI são um apoio gerencial — sempre valide com os informes oficiais da corretora e B3.',
    route: '/carteira/proventos',
    routeLabel: 'Ver Proventos',
    icon: CalendarClock,
  },
  {
    title: 'Catálogo, Comparador e IA',
    subtitle: 'Passo 6 de 7 · Pesquisa e Decisão',
    description:
      'Explore indicadores fundamentalistas de ativos no Catálogo, compare empresas lado a lado nas Ferramentas e utilize os resumos de IA para entender melhor sua diversificação e riscos.',
    tip: 'As análises de IA têm caráter educacional e informativo — nunca substituem sua própria análise.',
    route: '/carteira/ferramentas/comparador',
    routeLabel: 'Abrir Comparador',
    icon: Bot,
  },
  {
    title: 'Segurança e Ecossistema Integrado',
    subtitle: 'Passo 7 de 7 · Tudo pronto!',
    description:
      'Em Configurações você pode ativar a verificação em dois fatores (2FA/MFA), gerenciar sua conta e consultar os Termos. Pelo menu do usuário você também alterna rapidamente para o SG Finanças Pessoais (SGF).',
    tip: 'Pronto para começar! Clique em "Concluir Tour" para explorar o SGI livremente.',
    route: '/carteira/configuracoes',
    routeLabel: 'Ir para Configurações',
    icon: ShieldCheck,
  },
]

interface Props {
  open: boolean
  onClose: () => void
}

export default function SgiGuidedTourModal({ open, onClose }: Props) {
  const { user, setUser } = useAuth()
  const navigate = useNavigate()
  const [stepIndex, setStepIndex] = useState(0)
  const [saving, setSaving] = useState(false)

  if (!open) return null

  const step = SGI_TOUR_STEPS[stepIndex]
  const Icon = step.icon
  const isFirst = stepIndex === 0
  const isLast = stepIndex === SGI_TOUR_STEPS.length - 1
  const progressPct = Math.round(((stepIndex + 1) / SGI_TOUR_STEPS.length) * 100)

  const finishTour = async () => {
    setSaving(true)
    try {
      if (user && !user.tour_completed) {
        const { data } = await api.patch<User>('/users/me/tour', { completed: true })
        setUser(data)
      }
    } catch {
      // Best-effort: fecha o tour mesmo se houver instabilidade de rede
    } finally {
      setSaving(false)
      setStepIndex(0)
      onClose()
    }
  }

  const handleGoToRoute = () => {
    if (step.route) {
      navigate(step.route)
      onClose()
    }
  }

  return (
    <div
      className="fixed inset-0 z-[95] flex items-center justify-center p-4"
      style={{ background: 'rgba(6, 10, 18, 0.7)', backdropFilter: 'blur(3px)' }}
      role="dialog"
      aria-modal="true"
      aria-labelledby="sgi-tour-title"
    >
      <div
        className="w-full max-w-lg rounded-2xl border shadow-2xl overflow-hidden flex flex-col"
        style={{
          background: 'var(--color-surface)',
          borderColor: 'var(--color-border)',
        }}
      >
        {/* Barra de progresso */}
        <div className="h-1.5 w-full" style={{ background: 'var(--color-surface-offset)' }}>
          <div
            className="h-full transition-all duration-300"
            style={{ width: `${progressPct}%`, background: 'var(--color-primary)' }}
          />
        </div>

        {/* Cabeçalho */}
        <div className="px-5 pt-4 pb-2 flex items-center justify-between gap-2">
          <span
            className="inline-flex items-center gap-1.5 text-[11px] font-semibold px-2.5 py-1 rounded-full"
            style={{
              background: 'oklch(from var(--color-primary) l c h / 0.14)',
              color: 'var(--color-primary)',
            }}
          >
            <Compass size={12} />
            {step.subtitle}
          </span>

          <button
            type="button"
            onClick={finishTour}
            disabled={saving}
            aria-label="Pular tour"
            className="text-xs text-[var(--color-text-muted)] hover:text-[var(--color-text)] flex items-center gap-1 cursor-pointer bg-transparent border-0"
          >
            <span>Pular</span>
            <X size={15} />
          </button>
        </div>

        {/* Conteúdo */}
        <div className="px-5 py-4 flex flex-col gap-4">
          <div className="flex items-start gap-3.5">
            <div
              className="p-3 rounded-2xl shrink-0"
              style={{
                background: 'oklch(from var(--color-primary) l c h / 0.12)',
                color: 'var(--color-primary)',
              }}
            >
              <Icon size={24} />
            </div>
            <div>
              <h3 id="sgi-tour-title" className="text-base font-bold text-[var(--color-text)] m-0">
                {step.title}
              </h3>
              <p className="text-xs leading-relaxed text-[var(--color-text-muted)] mt-1.5 mb-0">
                {step.description}
              </p>
            </div>
          </div>

          <div
            className="rounded-xl p-3 border text-xs leading-relaxed"
            style={{
              background: 'var(--color-surface-offset)',
              borderColor: 'var(--color-divider)',
              color: 'var(--color-text)',
            }}
          >
            <strong style={{ color: 'var(--color-primary)' }}>Dica prática: </strong>
            {step.tip}
          </div>

          {step.route && step.routeLabel && (
            <div>
              <button
                type="button"
                onClick={handleGoToRoute}
                className="btn btn-secondary text-xs px-3 py-1.5"
              >
                {step.routeLabel} →
              </button>
            </div>
          )}
        </div>

        {/* Indicadores de passo + navegação */}
        <div
          className="px-5 py-3.5 border-t flex items-center justify-between gap-3"
          style={{
            borderColor: 'var(--color-divider)',
            background: 'var(--color-surface-offset)',
          }}
        >
          <div className="flex items-center gap-1.5">
            {SGI_TOUR_STEPS.map((_, idx) => (
              <button
                key={idx}
                type="button"
                onClick={() => setStepIndex(idx)}
                aria-label={`Ir para passo ${idx + 1}`}
                className="h-2 rounded-full transition-all border-0 cursor-pointer p-0"
                style={{
                  width: idx === stepIndex ? '18px' : '8px',
                  background:
                    idx === stepIndex ? 'var(--color-primary)' : 'var(--color-border)',
                }}
              />
            ))}
          </div>

          <div className="flex items-center gap-2">
            {!isFirst && (
              <button
                type="button"
                onClick={() => setStepIndex((i) => Math.max(0, i - 1))}
                className="btn btn-secondary text-xs px-3 py-1.5 flex items-center gap-1"
              >
                <ChevronLeft size={14} />
                Anterior
              </button>
            )}

            {!isLast ? (
              <button
                type="button"
                onClick={() => setStepIndex((i) => Math.min(SGI_TOUR_STEPS.length - 1, i + 1))}
                className="btn btn-primary text-xs px-4 py-1.5 flex items-center gap-1 font-semibold"
              >
                Próximo
                <ChevronRight size={14} />
              </button>
            ) : (
              <button
                type="button"
                onClick={finishTour}
                disabled={saving}
                className="btn btn-primary text-xs px-4 py-1.5 font-semibold"
              >
                {saving ? 'Salvando…' : 'Concluir Tour'}
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
