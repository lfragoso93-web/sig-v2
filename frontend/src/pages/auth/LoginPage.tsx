import { useState } from 'react'
import { z } from 'zod'
import { useAuth } from '@/contexts/AuthContext'
import { ShieldCheck, ArrowLeft, LogIn, UserPlus } from 'lucide-react'
import { getApiValidationErrorMessage } from '@/utils/apiError'
import api from '@/services/api'

const loginEmailSchema = z.string().trim().email('E-mail inválido')

export const loginSchema = z.object({
  email:    loginEmailSchema,
  password: z.string().min(6, 'Mínimo 6 caracteres'),
})

export default function LoginPage() {
  const { loginWithTokens } = useAuth()
  const [apiError, setApiError] = useState('')

  // Estado para fluxo MFA (2FA TOTP)
  const [mfaToken, setMfaToken] = useState<string | null>(null)
  const [mfaCode, setMfaCode] = useState('')
  const [isVerifyingMfa, setIsVerifyingMfa] = useState(false)

  const isStaging = window.location.hostname.includes('staging')
  const authBaseUrl = isStaging
    ? 'https://auth-staging.lfconsultoria.dpdns.org'
    : 'https://auth.lfconsultoria.dpdns.org'
  const sgiLoginUrl = isStaging
    ? 'https://sgi-staging.lfconsultoria.dpdns.org/api/v1/auth/oidc/login'
    : 'https://sgi.lfconsultoria.dpdns.org/api/v1/auth/oidc/login'
  const signupUrl = `${authBaseUrl}/if/flow/cadastro-sgi/?next=${encodeURIComponent(sgiLoginUrl)}`

  const handleVerifyMfa = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!mfaToken || !mfaCode.trim()) return
    setApiError('')
    setIsVerifyingMfa(true)
    try {
      const { data } = await api.post<{
        access_token: string
        refresh_token: string
      }>('/auth/mfa/verify', {
        mfa_token: mfaToken,
        code: mfaCode.trim(),
      })
      await loginWithTokens(data.access_token, data.refresh_token)
    } catch (err: unknown) {
      setApiError(
        getApiValidationErrorMessage(
          err,
          'Código de verificação incorreto ou expirado.'
        )
      )
    } finally {
      setIsVerifyingMfa(false)
    }
  }

  // ── Tela do desafio de MFA ──────────────────────────────────────────────
  if (mfaToken) {
    return (
      <form
        onSubmit={handleVerifyMfa}
        style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}
      >
        <div style={{ marginBottom: '0.25rem' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.25rem' }}>
            <ShieldCheck size={20} style={{ color: 'var(--color-primary)' }} />
            <h2
              style={{
                fontSize: 'var(--text-lg)',
                fontWeight: 650,
                color: 'var(--color-text)',
                margin: 0,
                letterSpacing: '-0.01em',
              }}
            >
              Verificação em Duas Etapas
            </h2>
          </div>
          <p
            style={{
              fontSize: 'var(--text-xs)',
              color: 'var(--color-text-muted)',
              margin: '0.25rem 0 0',
            }}
          >
            Insira o código de 6 dígitos gerado pelo seu app autenticador ou um código de recuperação.
          </p>
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: '0.375rem' }}>
          <label style={{ fontSize: 'var(--text-xs)', fontWeight: 500, color: 'var(--color-text-muted)' }}>
            Código de Verificação
          </label>
          <input
            type="text"
            autoFocus
            autoComplete="one-time-code"
            placeholder="000000"
            maxLength={12}
            className="input w-full text-center tracking-widest text-lg font-mono"
            value={mfaCode}
            onChange={(e) => setMfaCode(e.target.value)}
          />
        </div>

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
          disabled={isVerifyingMfa || !mfaCode.trim()}
          className="btn btn-primary w-full"
          style={{ fontWeight: 600, marginTop: '0.25rem' }}
        >
          {isVerifyingMfa ? 'Validando…' : 'Confirmar e Entrar'}
        </button>

        <button
          type="button"
          onClick={() => {
            setMfaToken(null)
            setMfaCode('')
            setApiError('')
          }}
          className="btn btn-ghost w-full"
          style={{
            fontSize: 'var(--text-xs)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            gap: '0.375rem',
            color: 'var(--color-text-muted)',
          }}
        >
          <ArrowLeft size={14} /> Voltar para o login
        </button>
      </form>
    )
  }

  // ── Tela padrão de login ────────────────────────────────────────────────
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
      <div style={{ marginBottom: '0.25rem' }}>
        <h2 style={{ fontSize: 'var(--text-lg)', fontWeight: 650, color: 'var(--color-text)', margin: 0, letterSpacing: '-0.01em' }}>
          Acesso Unificado
        </h2>
        <p style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)', margin: '0.25rem 0 0' }}>
          Entre com sua conta do Gerenciador de Sistemas (e-mail, senha, Google ou 2FA) para acessar suas carteiras.
        </p>
      </div>

      <a
        href="/api/v1/auth/oidc/login"
        className="btn btn-primary w-full"
        style={{ textDecoration: 'none', justifyContent: 'center', fontWeight: 600, display: 'inline-flex', alignItems: 'center', gap: '0.5rem' }}
      >
        <LogIn size={16} />
        Entrar com Gerenciador de Sistemas
      </a>

      <a
        href={signupUrl}
        className="btn btn-secondary w-full"
        style={{ textDecoration: 'none', justifyContent: 'center', display: 'inline-flex', alignItems: 'center', gap: '0.5rem' }}
      >
        <UserPlus size={15} />
        Criar nova conta
      </a>

      <p style={{ fontSize: 'var(--text-xs)', textAlign: 'center', color: 'var(--color-text-muted)', margin: 0 }}>
        Seus investimentos e histórico são preservados automaticamente pelo seu e-mail.
      </p>
    </div>
  )
}
