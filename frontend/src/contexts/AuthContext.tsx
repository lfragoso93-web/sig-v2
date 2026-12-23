import { createContext, useCallback, useContext, useState, useEffect, useMemo, ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import api from '@/services/api'
import { useTheme } from './ThemeContext'
import { useAuthStore } from '@/store/authStore'
import { useAppStore } from '@/store/appStore'

export interface User {
  id: number
  name: string
  email: string
  role: string
  avatar_url?: string | null
  theme_preference?: 'dark' | 'light'
  onboarding_completed?: boolean
  tour_completed?: boolean
  terms_accepted_at?: string | null
  terms_version?: string | null
  responsibility_accepted_at?: string | null
  responsibility_version?: string | null
  requires_legal_acceptance?: boolean
}

interface AuthContextData {
  user: User | null
  isLoading: boolean
  isAuthenticated: boolean
  login: (
    email: string,
    password: string
  ) => Promise<{ mfa_required?: boolean; mfa_token?: string } | void>
  loginWithTokens: (accessToken: string, refreshToken: string) => Promise<void>
  logout: () => void
  refreshUser: () => Promise<void>
  setUser: React.Dispatch<React.SetStateAction<User | null>>
}

const AuthContext = createContext<AuthContextData>({} as AuthContextData)

function clearAllTokens() {
  localStorage.removeItem('sig_token')
  localStorage.removeItem('sig_refresh')
  localStorage.removeItem('sig-auth')
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [isLoading, setIsLoading] = useState(true)
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { setTheme } = useTheme()
  const authToken = useAuthStore((s) => s.token)
  const authStoreLogin = useAuthStore((s) => s.login)
  const authStoreLogout = useAuthStore((s) => s.logout)
  const clearSelectedPortfolio = useAppStore((s) => s.clearSelectedPortfolio)

  const resetUserScopedState = useCallback(async () => {
    clearSelectedPortfolio()
    await queryClient.cancelQueries()
    queryClient.clear()
  }, [clearSelectedPortfolio, queryClient])

  const loadMe = useCallback(async (): Promise<User> => {
    const { data } = await api.get<User>('/users/me')
    setUser(data)
    setTheme(data.theme_preference ?? 'dark')
    return data
  }, [setTheme])

  // Hidratação inicial: carrega usuário se há token salvo.
  useEffect(() => {
    const token = authToken ?? localStorage.getItem('sig_token')
    if (!token) {
      setIsLoading(false)
      return
    }
    api.defaults.headers.common['Authorization'] = `Bearer ${token}`
    loadMe()
      .catch(() => {
        authStoreLogout()
        clearAllTokens()
        delete api.defaults.headers.common['Authorization']
        void resetUserScopedState()
      })
      .finally(() => setIsLoading(false))
  }, [])

  // login direto com tokens
  const loginWithTokens = useCallback(async (accessToken: string, refreshToken: string) => {
    await resetUserScopedState()
    setUser(null)

    localStorage.setItem('sig_token', accessToken)
    localStorage.setItem('sig_refresh', refreshToken)
    api.defaults.headers.common['Authorization'] = `Bearer ${accessToken}`

    const me = await loadMe()

    authStoreLogin(accessToken, {
      id: me.id,
      email: me.email,
      name: me.name,
      role: me.role,
      theme_preference: me.theme_preference,
    })

    // Navega conforme onboarding_completed
    if (!me.onboarding_completed) {
      navigate('/welcome', { replace: true })
    } else {
      navigate('/carteira', { replace: true })
    }
  }, [authStoreLogin, loadMe, navigate, resetUserScopedState])

  // login via email+senha — suporta desafio MFA ou login direto
  const login = useCallback(async (email: string, password: string) => {
    const { data: resp } = await api.post<{
      access_token?: string
      refresh_token?: string
      mfa_required?: boolean
      mfa_token?: string
    }>('/auth/login', { email, password })

    if (resp.mfa_required && resp.mfa_token) {
      return { mfa_required: true, mfa_token: resp.mfa_token }
    }

    if (resp.access_token && resp.refresh_token) {
      await loginWithTokens(resp.access_token, resp.refresh_token)
    }
  }, [loginWithTokens])

  const logout = useCallback(() => {
    clearAllTokens()
    delete api.defaults.headers.common['Authorization']
    authStoreLogout()
    setUser(null)
    void resetUserScopedState()
    try {
      navigate('/auth/login', { replace: true })
    } catch {
      window.location.replace('/auth/login')
    }
  }, [authStoreLogout, navigate, resetUserScopedState])

  const refreshUser = useCallback(async () => { await loadMe() }, [loadMe])

  const contextValue = useMemo(
    () => ({
      user,
      isLoading,
      isAuthenticated: !!user,
      login,
      loginWithTokens,
      logout,
      refreshUser,
      setUser,
    }),
    [user, isLoading, login, loginWithTokens, logout, refreshUser],
  )

  return (
    <AuthContext.Provider value={contextValue}>
      {children}
    </AuthContext.Provider>
  )
}

export const useAuth = () => useContext(AuthContext)
