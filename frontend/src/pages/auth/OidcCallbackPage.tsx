import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { AlertCircle, ArrowLeft, Loader2, ShieldCheck } from 'lucide-react'
import { useAuth } from '@/contexts/AuthContext'
import api from '@/services/api'
import { getApiValidationErrorMessage } from '@/utils/apiError'

type OidcExchangePayload = {
  access_token?: string
  refresh_token?: string
  mfa_required?: boolean
  mfa_token?: string
}

const inFlightExchanges = new Map<string, Promise<OidcExchangePayload>>()

function exchangeCodeOnce(code: string): Promise<OidcExchangePayload> {
  const existing = inFlightExchanges.get(code)
  if (existing) return existing
  const promise = api
    .post<OidcExchangePayload>('/auth/oidc/exchange', { code })
    .then((res) => res.data)
    .finally(() => {
      inFlightExchanges.delete(code)
    })
  inFlightExchanges.set(code, promise)
  return promise
}

export default function OidcCallbackPage() {
  const [searchParams] = useSearchParams()
  const { loginWithTokens } = useAuth()

  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [mfaToken, setMfaToken] = useState<string | null>(null)
  const [mfaCode, setMfaCode] = useState('')
  const [isVerifyingMfa, setIsVerifyingMfa] = useState(false)

  const code = searchParams.get('code')

  useEffect(() => {
    if (!code) {
      setError('Código de autenticação ausente ou inválido.')
      setLoading(false)
      return
    }

    let isMounted = true
    const runExchange = async () => {
      try {
        const data = await exchangeCodeOnce(code)

        if (!isMounted) return

        if (data.mfa_required && data.mfa_token) {
          setMfaToken(data.mfa_token)
          setLoading(false)
          return
        }

        if (data.access_token && data.refresh_token) {
          await loginWithTokens(data.access_token, data.refresh_token)
        } else {
          setError('Resposta de autenticação inválida.')
          setLoading(false)
        }
      } catch (err: unknown) {
        if (!isMounted) return
        setError(
          getApiValidationErrorMessage(
            err,
            'Falha ao concluir acesso único. Tente entrar novamente.'
          )
        )
        setLoading(false)
      }
    }

    void runExchange()
    return () => {
      isMounted = false
    }
  }, [code, loginWithTokens])

  const handleVerifyMfa = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!mfaToken || !mfaCode.trim()) return
    setError(null)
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
      setError(
        getApiValidationErrorMessage(
          err,
          'Código de verificação incorreto ou expirado.'
        )
      )
    } finally {
      setIsVerifyingMfa(false)
    }
  }

  if (mfaToken) {
    return (
      <form
        onSubmit={handleVerifyMfa}
        style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}
      >
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.25rem' }}>
            <ShieldCheck size={20} style={{ color: 'var(--color-primary)' }} />
            <h2 style={{ fontSize: 'var(--text-lg)', fontWeight: 650, color: 'var(--color-text)', margin: 0 }}>
              Verificação em duas etapas
            </h2>
          </div>
          <p style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)', margin: 0 }}>
            Digite o código de 6 dígitos do seu aplicativo autenticador ou um código de backup.
          </p>
        </div>

        <input
          type="text"
          inputMode="numeric"
          autoFocus
          required
          placeholder="000000"
          className="input"
          value={mfaCode}
          onChange={(e) => setMfaCode(e.target.value)}
        />

        {error && (
          <div style={{ fontSize: 'var(--text-xs)', color: 'var(--color-notification)' }}>
            {error}
          </div>
        )}

        <button type="submit" disabled={isVerifyingMfa} className="btn btn-primary" style={{ width: '100%' }}>
          {isVerifyingMfa ? 'Verificando...' : 'Confirmar acesso'}
        </button>
      </form>
    )
  }

  if (loading) {
    return (
      <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '0.75rem', padding: '1.5rem 0' }}>
        <Loader2 size={24} className="animate-spin" style={{ color: 'var(--color-primary)' }} />
        <p style={{ fontSize: 'var(--text-sm)', color: 'var(--color-text-muted)', margin: 0 }}>
          Validando seu acesso único...
        </p>
      </div>
    )
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', color: 'var(--color-notification)' }}>
        <AlertCircle size={18} />
        <span style={{ fontSize: 'var(--text-sm)', fontWeight: 600 }}>Não foi possível concluir o acesso</span>
      </div>
      <p style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)', margin: 0 }}>{error}</p>
      <Link to="/auth/login" className="btn btn-secondary" style={{ width: '100%', textDecoration: 'none' }}>
        <ArrowLeft size={14} />
        Voltar para o login
      </Link>
    </div>
  )
}
