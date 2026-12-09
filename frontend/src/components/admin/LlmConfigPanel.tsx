import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  ExternalLink,
  Eye,
  EyeOff,
  KeyRound,
  Loader2,
  Play,
  Save,
  Sparkles,
  Trash2,
} from 'lucide-react'
import api from '@/services/api'

export interface LlmProviderItem {
  provider_id: string
  display_name: string
  description: string
  pricing_tier: 'free_tier' | 'paid' | string
  default_model: string
  selected_model: string
  available_models: string[]
  is_enabled: boolean
  has_api_key_configured: boolean
  api_key_source: 'database' | 'env' | 'none' | string
  api_key_masked: string | null
  status: string
  last_health_check_at: string | null
  last_error_message: string | null
  doc_url: string | null
}

export interface LlmTelemetry {
  total_calls: number
  cache_hits: number
  successes: number
  fallbacks: number
  avg_latency_ms: number
  errors_by_provider: Record<string, number>
  last_error_by_provider: Record<string, string>
  last_success_provider: string | null
  last_success_model: string | null
  last_success_at: string | null
}

export interface LlmConfigResponse {
  active_provider: string
  effective_provider: string
  providers: LlmProviderItem[]
  telemetry?: LlmTelemetry | null
}

interface LlmTestResult {
  provider_id: string
  success: boolean
  status: string
  latency_ms: number
  message: string
  tested_at: string
}

const PROVIDER_LABELS: Record<string, string> = {
  auto: 'Automático (primeiro LLM com chave configurada)',
  deterministic: 'Somente motor determinístico (sem API externa)',
  gemini: 'Google Gemini',
  groq: 'Groq (Llama 3.3)',
  openai: 'OpenAI (GPT)',
  openrouter: 'OpenRouter',
}

export default function LlmConfigPanel() {
  const queryClient = useQueryClient()
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [apiKeyInput, setApiKeyInput] = useState('')
  const [showKey, setShowKey] = useState(false)
  const [modelInput, setModelInput] = useState('')
  const [testingId, setTestingId] = useState<string | null>(null)
  const [testResults, setTestResults] = useState<Record<string, LlmTestResult>>({})
  const [feedback, setFeedback] = useState<{ msg: string; isError: boolean } | null>(null)

  const { data, isLoading, refetch } = useQuery<LlmConfigResponse>({
    queryKey: ['admin_llm_config'],
    queryFn: () => api.get<LlmConfigResponse>('/admin/providers/llm/config').then(r => r.data),
  })

  const updateMutation = useMutation({
    mutationFn: (payload: Record<string, unknown>) =>
      api.put<LlmConfigResponse>('/admin/providers/llm/config', payload).then(r => r.data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['admin_llm_config'] })
      queryClient.invalidateQueries({ queryKey: ['admin_providers'] })
      setApiKeyInput('')
      setShowKey(false)
      setFeedback({ msg: 'Configuração de IA / LLM salva e aplicada imediatamente.', isError: false })
      setTimeout(() => setFeedback(null), 4000)
    },
    onError: (err: unknown) => {
      const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      setFeedback({
        msg: typeof detail === 'string' ? detail : 'Erro ao salvar configuração de LLM.',
        isError: true,
      })
    },
  })

  const handleSelectProviderCard = (item: LlmProviderItem) => {
    if (selectedId === item.provider_id) {
      setSelectedId(null)
      setApiKeyInput('')
      setShowKey(false)
      return
    }
    setSelectedId(item.provider_id)
    setModelInput(item.selected_model || item.default_model)
    setApiKeyInput('')
    setShowKey(false)
    setFeedback(null)
  }

  const handleChangeActiveProvider = (nextProvider: string) => {
    setFeedback(null)
    updateMutation.mutate({ active_provider: nextProvider })
  }

  const handleToggleEnabled = (item: LlmProviderItem) => {
    setFeedback(null)
    updateMutation.mutate({
      provider_id: item.provider_id,
      is_enabled: !item.is_enabled,
    })
  }

  const handleSaveProvider = (item: LlmProviderItem, activate: boolean) => {
    const payload: Record<string, unknown> = {
      provider_id: item.provider_id,
      model: modelInput.trim() || item.selected_model,
      is_enabled: activate ? true : item.is_enabled,
    }
    if (activate) {
      payload.active_provider = item.provider_id
    }
    if (apiKeyInput.trim()) {
      payload.api_key = apiKeyInput.trim()
    }
    updateMutation.mutate(payload)
  }

  const handleClearApiKey = (item: LlmProviderItem) => {
    updateMutation.mutate({
      provider_id: item.provider_id,
      clear_api_key: true,
    })
  }

  const handleTestProvider = async (providerId: string) => {
    setTestingId(providerId)
    setFeedback(null)
    try {
      const res = await api.post<LlmTestResult>(`/admin/providers/llm/${providerId}/test`)
      setTestResults(prev => ({ ...prev, [providerId]: res.data }))
      refetch()
    } catch (err: unknown) {
      const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      setTestResults(prev => ({
        ...prev,
        [providerId]: {
          provider_id: providerId,
          success: false,
          status: 'PROVIDER_ERROR',
          latency_ms: 0,
          message: typeof detail === 'string' ? detail : 'Falha ao testar conexão com o LLM.',
          tested_at: new Date().toISOString(),
        },
      }))
    } finally {
      setTestingId(null)
    }
  }

  if (isLoading) {
    return (
      <div className="py-4 text-center">
        <Loader2 size={16} className="animate-spin mx-auto" style={{ color: 'var(--color-primary)' }} />
      </div>
    )
  }

  const providers = data?.providers ?? []
  const activeProvider = data?.active_provider ?? 'auto'
  const effectiveProvider = data?.effective_provider ?? 'deterministic'

  return (
    <div className="flex flex-col gap-3">
      {/* Seletor global do LLM ativo */}
      <div
        className="rounded-xl p-3.5 flex flex-col gap-2.5"
        style={{
          background: 'oklch(from var(--color-primary) l c h / 0.07)',
          border: '1px solid oklch(from var(--color-primary) l c h / 0.22)',
        }}
      >
        <div className="flex items-start justify-between flex-wrap gap-2">
          <div className="flex items-center gap-2">
            <Sparkles size={15} style={{ color: 'var(--color-primary)' }} />
            <div>
              <p className="text-xs font-semibold" style={{ color: 'var(--color-text)' }}>
                Inteligência Artificial — Provedor LLM Ativo
              </p>
              <p className="text-[11px]" style={{ color: 'var(--color-text-muted)' }}>
                Escolha qual LLM será usado na análise de carteira, análise de ativos e central de ajuda.
                Todas as chaves são criptografadas com Fernet no banco de dados.
              </p>
            </div>
          </div>

          <span
            className="text-[11px] px-2.5 py-1 rounded-full font-semibold"
            style={{
              background:
                effectiveProvider === 'deterministic'
                  ? 'var(--color-surface-offset)'
                  : 'oklch(from var(--color-success) l c h / 0.14)',
              color:
                effectiveProvider === 'deterministic'
                  ? 'var(--color-text-muted)'
                  : 'var(--color-success)',
              border: '1px solid var(--color-divider)',
            }}
          >
            Em uso: {PROVIDER_LABELS[effectiveProvider] ?? effectiveProvider}
          </span>
        </div>

        <div className="flex flex-col sm:flex-row sm:items-center gap-2">
          <label
            htmlFor="active-llm-select"
            className="text-[11px] font-medium shrink-0"
            style={{ color: 'var(--color-text-muted)' }}
          >
            LLM selecionado:
          </label>
          <select
            id="active-llm-select"
            aria-label="LLM selecionado"
            value={activeProvider}
            onChange={e => handleChangeActiveProvider(e.target.value)}
            disabled={updateMutation.isPending}
            className="input text-xs py-1.5 px-2.5 flex-1"
          >
            <option value="auto">{PROVIDER_LABELS.auto}</option>
            {providers.map(p => (
              <option key={p.provider_id} value={p.provider_id}>
                {p.display_name} ({p.pricing_tier === 'free_tier' ? 'Plano Gratuito' : 'Pago'})
                {p.has_api_key_configured ? ' — Chave OK' : ' — Sem chave'}
              </option>
            ))}
            <option value="deterministic">{PROVIDER_LABELS.deterministic}</option>
          </select>
        </div>
      </div>

      {feedback && (
        <div
          className="rounded-lg px-3 py-2 text-xs font-medium"
          style={{
            background: feedback.isError
              ? 'oklch(from var(--color-notification) l c h / 0.14)'
              : 'oklch(from var(--color-success) l c h / 0.14)',
            color: feedback.isError ? 'var(--color-notification)' : 'var(--color-success)',
            border: `1px solid ${
              feedback.isError
                ? 'oklch(from var(--color-notification) l c h / 0.3)'
                : 'oklch(from var(--color-success) l c h / 0.3)'
            }`,
          }}
        >
          {feedback.msg}
        </div>
      )}

      {data?.telemetry && (
        <div
          className="rounded-lg px-3 py-2 flex flex-wrap items-center justify-between gap-2 text-[11px]"
          style={{
            background: 'var(--color-surface-2)',
            border: '1px solid var(--color-border)',
            color: 'var(--color-text-muted)',
          }}
        >
          <span className="font-semibold" style={{ color: 'var(--color-text)' }}>
            Telemetria LLM (sessão):
          </span>
          <div className="flex flex-wrap items-center gap-3 font-mono">
            <span>Chamadas: {data.telemetry.total_calls}</span>
            <span>Sucessos: {data.telemetry.successes}</span>
            <span>Cache: {data.telemetry.cache_hits}</span>
            <span>Fallbacks: {data.telemetry.fallbacks}</span>
            <span>Latência média: {data.telemetry.avg_latency_ms} ms</span>
            {data.telemetry.last_success_provider && (
              <span>
                Último OK: {data.telemetry.last_success_provider}/{data.telemetry.last_success_model}
              </span>
            )}
          </div>
        </div>
      )}

      {/* Lista de LLMs disponíveis com caixa expansível para inserção da API Key */}
      <div className="flex flex-col gap-2.5">
        {providers.map(item => {
          const isOpen = selectedId === item.provider_id
          const isActive = activeProvider === item.provider_id
          const isEffective = effectiveProvider === item.provider_id
          const testRes = testResults[item.provider_id]
          const isTesting = testingId === item.provider_id

          return (
            <div
              key={item.provider_id}
              className="rounded-xl p-3.5 flex flex-col gap-2.5 transition-all"
              style={{
                background: 'var(--color-surface-offset)',
                border: isOpen || isActive
                  ? '1px solid oklch(from var(--color-primary) l c h / 0.45)'
                  : '1px solid var(--color-divider)',
              }}
            >
              <div className="flex items-start justify-between flex-wrap gap-2">
                <div className="flex items-start gap-2.5 min-w-0">
                  <div
                    className="w-8 h-8 rounded-lg flex items-center justify-center shrink-0"
                    style={{
                      background: 'var(--color-surface)',
                      color: 'var(--color-primary)',
                      border: '1px solid var(--color-divider)',
                    }}
                  >
                    <Bot size={15} />
                  </div>
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <span className="text-xs font-semibold" style={{ color: 'var(--color-text)' }}>
                        {item.display_name}
                      </span>
                      <span
                        className="text-[10px] px-2 py-0.5 rounded-full font-medium"
                        style={{
                          background:
                            item.pricing_tier === 'free_tier'
                              ? 'oklch(from var(--color-success) l c h / 0.14)'
                              : 'oklch(from var(--color-warning, #f59e0b) l c h / 0.14)',
                          color:
                            item.pricing_tier === 'free_tier'
                              ? 'var(--color-success)'
                              : 'var(--color-warning, #d97706)',
                        }}
                      >
                        {item.pricing_tier === 'free_tier' ? 'Plano Gratuito' : 'Pago'}
                      </span>
                      {isEffective && (
                        <span
                          className="text-[10px] px-2 py-0.5 rounded-full font-semibold"
                          style={{
                            background: 'oklch(from var(--color-primary) l c h / 0.15)',
                            color: 'var(--color-primary)',
                          }}
                        >
                          Ativo agora
                        </span>
                      )}
                    </div>
                    <p className="text-[11px] mt-0.5" style={{ color: 'var(--color-text-muted)' }}>
                      {item.description}
                    </p>
                    <div className="flex items-center gap-3 flex-wrap mt-1.5 text-[11px]">
                      <span className="font-mono flex items-center gap-1" style={{ color: 'var(--color-text)' }}>
                        <KeyRound size={11} style={{ color: 'var(--color-primary)' }} />
                        {item.has_api_key_configured
                          ? `${item.api_key_masked ?? '****'} (${item.api_key_source === 'database' ? 'Painel' : '.env'})`
                          : 'API Key não configurada'}
                      </span>
                      <span className="font-mono" style={{ color: 'var(--color-text-muted)' }}>
                        Modelo: {item.selected_model}
                      </span>
                      {item.doc_url && (
                        <a
                          href={item.doc_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 hover:underline"
                          style={{ color: 'var(--color-primary)' }}
                        >
                          Gerar chave <ExternalLink size={10} />
                        </a>
                      )}
                    </div>
                  </div>
                </div>

                <div className="flex items-center gap-1.5 shrink-0">
                  <button
                    type="button"
                    onClick={() => handleToggleEnabled(item)}
                    disabled={updateMutation.isPending}
                    className="btn btn-secondary text-xs py-1 px-2"
                    title={item.is_enabled ? 'Desativar provedor sem apagar a chave' : 'Reativar provedor'}
                  >
                    {item.is_enabled ? 'Ativo' : 'Pausado'}
                  </button>
                  <button
                    type="button"
                    onClick={() => handleSelectProviderCard(item)}
                    className="btn btn-secondary text-xs py-1 px-2.5 flex items-center gap-1.5"
                  >
                    <KeyRound size={12} />
                    {isOpen ? 'Fechar' : 'Configurar API Key'}
                  </button>
                </div>
              </div>

              {/* Caixa expansível para inserção da API Key e escolha de modelo */}
              {isOpen && (
                <div
                  className="rounded-lg p-3 flex flex-col gap-3 mt-1"
                  style={{
                    background: 'var(--color-surface)',
                    border: '1px solid var(--color-border)',
                  }}
                >
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <label
                        htmlFor={`llm-key-${item.provider_id}`}
                        className="block text-[11px] font-medium mb-1"
                        style={{ color: 'var(--color-text-muted)' }}
                      >
                        API Key ({item.display_name})
                      </label>
                      <div className="relative flex items-center">
                        <input
                          id={`llm-key-${item.provider_id}`}
                          type={showKey ? 'text' : 'password'}
                          value={apiKeyInput}
                          onChange={e => setApiKeyInput(e.target.value)}
                          placeholder={
                            item.api_key_masked
                              ? `Atual: ${item.api_key_masked} (cole para substituir)`
                              : 'Cole sua API Key aqui...'
                          }
                          autoComplete="off"
                          className="input w-full text-xs font-mono pr-8 py-1.5 px-2.5"
                        />
                        <button
                          type="button"
                          onClick={() => setShowKey(v => !v)}
                          aria-label={showKey ? 'Ocultar API Key' : 'Mostrar API Key'}
                          className="absolute right-2 p-1 rounded"
                          style={{ color: 'var(--color-text-muted)' }}
                        >
                          {showKey ? <EyeOff size={13} /> : <Eye size={13} />}
                        </button>
                      </div>
                    </div>

                    <div>
                      <label
                        htmlFor={`llm-model-${item.provider_id}`}
                        className="block text-[11px] font-medium mb-1"
                        style={{ color: 'var(--color-text-muted)' }}
                      >
                        Modelo (lista ou ID customizado)
                      </label>
                      <input
                        id={`llm-model-${item.provider_id}`}
                        list={`llm-model-options-${item.provider_id}`}
                        value={modelInput}
                        onChange={e => setModelInput(e.target.value)}
                        placeholder={item.default_model}
                        className="input w-full text-xs font-mono py-1.5 px-2.5"
                      />
                      <datalist id={`llm-model-options-${item.provider_id}`}>
                        {item.available_models.map(m => (
                          <option key={m} value={m} />
                        ))}
                      </datalist>
                    </div>
                  </div>

                  {testRes && (
                    <div
                      className="rounded-lg px-2.5 py-2 text-xs flex items-center justify-between flex-wrap gap-2"
                      style={{
                        background: testRes.success
                          ? 'oklch(from var(--color-success) l c h / 0.1)'
                          : 'oklch(from var(--color-notification) l c h / 0.1)',
                        color: testRes.success
                          ? 'var(--color-success)'
                          : 'var(--color-notification)',
                        border: `1px solid ${
                          testRes.success
                            ? 'oklch(from var(--color-success) l c h / 0.25)'
                            : 'oklch(from var(--color-notification) l c h / 0.25)'
                        }`,
                      }}
                    >
                      <span className="flex items-center gap-1.5">
                        {testRes.success ? <CheckCircle2 size={13} /> : <AlertTriangle size={13} />}
                        {testRes.message}
                      </span>
                      <span className="font-mono text-[10px]">
                        Latência: {testRes.latency_ms}ms
                      </span>
                    </div>
                  )}

                  <div className="flex items-center justify-between flex-wrap gap-2 pt-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <button
                        type="button"
                        onClick={() => handleSaveProvider(item, true)}
                        disabled={updateMutation.isPending}
                        className="btn btn-primary text-xs py-1.5 px-3 flex items-center gap-1.5"
                      >
                        {updateMutation.isPending ? (
                          <Loader2 size={12} className="animate-spin" />
                        ) : (
                          <Save size={12} />
                        )}
                        Salvar e Usar este LLM
                      </button>

                      <button
                        type="button"
                        onClick={() => handleSaveProvider(item, false)}
                        disabled={updateMutation.isPending}
                        className="btn btn-secondary text-xs py-1.5 px-2.5"
                      >
                        Salvar Chave/Modelo
                      </button>

                      <button
                        type="button"
                        onClick={() => handleTestProvider(item.provider_id)}
                        disabled={isTesting}
                        className="btn btn-secondary text-xs py-1.5 px-2.5 flex items-center gap-1.5"
                      >
                        {isTesting ? (
                          <Loader2 size={12} className="animate-spin" />
                        ) : (
                          <Play size={12} />
                        )}
                        Testar Conexão
                      </button>
                    </div>

                    {item.api_key_source === 'database' && (
                      <button
                        type="button"
                        onClick={() => handleClearApiKey(item)}
                        disabled={updateMutation.isPending}
                        className="btn btn-secondary text-xs py-1.5 px-2.5 flex items-center gap-1"
                        style={{ color: 'var(--color-notification)' }}
                      >
                        <Trash2 size={12} /> Remover Chave
                      </button>
                    )}
                  </div>
                </div>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}
