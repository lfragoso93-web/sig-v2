import { useState, useRef, UIEvent } from 'react'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { Link } from 'react-router-dom'
import { Eye, EyeOff, FileText, CheckCircle2, AlertCircle, ShieldAlert } from 'lucide-react'
import api from '@/services/api'
import { getApiValidationErrorMessage } from '@/utils/apiError'
import { useAuth } from '@/contexts/AuthContext'
import { PASSWORD_POLICY_HELP, isStrongPassword } from '@/utils/passwordPolicy'
import GoogleLoginButton, { useGoogleOAuthEnabled } from '@/components/auth/GoogleLoginButton'
import Modal from '@/components/ui/Modal'
import {
  SGI_RESPONSIBILITY_VERSION,
  SGI_TERMS_VERSION,
  SgiResponsibilityTermContent,
  SgiTermsOfUseContent,
} from '@/components/legal/SgiLegalDocuments'

const schema = z.object({
  name: z.string().min(2, 'Nome deve ter pelo menos 2 caracteres'),
  email: z.string().email('E-mail inválido'),
  password: z.string().refine(isStrongPassword, {
    message: PASSWORD_POLICY_HELP,
  }),
  confirm: z.string(),
  acceptedTerms: z.literal(true, {
    message: 'Você precisa ler e aceitar o Termo de Uso para continuar',
  }),
  acceptedResponsibility: z.literal(true, {
    message: 'Você precisa ler e aceitar o Termo de Responsabilidades para continuar',
  }),
}).refine(d => d.password === d.confirm, {
  message: 'As senhas não coincidem',
  path: ['confirm'],
})
type FormData = z.infer<typeof schema>

export function EulaContent() {
  return (
    <div className="flex flex-col gap-6">
      <SgiTermsOfUseContent />
      <hr className="border-[var(--color-divider)]" />
      <SgiResponsibilityTermContent />
    </div>
  )
}

export default function RegisterPage() {
  const { loginWithTokens } = useAuth()
  const googleOAuthEnabled = useGoogleOAuthEnabled()
  const [showPass, setShowPass] = useState(false)
  const [modalDoc, setModalDoc] = useState<'terms' | 'responsibility' | null>(null)
  const [scrolledTerms, setScrolledTerms] = useState(false)
  const [scrolledResp, setScrolledResp] = useState(false)
  const [apiError, setApiError] = useState('')

  const scrollRef = useRef<HTMLDivElement>(null)

  const {
    register,
    handleSubmit,
    setValue,
    watch,
    formState: { errors, isSubmitting },
  } = useForm<FormData>({
    resolver: zodResolver(schema),
    defaultValues: {
      acceptedTerms: undefined as unknown as true,
      acceptedResponsibility: undefined as unknown as true,
    },
  })

  const acceptedTerms = watch('acceptedTerms')
  const acceptedResponsibility = watch('acceptedResponsibility')
  const bothAccepted = Boolean(acceptedTerms && acceptedResponsibility)

  const handleScroll = (e: UIEvent<HTMLDivElement>) => {
    const { scrollTop, scrollHeight, clientHeight } = e.currentTarget
    if (scrollHeight - scrollTop - clientHeight < 20) {
      if (modalDoc === 'terms') setScrolledTerms(true)
      if (modalDoc === 'responsibility') setScrolledResp(true)
    }
  }

  const handleAcceptInModal = () => {
    if (modalDoc === 'terms') {
      setValue('acceptedTerms', true, { shouldValidate: true })
    } else if (modalDoc === 'responsibility') {
      setValue('acceptedResponsibility', true, { shouldValidate: true })
    }
    setModalDoc(null)
  }

  const onSubmit = async (data: FormData) => {
    setApiError('')
    try {
      const { data: tokens } = await api.post<{
        access_token: string
        refresh_token: string
      }>('/auth/register', {
        name: data.name,
        email: data.email,
        password: data.password,
        accepted_terms: true,
        accepted_responsibility: true,
        terms_version: SGI_TERMS_VERSION,
        responsibility_version: SGI_RESPONSIBILITY_VERSION,
      })
      await loginWithTokens(tokens.access_token, tokens.refresh_token)
    } catch (e: unknown) {
      setApiError(getApiValidationErrorMessage(e, 'Erro ao criar conta. Tente novamente.'))
    }
  }

  const fieldGap: React.CSSProperties = { display: 'flex', flexDirection: 'column', gap: '0.375rem' }
  const labelStyle: React.CSSProperties = { fontSize: 'var(--text-xs)', fontWeight: 500, color: 'var(--color-text-muted)' }
  const errStyle: React.CSSProperties = { fontSize: 'var(--text-xs)', color: 'var(--color-error, var(--color-notification))', margin: 0 }

  return (
    <>
      <form onSubmit={handleSubmit(onSubmit)} style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
        <div style={{ marginBottom: '0.25rem' }}>
          <h2 style={{ fontSize: 'var(--text-lg)', fontWeight: 650, color: 'var(--color-text)', margin: 0, letterSpacing: '-0.01em' }}>
            Criar conta
          </h2>
          <p style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)', margin: '0.25rem 0 0' }}>
            Preencha os dados para se cadastrar
          </p>
        </div>

        {/* Google OAuth */}
        {googleOAuthEnabled && (
          <>
            <GoogleLoginButton label="Cadastrar com o Google" onError={(msg) => setApiError(msg)} />
            <p style={{ fontSize: '11px', color: 'var(--color-text-muted)', margin: '-0.5rem 0 0', textAlign: 'center' }}>
              Ao entrar com o Google pela primeira vez, você também lerá e aceitará os Termos de Uso e Responsabilidades.
            </p>

            <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', margin: '0.125rem 0' }}>
              <div style={{ flex: 1, height: '1px', background: 'var(--color-divider)' }} />
              <span style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)' }}>ou</span>
              <div style={{ flex: 1, height: '1px', background: 'var(--color-divider)' }} />
            </div>
          </>
        )}

        {/* Nome */}
        <div style={fieldGap}>
          <label style={labelStyle}>Nome</label>
          <input
            type="text"
            autoComplete="name"
            placeholder="Seu nome completo"
            className={errors.name ? 'input-error' : 'input'}
            {...register('name')}
          />
          {errors.name && <p style={errStyle}>{errors.name.message}</p>}
        </div>

        {/* E-mail */}
        <div style={fieldGap}>
          <label style={labelStyle}>E-mail</label>
          <input
            type="email"
            autoComplete="email"
            placeholder="seu@email.com"
            className={errors.email ? 'input-error' : 'input'}
            {...register('email')}
          />
          {errors.email && <p style={errStyle}>{errors.email.message}</p>}
        </div>

        {/* Senha */}
        <div style={fieldGap}>
          <label style={labelStyle}>Senha</label>
          <div style={{ position: 'relative' }}>
            <input
              type={showPass ? 'text' : 'password'}
              autoComplete="new-password"
              placeholder="Minimo 10 caracteres"
              className={errors.password ? 'input-error' : 'input'}
              style={{ paddingRight: '2.5rem' }}
              {...register('password')}
            />
            <button
              type="button"
              onClick={() => setShowPass(p => !p)}
              style={{
                position: 'absolute',
                right: '0.75rem',
                top: '50%',
                transform: 'translateY(-50%)',
                background: 'none',
                border: 'none',
                cursor: 'pointer',
                padding: 0,
                color: 'var(--color-text-muted)',
                display: 'flex',
                alignItems: 'center',
              }}
              aria-label={showPass ? 'Ocultar senha' : 'Mostrar senha'}
            >
              {showPass ? <EyeOff size={15} /> : <Eye size={15} />}
            </button>
          </div>
          <p style={{ ...errStyle, color: errors.password ? errStyle.color : 'var(--color-text-muted)' }}>
            {errors.password?.message ?? PASSWORD_POLICY_HELP}
          </p>
        </div>

        {/* Confirmar senha */}
        <div style={fieldGap}>
          <label style={labelStyle}>Confirmar senha</label>
          <input
            type={showPass ? 'text' : 'password'}
            autoComplete="new-password"
            placeholder="Repita a senha"
            className={errors.confirm ? 'input-error' : 'input'}
            {...register('confirm')}
          />
          {errors.confirm && <p style={errStyle}>{errors.confirm.message}</p>}
        </div>

        {/* ── Box de Leitura Obrigatória e Aceite dos 2 Termos ── */}
        <div
          style={{
            borderRadius: 'var(--radius-md)',
            border: `1px solid ${
              errors.acceptedTerms || errors.acceptedResponsibility
                ? 'oklch(from var(--color-notification) l c h / 0.5)'
                : bothAccepted
                ? 'oklch(from var(--color-success) l c h / 0.4)'
                : 'var(--color-border)'
            }`,
            background: bothAccepted
              ? 'oklch(from var(--color-success) l c h / 0.05)'
              : 'var(--color-surface-offset)',
            padding: '0.75rem',
            display: 'flex',
            flexDirection: 'column',
            gap: '0.6rem',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
            <span style={{ fontSize: 'var(--text-xs)', fontWeight: 600, color: 'var(--color-text)', display: 'flex', alignItems: 'center', gap: '0.375rem' }}>
              <FileText size={14} style={{ color: 'var(--color-primary)' }} />
              Termo de Uso e Termo de Responsabilidades
            </span>
            {bothAccepted && (
              <span className="flex items-center gap-1 text-[11px] font-semibold text-[var(--color-success)]">
                <CheckCircle2 size={12} /> Ambos aceitos
              </span>
            )}
          </div>

          <p style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)', lineHeight: 1.4, margin: 0 }}>
            Abra, leia integralmente e aceite os dois documentos abaixo para criar sua conta.
          </p>

          <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '0.5rem' }}>
            <button
              type="button"
              onClick={() => setModalDoc('terms')}
              className="btn btn-secondary text-xs py-1.5 px-3 flex items-center gap-1.5"
              style={{ fontWeight: 600 }}
            >
              <FileText size={13} />
              {acceptedTerms ? '1. Termo de Uso ✓' : '1. Ler Termo de Uso'}
            </button>

            <button
              type="button"
              onClick={() => setModalDoc('responsibility')}
              className="btn btn-secondary text-xs py-1.5 px-3 flex items-center gap-1.5"
              style={{ fontWeight: 600 }}
            >
              <ShieldAlert size={13} />
              {acceptedResponsibility ? '2. Termo de Responsabilidades ✓' : '2. Ler Termo de Responsabilidades'}
            </button>
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.35rem', marginTop: '0.15rem' }}>
            <label style={{ display: 'flex', alignItems: 'center', gap: '0.375rem', cursor: scrolledTerms || acceptedTerms ? 'pointer' : 'not-allowed', opacity: scrolledTerms || acceptedTerms ? 1 : 0.6 }}>
              <input
                type="checkbox"
                disabled={!scrolledTerms && !acceptedTerms}
                style={{ accentColor: 'var(--color-primary)' }}
                {...register('acceptedTerms')}
              />
              <span style={{ fontSize: '11px', color: 'var(--color-text)' }}>
                Aceito o Termo de Uso (v{SGI_TERMS_VERSION})
              </span>
            </label>

            <label style={{ display: 'flex', alignItems: 'center', gap: '0.375rem', cursor: scrolledResp || acceptedResponsibility ? 'pointer' : 'not-allowed', opacity: scrolledResp || acceptedResponsibility ? 1 : 0.6 }}>
              <input
                type="checkbox"
                disabled={!scrolledResp && !acceptedResponsibility}
                style={{ accentColor: 'var(--color-primary)' }}
                {...register('acceptedResponsibility')}
              />
              <span style={{ fontSize: '11px', color: 'var(--color-text)' }}>
                Aceito o Termo de Responsabilidades (v{SGI_RESPONSIBILITY_VERSION})
              </span>
            </label>
          </div>
        </div>

        {(errors.acceptedTerms || errors.acceptedResponsibility) && (
          <p style={{ ...errStyle, marginTop: '-0.5rem' }}>
            {errors.acceptedTerms?.message || errors.acceptedResponsibility?.message}
          </p>
        )}

        {/* Erro de API */}
        {apiError && (
          <div
            style={{
              fontSize: 'var(--text-xs)',
              color: 'var(--color-notification)',
              background: 'oklch(from var(--color-notification) l c h / 0.08)',
              border: '1px solid oklch(from var(--color-notification) l c h / 0.2)',
              borderRadius: 'var(--radius-md)',
              padding: '0.5rem 0.75rem',
            }}
          >
            {apiError}
          </div>
        )}

        <button
          type="submit"
          disabled={isSubmitting || !bothAccepted}
          className="btn btn-primary w-full"
          style={{
            fontWeight: 600,
            marginTop: '0.25rem',
            opacity: !bothAccepted ? 0.5 : 1,
            transition: 'opacity 0.2s',
          }}
        >
          {isSubmitting ? 'Criando conta…' : 'Criar conta'}
        </button>

        <p style={{ fontSize: 'var(--text-xs)', textAlign: 'center', color: 'var(--color-text-muted)', margin: 0 }}>
          Já tem conta?{' '}
          <Link to="/login" style={{ color: 'var(--color-primary)', textDecoration: 'none', fontWeight: 500 }}>
            Entrar
          </Link>
        </p>
      </form>

      {/* Modal com scroll obrigatório para leitura do Termo selecionado */}
      <Modal
        open={modalDoc !== null}
        title={
          modalDoc === 'responsibility'
            ? 'Termo de Responsabilidades — SGI'
            : 'Termo de Uso — SGI'
        }
        onClose={() => setModalDoc(null)}
      >
        {(() => {
          const isResp = modalDoc === 'responsibility'
          const canAcceptCurrent = isResp
            ? scrolledResp || Boolean(acceptedResponsibility)
            : scrolledTerms || Boolean(acceptedTerms)
          return (
            <div className="flex flex-col gap-4">
              {!canAcceptCurrent && (
                <div className="flex items-center gap-2 px-3 py-2 rounded-lg bg-[oklch(from_var(--color-primary)_l_c_h_/_0.08)] border border-[oklch(from_var(--color-primary)_l_c_h_/_0.2)] text-xs text-[var(--color-primary)]">
                  <AlertCircle size={14} className="shrink-0" />
                  <span>Role o texto até o final para habilitar o botão de aceite.</span>
                </div>
              )}

              <div
                ref={scrollRef}
                onScroll={handleScroll}
                className="overflow-y-auto max-h-[55vh] pr-2 border rounded-lg p-3 bg-[var(--color-surface)] border-[var(--color-divider)]"
                style={{ scrollbarWidth: 'thin' }}
              >
                {isResp ? <SgiResponsibilityTermContent /> : <SgiTermsOfUseContent />}
              </div>

              <div className="flex items-center justify-between pt-2 border-t border-[var(--color-divider)]">
                <span className="text-[11px] text-[var(--color-text-muted)]">
                  {canAcceptCurrent
                    ? '✓ Leitura completa registrada'
                    : 'Por favor, role até o fim do documento'}
                </span>
                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={() => setModalDoc(null)}
                    className="btn btn-secondary text-xs px-3 py-1.5"
                  >
                    Fechar
                  </button>
                  <button
                    type="button"
                    onClick={handleAcceptInModal}
                    disabled={!canAcceptCurrent}
                    className="btn btn-primary text-xs px-4 py-1.5 disabled:opacity-40"
                  >
                    {isResp ? 'Li e Aceito as Responsabilidades' : 'Li e Aceito o Termo de Uso'}
                  </button>
                </div>
              </div>
            </div>
          )
        })()}
      </Modal>
    </>
  )
}
