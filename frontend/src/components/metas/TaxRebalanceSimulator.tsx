import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { AlertTriangle, Calculator, CheckCircle2, Scale, ShieldCheck } from 'lucide-react'
import api from '@/services/api'
import { formatBRL } from '@/utils/format'
import { getApiErrorMessage } from '@/utils/apiError'

export interface RebalanceClassPlan {
  asset_type: string
  label: string
  current_value: number
  current_pct: number
  target_pct: number
  projected_value: number
  projected_pct: number
  suggested_buy: number
  suggested_sell: number
  estimated_tax: number
}

export interface RebalanceAction {
  action: 'BUY' | 'SELL'
  asset_type: string
  label: string
  ticker: string | null
  suggested_amount: number
  estimated_quantity: number | null
  estimated_gain: number
  estimated_tax: number
  tax_status:
    | 'APORTE_COMPRA'
    | 'PREJUIZO_ZERO_IR'
    | 'ISENTO_ATE_20K'
    | 'ISENTO_ATE_35K'
    | 'ISENTO_RENDA_FIXA'
    | 'TRIBUTAVEL_15'
    | 'TRIBUTAVEL_20'
  reason: string
}

export interface RebalanceTaxSummary {
  acao_exemption_limit: number
  acao_sales_used_month: number
  acao_sales_suggested: number
  acao_exemption_remaining: number
  cripto_exemption_limit: number
  cripto_sales_used_month: number
  cripto_sales_suggested: number
  cripto_exemption_remaining: number
  total_estimated_tax: number
  estimated_tax_saved: number
}

export interface TaxRebalanceResponse {
  reference_date: string
  current_total_value: number
  contribution_amount: number
  projected_total_value: number
  total_buy_suggested: number
  total_sell_suggested: number
  drift_before_pct: number
  drift_after_pct: number
  targets_sum_pct: number
  tax_summary: RebalanceTaxSummary
  classes: RebalanceClassPlan[]
  actions: RebalanceAction[]
  warnings: string[]
}

const TAX_BADGE: Record<RebalanceAction['tax_status'], { label: string; color: string }> = {
  APORTE_COMPRA: { label: 'Compra / Aporte', color: 'var(--color-primary)' },
  PREJUIZO_ZERO_IR: { label: 'Prejuízo (IR R$ 0)', color: 'var(--color-success)' },
  ISENTO_ATE_20K: { label: 'Isento (≤ R$ 20k)', color: 'var(--color-success)' },
  ISENTO_ATE_35K: { label: 'Isento (≤ R$ 35k)', color: 'var(--color-success)' },
  ISENTO_RENDA_FIXA: { label: 'Isento (LCI/LCA/CRI/CRA)', color: 'var(--color-success)' },
  TRIBUTAVEL_15: { label: 'Tributável (15%)', color: 'var(--color-warning)' },
  TRIBUTAVEL_20: { label: 'Tributável (20%)', color: 'var(--color-danger, var(--color-error))' },
}

interface Props {
  portfolioId: number
}

export default function TaxRebalanceSimulator({ portfolioId }: Props) {
  const [contributionInput, setContributionInput] = useState('5000')
  const [allowSales, setAllowSales] = useState(true)
  const [respectExemptions, setRespectExemptions] = useState(true)

  const simulation = useMutation<TaxRebalanceResponse, unknown, void>({
    mutationFn: async () => {
      const parsed = Number(contributionInput)
      const contribution_amount = Number.isFinite(parsed) && parsed >= 0 ? parsed : 0
      const res = await api.post<TaxRebalanceResponse>(
        `/portfolios/${portfolioId}/rebalance/simulate`,
        {
          contribution_amount,
          allow_sales: allowSales,
          respect_tax_exemptions: respectExemptions,
        },
      )
      return res.data
    },
  })

  const data = simulation.data

  return (
    <section className="card p-5 flex flex-col gap-4" data-testid="tax-rebalance-simulator">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
        <div className="flex items-center gap-2">
          <Scale className="w-4 h-4" style={{ color: 'var(--color-primary)' }} />
          <div>
            <h2 className="text-sm font-semibold">Simulador de Rebalanceamento Tributariamente Inteligente</h2>
            <p className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
              Aproxima sua carteira das metas de alocação priorizando aportes, posições com prejuízo (IR zero) e as isenções mensais de R$ 20k (Ações) e R$ 35k (Cripto).
            </p>
          </div>
        </div>
      </div>

      {/* Controles de Simulacao */}
      <div className="grid grid-cols-1 md:grid-cols-4 gap-3 items-end">
        <div className="flex flex-col gap-1">
          <label htmlFor="rebalance-contribution" className="text-xs font-medium" style={{ color: 'var(--color-text-muted)' }}>
            Aporte disponível (R$)
          </label>
          <input
            id="rebalance-contribution"
            type="number"
            min="0"
            step="100"
            value={contributionInput}
            onChange={e => setContributionInput(e.target.value)}
            className="input text-xs"
            placeholder="Ex: 5000"
          />
        </div>

        <label className="flex items-center gap-2 text-xs cursor-pointer py-2">
          <input
            type="checkbox"
            checked={allowSales}
            onChange={e => setAllowSales(e.target.checked)}
          />
          <span>Permitir vendas de classes sobrealocadas</span>
        </label>

        <label className="flex items-center gap-2 text-xs cursor-pointer py-2">
          <input
            type="checkbox"
            checked={respectExemptions}
            disabled={!allowSales}
            onChange={e => setRespectExemptions(e.target.checked)}
          />
          <span>Respeitar isenções mensais de IR</span>
        </label>

        <button
          type="button"
          onClick={() => simulation.mutate()}
          disabled={simulation.isPending}
          className="btn-primary text-xs px-4 py-2 inline-flex items-center justify-center gap-1.5"
        >
          <Calculator className="w-3.5 h-3.5" />
          {simulation.isPending ? 'Simulando...' : 'Simular Rebalanceamento'}
        </button>
      </div>

      {simulation.isError && (
        <p role="alert" className="text-xs" style={{ color: 'var(--color-danger, var(--color-error))' }}>
          {getApiErrorMessage(simulation.error, 'Não foi possível simular o rebalanceamento.')}
        </p>
      )}

      {data && (
        <div className="flex flex-col gap-4 pt-2 border-t" style={{ borderColor: 'var(--color-border)' }}>
          {data.warnings.length > 0 && (
            <div className="flex flex-col gap-1 p-3 rounded-lg text-xs" style={{ background: 'oklch(from var(--color-warning) l c h / 0.1)', color: 'var(--color-warning)' }}>
              {data.warnings.map((w, idx) => (
                <div key={idx} className="flex items-start gap-1.5">
                  <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                  <span>{w}</span>
                </div>
              ))}
            </div>
          )}

          {/* KPIs do Resultado */}
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
            <div className="p-3 rounded-lg" style={{ background: 'var(--color-surface-offset)' }}>
              <div className="text-[11px]" style={{ color: 'var(--color-text-muted)' }}>Desvio da Meta</div>
              <div className="text-sm font-bold mt-0.5">
                {data.drift_before_pct.toFixed(1)}% →{' '}
                <span style={{ color: 'var(--color-success)' }}>{data.drift_after_pct.toFixed(1)}%</span>
              </div>
            </div>
            <div className="p-3 rounded-lg" style={{ background: 'var(--color-surface-offset)' }}>
              <div className="text-[11px]" style={{ color: 'var(--color-text-muted)' }}>Compras / Vendas</div>
              <div className="text-sm font-bold mt-0.5">
                {formatBRL(data.total_buy_suggested)} / {formatBRL(data.total_sell_suggested)}
              </div>
            </div>
            <div className="p-3 rounded-lg" style={{ background: 'var(--color-surface-offset)' }}>
              <div className="text-[11px]" style={{ color: 'var(--color-text-muted)' }}>IR Estimado</div>
              <div
                className="text-sm font-bold mt-0.5"
                style={{ color: data.tax_summary.total_estimated_tax === 0 ? 'var(--color-success)' : 'var(--color-warning)' }}
              >
                {formatBRL(data.tax_summary.total_estimated_tax)}
              </div>
              {data.tax_summary.estimated_tax_saved > 0 && (
                <div className="text-[10px]" style={{ color: 'var(--color-success)' }}>
                  Economia estimada: {formatBRL(data.tax_summary.estimated_tax_saved)}
                </div>
              )}
            </div>
            <div className="p-3 rounded-lg" style={{ background: 'var(--color-surface-offset)' }}>
              <div className="text-[11px] flex items-center gap-1" style={{ color: 'var(--color-text-muted)' }}>
                <ShieldCheck className="w-3.5 h-3.5" style={{ color: 'var(--color-success)' }} />
                Isenção Restante no Mês
              </div>
              <div className="text-xs font-semibold mt-0.5">
                Ações: {formatBRL(data.tax_summary.acao_exemption_remaining)}
              </div>
              <div className="text-[11px]" style={{ color: 'var(--color-text-muted)' }}>
                Cripto: {formatBRL(data.tax_summary.cripto_exemption_remaining)}
              </div>
            </div>
          </div>

          {/* Ordens Sugeridas */}
          {data.actions.length === 0 ? (
            <div className="flex items-center gap-2 text-xs p-3 rounded-lg" style={{ background: 'var(--color-surface-offset)', color: 'var(--color-text-muted)' }}>
              <CheckCircle2 className="w-4 h-4" style={{ color: 'var(--color-success)' }} />
              Nenhuma movimentação necessária para os parâmetros informados.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <h3 className="text-xs font-semibold mb-2">Plano de Ordens Sugeridas</h3>
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text-muted)' }}>
                    <th className="text-left py-2 pr-3 font-medium">Ação</th>
                    <th className="text-left py-2 px-3 font-medium">Classe / Ativo</th>
                    <th className="text-right py-2 px-3 font-medium">Valor Sugerido</th>
                    <th className="text-right py-2 px-3 font-medium">IR Estimado</th>
                    <th className="text-left py-2 px-3 font-medium">Status Fiscal</th>
                    <th className="text-left py-2 pl-3 font-medium">Justificativa</th>
                  </tr>
                </thead>
                <tbody>
                  {data.actions.map((act, idx) => {
                    const badge = TAX_BADGE[act.tax_status]
                    return (
                      <tr key={`${act.action}-${act.asset_type}-${act.ticker ?? idx}`} className="border-b last:border-0" style={{ borderColor: 'var(--color-border)' }}>
                        <td className="py-2 pr-3 font-semibold" style={{ color: act.action === 'BUY' ? 'var(--color-primary)' : 'var(--color-warning)' }}>
                          {act.action === 'BUY' ? 'COMPRAR' : 'VENDER'}
                        </td>
                        <td className="py-2 px-3 font-medium">
                          {act.ticker ? `${act.ticker} (${act.label})` : act.label}
                        </td>
                        <td className="py-2 px-3 text-right font-semibold">{formatBRL(act.suggested_amount)}</td>
                        <td className="py-2 px-3 text-right">{formatBRL(act.estimated_tax)}</td>
                        <td className="py-2 px-3 font-medium" style={{ color: badge.color }}>{badge.label}</td>
                        <td className="py-2 pl-3" style={{ color: 'var(--color-text-muted)' }}>{act.reason}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}

          {/* Alocacao Antes vs Projetada */}
          {data.classes.length > 0 && (
            <div className="overflow-x-auto">
              <h3 className="text-xs font-semibold mb-2">Comparativo por Classe (Atual vs. Alvo vs. Projetado)</h3>
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text-muted)' }}>
                    <th className="text-left py-2 pr-3 font-medium">Classe</th>
                    <th className="text-right py-2 px-3 font-medium">Atual</th>
                    <th className="text-right py-2 px-3 font-medium">Alvo</th>
                    <th className="text-right py-2 px-3 font-medium">Projetado</th>
                    <th className="text-right py-2 px-3 font-medium">Compra</th>
                    <th className="text-right py-2 pl-3 font-medium">Venda</th>
                  </tr>
                </thead>
                <tbody>
                  {data.classes.map(cls => (
                    <tr key={cls.asset_type} className="border-b last:border-0" style={{ borderColor: 'var(--color-border)' }}>
                      <td className="py-2 pr-3 font-medium">{cls.label}</td>
                      <td className="py-2 px-3 text-right">{cls.current_pct.toFixed(1)}%</td>
                      <td className="py-2 px-3 text-right font-semibold">{cls.target_pct.toFixed(1)}%</td>
                      <td className="py-2 px-3 text-right" style={{ color: 'var(--color-primary)' }}>{cls.projected_pct.toFixed(1)}%</td>
                      <td className="py-2 px-3 text-right" style={{ color: cls.suggested_buy > 0 ? 'var(--color-success)' : 'var(--color-text-muted)' }}>
                        {cls.suggested_buy > 0 ? formatBRL(cls.suggested_buy) : '—'}
                      </td>
                      <td className="py-2 pl-3 text-right" style={{ color: cls.suggested_sell > 0 ? 'var(--color-warning)' : 'var(--color-text-muted)' }}>
                        {cls.suggested_sell > 0 ? formatBRL(cls.suggested_sell) : '—'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </section>
  )
}
