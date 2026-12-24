import { useEffect, useState } from 'react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { CalendarDays, Info, Target, TrendingUp } from 'lucide-react'
import { useProventosCalendarForecast } from '@/hooks/useProventos'
import { formatBRL, formatDate } from '@/utils/format'
import { notifySgiProventosOncePerDay } from '@/utils/browserNotifications'
import KpiCard from '@/components/ui/KpiCard'

const MONTH_ABBR = ['', 'Jan', 'Fev', 'Mar', 'Abr', 'Mai', 'Jun', 'Jul', 'Ago', 'Set', 'Out', 'Nov', 'Dez']

interface Props {
  portfolioId: number
  assetTypeFilter?: string
  onTickerClick?: (ticker: string) => void
  browserNotifEnabled?: boolean
}

function readStoredGoal(portfolioId: number): string {
  try {
    return window.localStorage.getItem(`sgi:passive-income-goal:${portfolioId}`) ?? ''
  } catch {
    return ''
  }
}

export default function ProventosCalendarForecastSection({
  portfolioId,
  assetTypeFilter,
  onTickerClick,
  browserNotifEnabled = false,
}: Props) {
  const [goalInput, setGoalInput] = useState<string>(() => readStoredGoal(portfolioId))

  useEffect(() => {
    setGoalInput(readStoredGoal(portfolioId))
  }, [portfolioId])

  const handleGoalChange = (value: string) => {
    setGoalInput(value)
    try {
      const key = `sgi:passive-income-goal:${portfolioId}`
      if (value.trim()) {
        window.localStorage.setItem(key, value)
      } else {
        window.localStorage.removeItem(key)
      }
    } catch {
      // ignora ambientes sem localStorage
    }
  }

  const parsedGoal = Number(goalInput.replace(',', '.'))
  const monthlyGoal = Number.isFinite(parsedGoal) && parsedGoal > 0 ? parsedGoal : 0

  const { data, isLoading, isError } = useProventosCalendarForecast(portfolioId, {
    months_ahead: 12,
    asset_type: assetTypeFilter || undefined,
  })

  useEffect(() => {
    if (browserNotifEnabled && data?.upcoming_events?.length) {
      void notifySgiProventosOncePerDay(data.upcoming_events)
    }
  }, [browserNotifEnabled, data?.upcoming_events])

  if (isLoading) {
    return (
      <div className="flex flex-col gap-4" data-testid="proventos-forecast-loading">
        <div className="kpi-grid proventos-kpi-grid">
          {[...Array(4)].map((_, i) => (
            <div key={i} className="card h-24 skeleton rounded" />
          ))}
        </div>
        <div className="card h-64 skeleton rounded" />
      </div>
    )
  }

  if (isError || !data) {
    return (
      <p
        role="alert"
        className="card p-4 text-xs"
        style={{ color: 'var(--color-danger, var(--color-text-muted))' }}
      >
        Não foi possível carregar o calendário e a previsão de renda passiva.
      </p>
    )
  }

  const goalPct = monthlyGoal > 0 ? Math.min(100, (data.projected_monthly_avg / monthlyGoal) * 100) : 0
  const goalGap = monthlyGoal > 0 ? Math.max(0, monthlyGoal - data.projected_monthly_avg) : 0

  return (
    <div className="flex flex-col gap-4" data-testid="proventos-calendar-forecast">
      {/* KPIs de Previsao e Proximo Pagamento */}
      <div className="kpi-grid proventos-kpi-grid">
        <KpiCard
          label="Previsão anual (12m)"
          value={formatBRL(data.projected_12m_total)}
          subValue={`${data.covered_positions_count}/${data.total_eligible_positions_count} ativos`}
          subLabel="Cobertura histórica"
          valueColor="text-primary"
        />
        <KpiCard
          label="Média mensal projetada"
          value={formatBRL(data.projected_monthly_avg)}
          subValue={monthlyGoal > 0 ? `${goalPct.toFixed(1)}% da meta` : 'Defina uma meta abaixo'}
          subLabel="Renda passiva estimada"
        />
        <KpiCard
          label="Confirmado a receber"
          value={formatBRL(data.confirmed_upcoming_total)}
          subValue={`${data.upcoming_events.length} evento(s)`}
          subLabel="Já anunciados"
        />
        <KpiCard
          label="Próximo pagamento"
          value={data.next_payment_date ? formatBRL(data.next_payment_total) : '—'}
          subValue={data.next_payment_date ? formatDate(data.next_payment_date) : 'Sem data futura'}
          subLabel="Data prevista"
        />
      </div>

      {/* Meta de Renda Passiva Mensal */}
      <div className="card p-4 flex flex-col gap-3">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div className="flex items-center gap-2">
            <Target className="w-4 h-4" style={{ color: 'var(--color-primary)' }} />
            <div>
              <h3 className="text-xs font-semibold">Meta de renda passiva mensal</h3>
              <p className="text-[11px]" style={{ color: 'var(--color-text-muted)' }}>
                Compare sua média projetada de 12 meses com o valor mensal que você busca atingir.
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <label htmlFor="passive-income-goal" className="text-xs whitespace-nowrap" style={{ color: 'var(--color-text-muted)' }}>
              Meta mensal (R$)
            </label>
            <input
              id="passive-income-goal"
              type="number"
              min="0"
              step="50"
              placeholder="Ex: 2000"
              value={goalInput}
              onChange={e => handleGoalChange(e.target.value)}
              className="input text-xs w-32"
            />
          </div>
        </div>

        {monthlyGoal > 0 && (
          <div className="flex flex-col gap-1.5">
            <div className="flex items-center justify-between text-xs">
              <span style={{ color: 'var(--color-text-muted)' }}>
                Progresso estimado: <strong>{goalPct.toFixed(1)}%</strong> ({formatBRL(data.projected_monthly_avg)} / {formatBRL(monthlyGoal)})
              </span>
              <span style={{ color: goalGap === 0 ? 'var(--color-success)' : 'var(--color-text-muted)' }}>
                {goalGap === 0 ? 'Meta mensal atingida!' : `Faltam ${formatBRL(goalGap)}/mês`}
              </span>
            </div>
            <div className="w-full h-2 rounded-full overflow-hidden" style={{ background: 'var(--color-surface-offset)' }}>
              <div
                className="h-full rounded-full transition-all duration-300"
                style={{
                  width: `${goalPct}%`,
                  background: goalGap === 0 ? 'var(--color-success)' : 'var(--color-primary)',
                }}
              />
            </div>
          </div>
        )}
      </div>

      {/* Grafico de Previsao Mensal (12m) */}
      <div className="card p-4 flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <TrendingUp className="w-4 h-4" style={{ color: 'var(--color-primary)' }} />
            <span className="text-xs font-semibold">Previsão de renda passiva — próximos {data.months_ahead} meses</span>
          </div>
          <span className="text-[11px] flex items-center gap-1" style={{ color: 'var(--color-text-muted)' }}>
            <Info className="w-3.5 h-3.5 shrink-0" />
            {data.methodology_note}
          </span>
        </div>

        <div className="w-full h-64">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data.forecast_months} margin={{ top: 10, right: 16, left: 0, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--color-border)" vertical={false} />
              <XAxis dataKey="label" tick={{ fontSize: 11, fill: 'var(--color-text-muted)' }} />
              <YAxis
                tick={{ fontSize: 11, fill: 'var(--color-text-muted)' }}
                tickFormatter={(v: number) => `R$ ${v >= 1000 ? `${(v / 1000).toFixed(1)}k` : v.toFixed(0)}`}
              />
              <Tooltip
                formatter={(value, name) => [
                  formatBRL(Number(value ?? 0)),
                  name === 'confirmed_net' ? 'Confirmado' : 'Projetado (12m)',
                ]}
                contentStyle={{
                  background: 'var(--color-surface)',
                  border: '1px solid var(--color-border)',
                  borderRadius: '8px',
                  fontSize: '12px',
                }}
              />
              <Legend
                formatter={val => (val === 'confirmed_net' ? 'Confirmado' : 'Projetado (histórico 12m)')}
                wrapperStyle={{ fontSize: '11px' }}
              />
              <Bar dataKey="confirmed_net" stackId="income" fill="#10b981" radius={[0, 0, 0, 0]} />
              <Bar dataKey="projected_net" stackId="income" fill="#6366f1" radius={[4, 4, 0, 0]} />
              {monthlyGoal > 0 && (
                <ReferenceLine
                  y={monthlyGoal}
                  stroke="#f59e0b"
                  strokeDasharray="4 4"
                  label={{ value: `Meta ${formatBRL(monthlyGoal)}`, position: 'insideTopRight', fontSize: 10, fill: '#f59e0b' }}
                />
              )}
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* Calendario de Proximos Eventos Confirmados */}
      <div className="card overflow-hidden">
        <div className="section-card-header flex items-center gap-2">
          <CalendarDays className="w-4 h-4" style={{ color: 'var(--color-primary)' }} />
          <span className="text-xs font-semibold">Calendário de próximos proventos confirmados</span>
        </div>
        <div className="p-4 overflow-x-auto">
          {data.upcoming_events.length === 0 ? (
            <p className="text-xs py-4 text-center" style={{ color: 'var(--color-text-muted)' }}>
              Nenhum provento futuro confirmado encontrado para os ativos desta carteira no momento.
            </p>
          ) : (
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text-muted)' }}>
                  <th className="text-left py-2 pr-3 font-medium">Ativo</th>
                  <th className="text-left py-2 px-3 font-medium">Tipo</th>
                  <th className="text-left py-2 px-3 font-medium">Data Com</th>
                  <th className="text-left py-2 px-3 font-medium">Data Ex</th>
                  <th className="text-left py-2 px-3 font-medium">Pagamento</th>
                  <th className="text-right py-2 px-3 font-medium">Qtd</th>
                  <th className="text-right py-2 px-3 font-medium">Valor/Cota</th>
                  <th className="text-right py-2 pl-3 font-medium">Líquido</th>
                </tr>
              </thead>
              <tbody>
                {data.upcoming_events.map(ev => (
                  <tr key={ev.id} className="border-b last:border-0" style={{ borderColor: 'var(--color-border)' }}>
                    <td className="py-2 pr-3 font-semibold">
                      {onTickerClick ? (
                        <button
                          type="button"
                          onClick={() => onTickerClick(ev.ticker)}
                          className="hover:underline"
                          style={{ color: 'var(--color-primary)' }}
                        >
                          {ev.ticker}
                        </button>
                      ) : (
                        ev.ticker
                      )}
                    </td>
                    <td className="py-2 px-3">{ev.dividend_type}</td>
                    <td className="py-2 px-3">{ev.record_date ? formatDate(ev.record_date) : '—'}</td>
                    <td className="py-2 px-3">{formatDate(ev.ex_date)}</td>
                    <td className="py-2 px-3 font-medium">{ev.payment_date ? formatDate(ev.payment_date) : 'A definir'}</td>
                    <td className="py-2 px-3 text-right">{ev.quantity.toLocaleString('pt-BR')}</td>
                    <td className="py-2 px-3 text-right">{formatBRL(ev.value_per_unit)}</td>
                    <td className="py-2 pl-3 text-right font-semibold" style={{ color: 'var(--color-success)' }}>
                      {formatBRL(ev.net_value)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>

      {/* Ranking de Ativos Pagadores Projetados */}
      {data.by_asset.length > 0 && (
        <div className="card overflow-hidden">
          <div className="section-card-header">
            <span className="text-xs font-semibold">Principais pagadores projetados (12 meses)</span>
          </div>
          <div className="p-4 overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text-muted)' }}>
                  <th className="text-left py-2 pr-3 font-medium">Ativo</th>
                  <th className="text-left py-2 px-3 font-medium">Classe</th>
                  <th className="text-right py-2 px-3 font-medium">Qtd Atual</th>
                  <th className="text-right py-2 px-3 font-medium">Líq./Cota (12m)</th>
                  <th className="text-right py-2 px-3 font-medium">Anual Projetado</th>
                  <th className="text-right py-2 px-3 font-medium">Média Mensal</th>
                  <th className="text-left py-2 pl-3 font-medium">Meses Típicos</th>
                </tr>
              </thead>
              <tbody>
                {data.by_asset.slice(0, 15).map(asset => (
                  <tr key={asset.ticker} className="border-b last:border-0" style={{ borderColor: 'var(--color-border)' }}>
                    <td className="py-2 pr-3 font-semibold">
                      {onTickerClick ? (
                        <button
                          type="button"
                          onClick={() => onTickerClick(asset.ticker)}
                          className="hover:underline"
                          style={{ color: 'var(--color-primary)' }}
                        >
                          {asset.ticker}
                        </button>
                      ) : (
                        asset.ticker
                      )}
                    </td>
                    <td className="py-2 px-3" style={{ color: 'var(--color-text-muted)' }}>{asset.asset_type}</td>
                    <td className="py-2 px-3 text-right">{asset.current_quantity.toLocaleString('pt-BR')}</td>
                    <td className="py-2 px-3 text-right">{formatBRL(asset.trailing_12m_net_per_unit)}</td>
                    <td className="py-2 px-3 text-right font-semibold">{formatBRL(asset.projected_annual_net)}</td>
                    <td className="py-2 px-3 text-right" style={{ color: 'var(--color-primary)' }}>
                      {formatBRL(asset.projected_monthly_avg)}
                    </td>
                    <td className="py-2 pl-3" style={{ color: 'var(--color-text-muted)' }}>
                      {asset.payment_months.length === 12
                        ? 'Mensal (todos)'
                        : asset.payment_months.map(m => MONTH_ABBR[m]).join(', ') || '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}
