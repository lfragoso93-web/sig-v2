import { useState } from 'react'
import { CheckCircle2, FileText, LogOut, ShieldAlert, ShieldCheck, X } from 'lucide-react'
import api from '@/services/api'
import { useAuth, User } from '@/contexts/AuthContext'
import {
  SGI_RESPONSIBILITY_VERSION,
  SGI_TERMS_VERSION,
  SgiResponsibilityTermContent,
  SgiTermsOfUseContent,
} from './SgiLegalDocuments'

interface Props {
  open: boolean
  mode: 'blocking' | 'view'
  onClose?: () => void
}

export default function LegalAcceptanceModal({ open, mode, onClose }: Props) {
  const { user, setUser, logout } = useAuth()
  const [activeTab, setActiveTab] = useState<'terms' | 'responsibility'>('terms')
  const [acceptedTerms, setAcceptedTerms] = useState(false)
  const [acceptedResponsibility, setAcceptedResponsibility] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')

  if (!open) return null

  const isBlocking = mode === 'blocking'
  const canConfirm = acceptedTerms && acceptedResponsibility && !submitting

  const handleConfirm = async () => {
    if (!canConfirm) return
    setSubmitting(true)
    setError('')
    try {
      const { data } = await api.post<User>('/users/me/legal-acceptance', {
        accepted_terms: true,
        accepted_responsibility: true,
        terms_version: SGI_TERMS_VERSION,
        responsibility_version: SGI_RESPONSIBILITY_VERSION,
      })
      setUser(data)
      onClose?.()
    } catch {
      setError('Não foi possível registrar seu aceite agora. Tente novamente.')
    } finally {
      setSubmitting(false)
    }
  }

  const formatAcceptedDate = (iso?: string | null) => {
    if (!iso) return null
    try {
      return new Date(iso).toLocaleString('pt-BR', {
        dateStyle: 'short',
        timeStyle: 'short',
      })
    } catch {
      return iso
    }
  }

  return (
    <div
      className="fixed inset-0 z-[100] flex items-center justify-center p-4"
      style={{ background: 'rgba(6, 10, 18, 0.78)', backdropFilter: 'blur(4px)' }}
      role="dialog"
      aria-modal="true"
      aria-labelledby="sgi-legal-modal-title"
    >
      <div
        className="w-full max-w-2xl rounded-2xl border shadow-2xl flex flex-col overflow-hidden"
        style={{
          background: 'var(--color-surface)',
          borderColor: 'var(--color-border)',
          maxHeight: '90vh',
        }}
      >
        {/* Cabeçalho */}
        <div
          className="px-5 py-4 border-b flex items-start justify-between gap-3"
          style={{
            borderColor: 'var(--color-divider)',
            background: 'var(--color-surface-offset)',
          }}
        >
          <div className="flex items-start gap-3">
            <div
              className="p-2 rounded-xl shrink-0"
              style={{
                background: 'oklch(from var(--color-primary) l c h / 0.14)',
                color: 'var(--color-primary)',
              }}
            >
              <ShieldCheck size={20} />
            </div>
            <div>
              <h2
                id="sgi-legal-modal-title"
                className="text-base font-bold text-[var(--color-text)] m-0"
              >
                {isBlocking
                  ? 'Aceite Obrigatório — Termo de Uso e Responsabilidades'
                  : 'Termo de Uso e Termo de Responsabilidades'}
              </h2>
              <p className="text-xs text-[var(--color-text-muted)] mt-0.5 mb-0">
                {isBlocking
                  ? 'Antes de iniciar no SG Investimentos, leia e aceite os dois documentos abaixo (aplicável a login local, Google e SSO).'
                  : 'Consulte os documentos vigentes e o registro do seu aceite.'}
              </p>
            </div>
          </div>

          {!isBlocking && onClose && (
            <button
              type="button"
              onClick={onClose}
              aria-label="Fechar"
              className="p-1.5 rounded-lg text-[var(--color-text-muted)] hover:text-[var(--color-text)] cursor-pointer border-0 bg-transparent"
            >
              <X size={18} />
            </button>
          )}
        </div>

        {/* Abas dos 2 documentos */}
        <div
          className="px-5 pt-3 flex gap-2 border-b"
          style={{ borderColor: 'var(--color-divider)' }}
        >
          <button
            type="button"
            onClick={() => setActiveTab('terms')}
            className="px-3.5 py-2 text-xs font-semibold rounded-t-lg border-b-2 transition-colors flex items-center gap-1.5 cursor-pointer bg-transparent"
            style={{
              borderBottomColor: activeTab === 'terms' ? 'var(--color-primary)' : 'transparent',
              color: activeTab === 'terms' ? 'var(--color-primary)' : 'var(--color-text-muted)',
            }}
          >
            <FileText size={14} />
            1. Termo de Uso
            {isBlocking && acceptedTerms && (
              <CheckCircle2 size={13} style={{ color: 'var(--color-success)' }} />
            )}
          </button>

          <button
            type="button"
            onClick={() => setActiveTab('responsibility')}
            className="px-3.5 py-2 text-xs font-semibold rounded-t-lg border-b-2 transition-colors flex items-center gap-1.5 cursor-pointer bg-transparent"
            style={{
              borderBottomColor:
                activeTab === 'responsibility' ? 'var(--color-primary)' : 'transparent',
              color:
                activeTab === 'responsibility' ? 'var(--color-primary)' : 'var(--color-text-muted)',
            }}
          >
            <ShieldAlert size={14} />
            2. Termo de Responsabilidades
            {isBlocking && acceptedResponsibility && (
              <CheckCircle2 size={13} style={{ color: 'var(--color-success)' }} />
            )}
          </button>
        </div>

        {/* Conteúdo rolável */}
        <div
          className="p-5 overflow-y-auto flex-1"
          style={{ scrollbarWidth: 'thin' }}
        >
          {activeTab === 'terms' ? <SgiTermsOfUseContent /> : <SgiResponsibilityTermContent />}
        </div>

        {/* Rodapé */}
        <div
          className="px-5 py-4 border-t flex flex-col gap-3"
          style={{
            borderColor: 'var(--color-divider)',
            background: 'var(--color-surface-offset)',
          }}
        >
          {isBlocking ? (
            <>
              <div className="flex flex-col gap-2">
                <label className="flex items-start gap-2.5 text-xs text-[var(--color-text)] cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={acceptedTerms}
                    onChange={(e) => setAcceptedTerms(e.target.checked)}
                    style={{ accentColor: 'var(--color-primary)', marginTop: '2px' }}
                  />
                  <span>
                    Li e aceito integralmente o <strong>Termo de Uso</strong> do SG Investimentos (v{SGI_TERMS_VERSION}).
                  </span>
                </label>

                <label className="flex items-start gap-2.5 text-xs text-[var(--color-text)] cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={acceptedResponsibility}
                    onChange={(e) => setAcceptedResponsibility(e.target.checked)}
                    style={{ accentColor: 'var(--color-primary)', marginTop: '2px' }}
                  />
                  <span>
                    Li e aceito integralmente o <strong>Termo de Responsabilidades</strong> e isenção (v{SGI_RESPONSIBILITY_VERSION}).
                  </span>
                </label>
              </div>

              {error && (
                <p className="text-xs m-0" style={{ color: 'var(--color-notification)' }}>
                  {error}
                </p>
              )}

              <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                <button
                  type="button"
                  onClick={logout}
                  className="btn btn-secondary text-xs px-3 py-2 flex items-center gap-1.5"
                >
                  <LogOut size={13} />
                  Recusar e sair
                </button>

                <div className="flex items-center gap-2">
                  {activeTab === 'terms' && (
                    <button
                      type="button"
                      onClick={() => setActiveTab('responsibility')}
                      className="btn btn-secondary text-xs px-3 py-2"
                    >
                      Ler Termo de Responsabilidades →
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={handleConfirm}
                    disabled={!canConfirm}
                    className="btn btn-primary text-xs px-4 py-2 font-semibold disabled:opacity-45"
                  >
                    {submitting ? 'Registrando aceite…' : 'Confirmar Aceite e Continuar'}
                  </button>
                </div>
              </div>
            </>
          ) : (
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="text-[var(--color-text-muted)]">
                {user?.terms_accepted_at ? (
                  <span className="inline-flex items-center gap-1.5 text-[var(--color-success)] font-medium">
                    <CheckCircle2 size={14} />
                    Aceito em {formatAcceptedDate(user.terms_accepted_at)} (v{user.terms_version || SGI_TERMS_VERSION})
                  </span>
                ) : (
                  <span>Aceite pendente de registro.</span>
                )}
              </div>
              {onClose && (
                <button
                  type="button"
                  onClick={onClose}
                  className="btn btn-primary text-xs px-4 py-1.5"
                >
                  Fechar
                </button>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
