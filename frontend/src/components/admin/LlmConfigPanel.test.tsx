import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import LlmConfigPanel, { type LlmConfigResponse } from './LlmConfigPanel'
import api from '@/services/api'

vi.mock('@/services/api', () => ({
  default: {
    get: vi.fn(),
    put: vi.fn(),
    post: vi.fn(),
  },
}))

const mockLlmConfig: LlmConfigResponse = {
  active_provider: 'auto',
  effective_provider: 'gemini',
  providers: [
    {
      provider_id: 'gemini',
      display_name: 'Google Gemini',
      description: 'Google AI Studio (Gemini 2.5 Flash — plano gratuito).',
      pricing_tier: 'free_tier',
      default_model: 'gemini-2.5-flash',
      selected_model: 'gemini-2.5-flash',
      available_models: ['gemini-2.5-flash', 'gemini-2.5-pro'],
      is_enabled: true,
      has_api_key_configured: true,
      api_key_source: 'database',
      api_key_masked: 'gem****123',
      status: 'OK',
      last_health_check_at: null,
      last_error_message: null,
      doc_url: 'https://aistudio.google.com/apikey',
    },
    {
      provider_id: 'groq',
      display_name: 'Groq (Llama 3.3)',
      description: 'Groq Cloud (Llama 3.3 70B — plano gratuito).',
      pricing_tier: 'free_tier',
      default_model: 'llama-3.3-70b-versatile',
      selected_model: 'llama-3.3-70b-versatile',
      available_models: ['llama-3.3-70b-versatile', 'llama-3.1-8b-instant'],
      is_enabled: true,
      has_api_key_configured: false,
      api_key_source: 'none',
      api_key_masked: null,
      status: 'OK',
      last_health_check_at: null,
      last_error_message: null,
      doc_url: 'https://console.groq.com/keys',
    },
  ],
}

function renderPanel() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <LlmConfigPanel />
    </QueryClientProvider>
  )
}

describe('LlmConfigPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(api.get).mockResolvedValue({ data: mockLlmConfig })
    vi.mocked(api.put).mockResolvedValue({ data: mockLlmConfig })
  })

  it('lists LLM providers and opens the API key input box on click', async () => {
    renderPanel()

    expect(await screen.findByText('Google Gemini')).toBeDefined()
    expect(screen.getByText('Groq (Llama 3.3)')).toBeDefined()
    expect(screen.getByText(/gem\*\*\*\*123/)).toBeDefined()

    const configButtons = screen.getAllByRole('button', { name: /Configurar API Key/i })
    fireEvent.click(configButtons[1]) // open Groq

    const keyInput = await screen.findByPlaceholderText('Cole sua API Key aqui...')
    fireEvent.change(keyInput, { target: { value: 'demo-groq-test-987' } })

    fireEvent.click(screen.getByRole('button', { name: /Salvar e Usar este LLM/i }))

    await waitFor(() => {
      expect(api.put).toHaveBeenCalledWith('/admin/providers/llm/config', {
        provider_id: 'groq',
        model: 'llama-3.3-70b-versatile',
        is_enabled: true,
        active_provider: 'groq',
        api_key: 'demo-groq-test-987',
      })
    })
  })

  it('allows switching active LLM from the dropdown selector', async () => {
    renderPanel()

    const select = await screen.findByLabelText('LLM selecionado')
    fireEvent.change(select, { target: { value: 'deterministic' } })

    await waitFor(() => {
      expect(api.put).toHaveBeenCalledWith('/admin/providers/llm/config', {
        active_provider: 'deterministic',
      })
    })
  })
})
