import axios, { type AxiosRequestConfig } from 'axios'
import { useAuthStore } from '@/store/authStore'

const _raw = import.meta.env.VITE_API_URL
  ? import.meta.env.VITE_API_URL.replace(/\/$/, '')
  : ''

const BASE_URL = _raw.endsWith('/api/v1') ? _raw.slice(0, -7) : _raw

const DEFAULT_TIMEOUT_MS = 30_000
const LONG_RUNNING_TIMEOUT_MS = 90_000
const LONG_RUNNING_ROUTE_RE =
  /\/(ai-analysis|ask|comparison\/ai-analysis|import|admin\/(bootstrap|backup|dividends\/deduplicate)|rebuild)(\/|$|\?)/

const api = axios.create({
  baseURL: `${BASE_URL}/api/v1`,
  timeout: DEFAULT_TIMEOUT_MS,
  headers: { 'Content-Type': 'application/json' },
})

// Injeta token e ajusta timeout para rotas longas (IA/LLM com fallback, imports e admin)
api.interceptors.request.use((config) => {
  const token =
    useAuthStore.getState().token ?? localStorage.getItem('sig_token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  if (
    config.timeout === DEFAULT_TIMEOUT_MS &&
    typeof config.url === 'string' &&
    LONG_RUNNING_ROUTE_RE.test(config.url)
  ) {
    config.timeout = LONG_RUNNING_TIMEOUT_MS
  }
  return config
})

interface RetriableRequestConfig extends AxiosRequestConfig {
  _retry?: boolean
}

let refreshPromise: Promise<string | null> | null = null

async function tryRefreshAccessToken(): Promise<string | null> {
  const refreshToken = localStorage.getItem('sig_refresh')
  if (!refreshToken) return null

  if (!refreshPromise) {
    refreshPromise = axios
      .post<{ access_token?: string; refresh_token?: string }>(
        `${BASE_URL}/api/v1/auth/refresh`,
        { refresh_token: refreshToken },
        { timeout: 15_000, headers: { 'Content-Type': 'application/json' } }
      )
      .then((res) => {
        const nextAccess = res.data?.access_token
        const nextRefresh = res.data?.refresh_token
        if (!nextAccess || !nextRefresh) return null

        localStorage.setItem('sig_token', nextAccess)
        localStorage.setItem('sig_refresh', nextRefresh)
        api.defaults.headers.common['Authorization'] = `Bearer ${nextAccess}`
        useAuthStore.setState({ token: nextAccess, isAuthenticated: true })
        return nextAccess
      })
      .catch(() => null)
      .finally(() => {
        refreshPromise = null
      })
  }

  return refreshPromise
}

function forceLogoutRedirect() {
  useAuthStore.getState().logout()
  localStorage.removeItem('sig_token')
  localStorage.removeItem('sig_refresh')
  localStorage.removeItem('sig-auth')
  delete api.defaults.headers.common['Authorization']
  window.location.replace('/auth/login')
}

// Renovação silenciosa em 401 via refresh_token; logout apenas se refresh falhar
api.interceptors.response.use(
  (res) => res,
  async (err) => {
    const originalConfig = err.config as RetriableRequestConfig | undefined
    const url = originalConfig?.url ?? ''
    const isAuthBypassRoute =
      url.includes('/auth/login') ||
      url.includes('/auth/register') ||
      url.includes('/auth/refresh') ||
      url.includes('/auth/mfa/verify') ||
      url.includes('/public/')

    const currentPath = typeof window !== 'undefined' ? window.location.pathname : ''
    const isPublicPage =
      currentPath === '/' ||
      currentPath.startsWith('/ativos') ||
      currentPath.startsWith('/auth')

    if (err.response?.status === 401 && !isAuthBypassRoute && !isPublicPage && originalConfig) {
      if (!originalConfig._retry) {
        originalConfig._retry = true
        const newAccessToken = await tryRefreshAccessToken()
        if (newAccessToken) {
          originalConfig.headers = {
            ...originalConfig.headers,
            Authorization: `Bearer ${newAccessToken}`,
          }
          return api(originalConfig)
        }
      }
      forceLogoutRedirect()
    }
    return Promise.reject(err)
  }
)

export { api }
export default api
