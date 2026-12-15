import { useMemo, useState } from 'react'
import {
  ResponsiveContainer,
  ComposedChart,
  Bar,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ReferenceLine,
} from 'recharts'
import {
  isDailyPeriod,
  useDailyEvolution,
  useMonthlyEvolution,
  type PeriodOption,
} from '@/hooks/useEvolution'
import { useDailyBenchmarks, useMonthlyBenchmarks } from '@/hooks/useRentabilidade'
import { formatBRL, formatPercent } from '@/utils/format'
import TwrHelpPopover from '@/components/ui/TwrHelpPopover'

export type ChartViewMode = 'monthly' | 'cumulative'
export type TableViewMode = 'progressive' | 'matrix'

interface ChartPoint {
  period: string
  label: string
  fullLabel: string
  carteiraMes: number
  carteiraCrescimento: number
  carteiraDesdeInicio: number
  ibovMes?: number
  cdiMes?: number
  ipcaMes?: number
  ibovCrescimento?: number
  cdiCrescimento?: number
  ipcaCrescimento?: number
  pctCdiCrescimento?: number | null
  patrimonioFechamento: number
  resultadoAcumulado: number
  netExternalFlow: number
  dividendsDay: number
  isWeekend: boolean
  estimated: boolean
  partial: boolean
  snapshotDate: string
}

interface YearMatrixRow {
  year: string
  months: (number | null)[]
  ytdPct: number
  cumulativePct: number
}

const MONTH_SHORT = ['Jan', 'Fev', 'Mar', 'Abr', 'Mai', 'Jun', 'Jul', 'Ago', 'Set', 'Out', 'Nov', 'Dez']
const WEEKDAY_SHORT = ['Dom', 'Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb']

const PERIOD_OPTIONS: { label: string; value: PeriodOption }[] = [
  { label: '7 dias', value: '7d' },
  { label: '15 dias', value: '15d' },
  { label: '30 dias', value: '30d' },
  { label: '6 meses', value: '6m' },
  { label: '12 meses', value: '12m' },
  { label: '24 meses', value: '24m' },
  { label: 'Todo período', value: 'all' },
]

const DAILY_WINDOW_DAYS: Record<'7d' | '15d' | '30d', number> = {
  '7d': 7,
  '15d': 15,
  '30d': 30,
}

function ymToLabel(ym: string): string {
  const [year, month] = ym.split('-')
  return `${MONTH_SHORT[Number(month) - 1]}/${year.slice(2)}`
}

function isoToDayShort(iso: string): string {
  const [, month, day] = iso.slice(0, 10).split('-')
  return `${day}/${month}`
}

function isoToDayFull(iso: string): string {
  const parsed = new Date(`${iso.slice(0, 10)}T12:00:00`)
  const wd = WEEKDAY_SHORT[parsed.getDay()] ?? ''
  return `${parsed.toLocaleDateString('pt-BR')} (${wd})`
}

function isWeekendIso(iso: string): boolean {
  const day = new Date(`${iso.slice(0, 10)}T12:00:00`).getDay()
  return day === 0 || day === 6
}

function pct(value: number): string {
  return `${value >= 0 ? '+' : ''}${value.toFixed(2)}%`
}

function pnlColor(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value) || value === 0) return 'var(--color-text-muted)'
  return value > 0 ? 'var(--color-success)' : 'var(--color-notification)'
}

function formatSignedPct(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return '—'
  return `${value > 0 ? '+' : ''}${formatPercent(value)}`
}

interface RentabilidadeTooltipEntry {
  dataKey?: string | number
  name?: string
  value?: number | string | null
  color?: string
  payload?: ChartPoint
}

interface RentabilidadeTooltipProps {
  active?: boolean
  payload?: RentabilidadeTooltipEntry[]
}

function CustomTooltip({ active, payload }: RentabilidadeTooltipProps) {
  if (!active || !payload?.length) return null
  const point = payload[0]?.payload
  if (!point) return null

  return (
    <div
      className="chart-glass-tooltip"
      style={{
        padding: '10px 14px',
        fontSize: 'var(--text-xs)',
        minWidth: 200,
      }}
    >
      <p style={{ fontWeight: 700, color: 'var(--color-text)', marginBottom: 8, fontSize: '0.825rem' }}>
        {point.fullLabel}
      </p>
      {payload.map((entry) => (
        <div key={entry.dataKey} style={{ display: 'flex', justifyContent: 'space-between', gap: 16, color: entry.color, marginTop: 4 }}>
          <span>{entry.name}</span>
          <span style={{ fontWeight: 650, fontVariantNumeric: 'tabular-nums' }}>
            {entry.value != null ? pct(Number(entry.value)) : '—'}
          </span>
        </div>
      ))}
      <div
        style={{
          marginTop: 8,
          paddingTop: 6,
          borderTop: '1px solid var(--glass-border)',
          color: 'var(--color-text-faint)',
          fontSize: 10,
        }}
      >
        Fechamento de {new Date(`${point.snapshotDate}T12:00:00`).toLocaleDateString('pt-BR')}
        {point.estimated ? ' · estimado' : ''}
        {point.partial ? ' · cobertura parcial' : ''}
      </div>
    </div>
  )
}

export default function RentabilidadeChart({ portfolioId }: { portfolioId: number }) {
  const [period, setPeriod] = useState<PeriodOption>('12m')
  const [chartMode, setChartMode] = useState<ChartViewMode>('cumulative')
  const [tableMode, setTableMode] = useState<TableViewMode>('progressive')
  const [showIbov, setShowIbov] = useState(true)
  const [showCdi, setShowCdi] = useState(true)
  const [showIpca, setShowIpca] = useState(false)
  const [hideIdleWeekends, setHideIdleWeekends] = useState(false)

  const isDaily = isDailyPeriod(period)
  const dailyDays = isDaily ? DAILY_WINDOW_DAYS[period as '7d' | '15d' | '30d'] : 30
  const benchmarkMonths = period === 'all' ? 0 : period === '24m' ? 24 : period === '12m' ? 12 : 6

  const { data: monthly, isLoading: loadingMonthly } = useMonthlyEvolution(
    !isDaily ? portfolioId : null,
    period,
  )
  const { data: daily, isLoading: loadingDaily } = useDailyEvolution(
    isDaily ? portfolioId : null,
    period,
  )
  const { data: allMonthly } = useMonthlyEvolution(portfolioId, 'all')
  const { data: monthlyBenchmarks, isLoading: loadingMonthlyBenchmarks } = useMonthlyBenchmarks(
    portfolioId,
    benchmarkMonths,
    !isDaily,
  )
  const { data: dailyBenchmarks, isLoading: loadingDailyBenchmarks } = useDailyBenchmarks(
    portfolioId,
    dailyDays,
    isDaily,
  )

  const chartData = useMemo<ChartPoint[]>(() => {
    let accCarteiraFactor = 1
    let accIbovFactor = 1
    let accCdiFactor = 1
    let accIpcaFactor = 1
    let hasIbov = false
    let hasCdi = false
    let hasIpca = false

    if (isDaily) {
      const sortedSnapshots = [...(daily ?? [])].sort((a, b) =>
        a.date.slice(0, 10).localeCompare(b.date.slice(0, 10)),
      )
      const sortedBenchmarks = [...(dailyBenchmarks?.points ?? [])].sort((a, b) =>
        a.date.localeCompare(b.date),
      )
      let benchIdx = 0
      const firstDayKey = sortedSnapshots[0]?.date.slice(0, 10)
      if (firstDayKey) {
        while (benchIdx < sortedBenchmarks.length && sortedBenchmarks[benchIdx].date < firstDayKey) {
          benchIdx += 1
        }
      }

      return sortedSnapshots.map(point => {
        const dayKey = point.date.slice(0, 10)
        const carteiraDia = Number(point.daily_return_pct ?? 0)
        accCarteiraFactor *= 1 + carteiraDia / 100
        const carteiraCrescimento = Number(((accCarteiraFactor - 1) * 100).toFixed(4))
        const carteiraDesdeInicio = Number(point.accumulated_return_pct ?? carteiraCrescimento)

        // Compõe todos os retornos de benchmark ocorridos até dayKey (inclusive datas puladas por lacuna)
        let intervalIbovFactor = 1
        let intervalCdiFactor = 1
        let hasIntervalIbov = false
        let hasIntervalCdi = false
        while (benchIdx < sortedBenchmarks.length && sortedBenchmarks[benchIdx].date <= dayKey) {
          const b = sortedBenchmarks[benchIdx]
          if (b.ibov_daily_pct != null && Number.isFinite(b.ibov_daily_pct)) {
            intervalIbovFactor *= 1 + b.ibov_daily_pct / 100
            accIbovFactor *= 1 + b.ibov_daily_pct / 100
            hasIntervalIbov = true
            hasIbov = true
          }
          if (b.cdi_daily_pct != null && Number.isFinite(b.cdi_daily_pct)) {
            intervalCdiFactor *= 1 + b.cdi_daily_pct / 100
            accCdiFactor *= 1 + b.cdi_daily_pct / 100
            hasIntervalCdi = true
            hasCdi = true
          }
          benchIdx += 1
        }

        const ibovDia = hasIntervalIbov
          ? Number(((intervalIbovFactor - 1) * 100).toFixed(4))
          : undefined
        const cdiDia = hasIntervalCdi
          ? Number(((intervalCdiFactor - 1) * 100).toFixed(4))
          : undefined

        const ibovCrescimento = hasIbov ? Number(((accIbovFactor - 1) * 100).toFixed(4)) : undefined
        const cdiCrescimento = hasCdi ? Number(((accCdiFactor - 1) * 100).toFixed(4)) : undefined
        const pctCdiCrescimento =
          cdiCrescimento != null && Math.abs(cdiCrescimento) > 0.0001
            ? Number(((carteiraCrescimento / cdiCrescimento) * 100).toFixed(1))
            : null

        return {
          period: dayKey,
          label: isoToDayShort(dayKey),
          fullLabel: isoToDayFull(dayKey),
          carteiraMes: carteiraDia,
          carteiraCrescimento,
          carteiraDesdeInicio,
          ibovMes: ibovDia,
          cdiMes: cdiDia,
          ipcaMes: undefined,
          ibovCrescimento,
          cdiCrescimento,
          ipcaCrescimento: undefined,
          pctCdiCrescimento,
          patrimonioFechamento: Number(point.market_value ?? 0),
          resultadoAcumulado: Number(point.total_pnl ?? 0),
          netExternalFlow: Number(point.net_external_flow ?? 0),
          dividendsDay: Number(point.dividends_day ?? 0),
          isWeekend: isWeekendIso(dayKey),
          estimated: Boolean(point.return_is_estimated),
          partial: Boolean(point.has_partial_prices),
          snapshotDate: dayKey,
        }
      })
    }

    const benchmarkByPeriod = new Map(
      (monthlyBenchmarks?.points ?? []).map(point => [point.period, point]),
    )
    return (monthly ?? []).map(point => {
      const periodKey = point.period || point.date.slice(0, 7)
      const benchmark = benchmarkByPeriod.get(periodKey)
      const carteiraMes = Number(point.monthly_return_pct ?? 0)
      accCarteiraFactor *= 1 + carteiraMes / 100
      const carteiraCrescimento = Number(((accCarteiraFactor - 1) * 100).toFixed(4))
      const carteiraDesdeInicio = Number(point.accumulated_return_pct ?? carteiraCrescimento)

      const ibovMes = benchmark?.ibov_monthly_pct ?? undefined
      if (ibovMes != null && Number.isFinite(ibovMes)) {
        accIbovFactor *= 1 + ibovMes / 100
        hasIbov = true
      }
      const cdiMes = benchmark?.cdi_monthly_pct ?? undefined
      if (cdiMes != null && Number.isFinite(cdiMes)) {
        accCdiFactor *= 1 + cdiMes / 100
        hasCdi = true
      }
      const ipcaMes = benchmark?.ipca_monthly_pct ?? undefined
      if (ipcaMes != null && Number.isFinite(ipcaMes)) {
        accIpcaFactor *= 1 + ipcaMes / 100
        hasIpca = true
      }

      const ibovCrescimento = hasIbov ? Number(((accIbovFactor - 1) * 100).toFixed(4)) : undefined
      const cdiCrescimento = hasCdi ? Number(((accCdiFactor - 1) * 100).toFixed(4)) : undefined
      const ipcaCrescimento = hasIpca ? Number(((accIpcaFactor - 1) * 100).toFixed(4)) : undefined
      const pctCdiCrescimento =
        cdiCrescimento != null && Math.abs(cdiCrescimento) > 0.0001
          ? Number(((carteiraCrescimento / cdiCrescimento) * 100).toFixed(1))
          : null

      const monthLabel = ymToLabel(periodKey)
      return {
        period: periodKey,
        label: monthLabel,
        fullLabel: monthLabel,
        carteiraMes,
        carteiraCrescimento,
        carteiraDesdeInicio,
        ibovMes,
        cdiMes,
        ipcaMes,
        ibovCrescimento,
        cdiCrescimento,
        ipcaCrescimento,
        pctCdiCrescimento,
        patrimonioFechamento: Number(point.market_value ?? point.value ?? 0),
        resultadoAcumulado: Number(point.total_pnl ?? 0),
        netExternalFlow: Number(point.net_external_flow ?? 0),
        dividendsDay: Number(point.dividends_day ?? 0),
        isWeekend: false,
        estimated: Boolean(point.return_is_estimated),
        partial: Boolean(point.has_partial_prices),
        snapshotDate: point.date,
      }
    })
  }, [daily, dailyBenchmarks, isDaily, monthly, monthlyBenchmarks])

  const yearMatrix = useMemo<YearMatrixRow[]>(() => {
    const source = (allMonthly && allMonthly.length > 0 ? allMonthly : monthly) ?? []
    if (source.length === 0) return []

    const byYear = new Map<string, (number | null)[]>()
    let runningFactor = 1
    const cumulativeByYear = new Map<string, number>()

    for (const point of source) {
      const periodKey = point.period || point.date.slice(0, 7)
      const [year, monthStr] = periodKey.split('-')
      const monthIdx = Number(monthStr) - 1
      if (!year || monthIdx < 0 || monthIdx > 11) continue

      if (!byYear.has(year)) {
        byYear.set(year, Array(12).fill(null))
      }
      const mRet = Number(point.monthly_return_pct ?? 0)
      byYear.get(year)![monthIdx] = mRet
      runningFactor *= 1 + mRet / 100
      const persistedAcc = point.accumulated_return_pct
      cumulativeByYear.set(
        year,
        persistedAcc != null && Number.isFinite(Number(persistedAcc))
          ? Number(persistedAcc)
          : Number(((runningFactor - 1) * 100).toFixed(2)),
      )
    }

    const rows: YearMatrixRow[] = []
    for (const [year, months] of byYear.entries()) {
      let ytdFactor = 1
      for (const val of months) {
        if (val != null) {
          ytdFactor *= 1 + val / 100
        }
      }
      rows.push({
        year,
        months,
        ytdPct: Number(((ytdFactor - 1) * 100).toFixed(2)),
        cumulativePct: cumulativeByYear.get(year) ?? Number(((ytdFactor - 1) * 100).toFixed(2)),
      })
    }
    return rows.sort((a, b) => b.year.localeCompare(a.year))
  }, [allMonthly, monthly])

  const availability = isDaily ? dailyBenchmarks?.availability : monthlyBenchmarks?.availability
  const benchmarkButtons = [
    {
      label: 'IBOV',
      active: showIbov,
      available: availability?.IBOV.available ?? false,
      unavailableReason: 'Histórico persistido ainda indisponível',
      toggle: () => setShowIbov(value => !value),
    },
    {
      label: 'CDI',
      active: showCdi,
      available: availability?.CDI.available ?? false,
      unavailableReason: 'Histórico persistido ainda indisponível',
      toggle: () => setShowCdi(value => !value),
    },
    {
      label: 'IPCA',
      active: showIpca,
      available: !isDaily && (availability?.IPCA.available ?? false),
      unavailableReason: isDaily
        ? 'IPCA possui divulgação mensal (não aplicável na visão diária)'
        : 'Histórico persistido ainda indisponível',
      toggle: () => setShowIpca(value => !value),
    },
  ]

  const loading = isDaily
    ? (loadingDaily || loadingDailyBenchmarks)
    : (loadingMonthly || loadingMonthlyBenchmarks)
  const isCumulativeChart = chartMode === 'cumulative'
  const carteiraKey = isCumulativeChart ? 'carteiraCrescimento' : 'carteiraMes'
  const ibovKey = isCumulativeChart ? 'ibovCrescimento' : 'ibovMes'
  const cdiKey = isCumulativeChart ? 'cdiCrescimento' : 'cdiMes'
  const ipcaKey = isCumulativeChart ? 'ipcaCrescimento' : 'ipcaMes'

  const progressiveRows = useMemo(() => {
    const reversed = [...chartData].reverse()
    if (!isDaily || !hideIdleWeekends) return reversed
    return reversed.filter(
      row =>
        !row.isWeekend
        || Math.abs(row.carteiraMes) > 0.00001
        || Math.abs(row.netExternalFlow) > 0.001
        || Math.abs(row.dividendsDay) > 0.001,
    )
  }, [chartData, hideIdleWeekends, isDaily])

  return (
    <div className="flex flex-col gap-5">
      <div className="card overflow-hidden">
        <div className="section-card-header flex-wrap gap-3">
          <div className="flex flex-col">
            <div className="flex items-center gap-1.5">
              <span className="section-card-title">
                {isCumulativeChart
                  ? 'TWR em crescimento (acumulado)'
                  : isDaily
                    ? 'TWR diário'
                    : 'TWR mensal'}
              </span>
              <TwrHelpPopover />
            </div>
            <span className="text-xs mt-0.5" style={{ color: 'var(--color-text-faint)' }}>
              {isCumulativeChart
                ? `Evolução composta acumulada da carteira vs benchmarks (${isDaily ? 'visão diária' : 'visão mensal'})`
                : isDaily
                  ? 'Retornos diários fechados da carteira e benchmarks persistidos (CDI e IBOV)'
                  : 'Carteira e benchmarks mensais servidos por séries persistidas'}
            </span>
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            <div
              className="inline-flex rounded-full p-0.5"
              style={{ background: 'var(--color-surface-offset)', border: '1px solid var(--color-divider)' }}
            >
              <button
                type="button"
                onClick={() => setChartMode('cumulative')}
                className="px-2.5 py-1 rounded-full text-xs font-semibold transition-colors"
                style={{
                  background: isCumulativeChart ? 'var(--color-primary)' : 'transparent',
                  color: isCumulativeChart ? '#fff' : 'var(--color-text-muted)',
                }}
              >
                Em crescimento
              </button>
              <button
                type="button"
                onClick={() => setChartMode('monthly')}
                className="px-2.5 py-1 rounded-full text-xs font-semibold transition-colors"
                style={{
                  background: !isCumulativeChart ? 'var(--color-primary)' : 'transparent',
                  color: !isCumulativeChart ? '#fff' : 'var(--color-text-muted)',
                }}
              >
                {isDaily ? 'Dia a dia' : 'Mês a mês'}
              </button>
            </div>

            {benchmarkButtons.map(item => (
              <button
                key={item.label}
                type="button"
                onClick={item.toggle}
                disabled={!item.available}
                title={item.available ? undefined : item.unavailableReason}
                className="px-2.5 py-1 rounded-full text-xs font-semibold disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                style={{
                  border: '1px solid var(--color-divider)',
                  background: item.active && item.available ? 'oklch(from var(--color-primary) l c h / 0.12)' : 'transparent',
                  color: item.active && item.available ? 'var(--color-primary)' : 'var(--color-text-faint)',
                }}
              >
                {item.label}
              </button>
            ))}
            {PERIOD_OPTIONS.map(option => (
              <button
                key={option.value}
                type="button"
                onClick={() => setPeriod(option.value)}
                className="px-2.5 py-1 rounded-full text-xs font-semibold transition-colors"
                style={{
                  border: '1px solid var(--color-divider)',
                  background: period === option.value ? 'oklch(from var(--color-primary) l c h / 0.12)' : 'transparent',
                  color: period === option.value ? 'var(--color-primary)' : 'var(--color-text-muted)',
                }}
              >
                {option.label}
              </button>
            ))}
          </div>
        </div>

        <div className="section-card-body">
          {loading ? (
            <div className="animate-pulse rounded-lg" style={{ height: 280, background: 'var(--color-surface-offset)' }} />
          ) : chartData.length === 0 ? (
            <div className="flex items-center justify-center" style={{ height: 280 }}>
              <span className="text-xs" style={{ color: 'var(--color-text-faint)' }}>Sem snapshots para o período selecionado</span>
            </div>
          ) : (
            <ResponsiveContainer width="100%" height={280} style={{ touchAction: 'pan-y' }}>
              <ComposedChart data={chartData} margin={{ top: 8, right: 8, left: -14, bottom: 0 }}>
                <defs>
                  <linearGradient id="grad-carteira-bar" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="var(--color-primary)" stopOpacity={0.95} />
                    <stop offset="100%" stopColor="oklch(from var(--color-primary) l c h / 0.65)" />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="oklch(from var(--color-text) l c h / 0.06)" vertical={false} />
                <XAxis dataKey="label" tick={{ fontSize: 10, fill: 'var(--color-text-faint)' }} axisLine={false} tickLine={false} interval="preserveStartEnd" />
                <YAxis tickFormatter={value => `${value > 0 ? '+' : ''}${Number(value).toFixed(1)}%`} tick={{ fontSize: 10, fill: 'var(--color-text-faint)' }} axisLine={false} tickLine={false} width={54} />
                <Tooltip content={<CustomTooltip />} cursor={{ fill: 'oklch(from var(--color-text) l c h / 0.04)', radius: 4 }} />
                <ReferenceLine y={0} stroke="oklch(from var(--color-text) l c h / 0.18)" />
                {isCumulativeChart ? (
                  <Line
                    type="monotone"
                    dataKey={carteiraKey}
                    name="Carteira (TWR Acum.)"
                    stroke="var(--color-primary)"
                    strokeWidth={2.75}
                    dot={{ r: 3, fill: 'var(--color-primary)', strokeWidth: 0 }}
                    activeDot={{
                      r: 6,
                      stroke: 'var(--color-surface)',
                      strokeWidth: 2.5,
                      fill: 'var(--color-primary)',
                    }}
                  />
                ) : (
                  <Bar
                    dataKey={carteiraKey}
                    name={isDaily ? 'Carteira (TWR dia)' : 'Carteira (TWR)'}
                    fill="url(#grad-carteira-bar)"
                    radius={[5, 5, 0, 0]}
                    maxBarSize={32}
                  />
                )}
                {showIbov && availability?.IBOV.available && (
                  <Line type="monotone" dataKey={ibovKey} name={isCumulativeChart ? 'IBOV Acum.' : 'IBOV'} stroke="#f59e0b" connectNulls dot={false} strokeWidth={1.8} />
                )}
                {showCdi && availability?.CDI.available && (
                  <Line type="monotone" dataKey={cdiKey} name={isCumulativeChart ? 'CDI Acum.' : 'CDI'} stroke="#10b981" connectNulls dot={false} strokeWidth={1.8} />
                )}
                {!isDaily && showIpca && availability?.IPCA.available && (
                  <Line type="monotone" dataKey={ipcaKey} name={isCumulativeChart ? 'IPCA Acum.' : 'IPCA'} stroke="#a855f7" connectNulls dot={false} strokeWidth={1.8} />
                )}
              </ComposedChart>
            </ResponsiveContainer>
          )}

          <p className="text-[10px] mt-3" style={{ color: 'var(--color-text-faint)' }}>
            Nenhuma consulta externa é realizada pelo navegador. Somente snapshots fechados canônicos são exibidos; benchmarks sem histórico materializado permanecem indisponíveis.
          </p>
        </div>
      </div>

      {/* Tabela de Rentabilidade (Diária ou Mensal) e Matriz Anual */}
      <div className="card overflow-hidden">
        <div className="section-card-header flex-wrap gap-3">
          <div className="flex flex-col">
            <div className="flex items-center gap-1.5">
              <span className="section-card-title">
                {tableMode === 'progressive' && isDaily
                  ? 'Tabela de rentabilidade diária e acumulada'
                  : 'Tabela de rentabilidade mensal e acumulada'}
              </span>
              <TwrHelpPopover />
            </div>
            <span className="text-xs mt-0.5" style={{ color: 'var(--color-text-faint)' }}>
              {tableMode === 'progressive'
                ? isDaily
                  ? 'Retornos diários fechados (TWR) comparados a CDI e IBOV no período selecionado'
                  : 'Retornos compostos mês a mês comparados aos benchmarks'
                : 'Matriz histórica (Ano × Mês), retorno composto no ano e retorno acumulado desde o início'}
            </span>
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            {tableMode === 'progressive' && isDaily && (
              <label
                className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs cursor-pointer select-none"
                style={{
                  border: '1px solid var(--color-divider)',
                  color: 'var(--color-text-muted)',
                  background: hideIdleWeekends ? 'oklch(from var(--color-primary) l c h / 0.10)' : 'transparent',
                }}
              >
                <input
                  type="checkbox"
                  checked={hideIdleWeekends}
                  onChange={e => setHideIdleWeekends(e.target.checked)}
                  className="accent-[var(--color-primary)]"
                />
                Ocultar fins de semana sem movimentação
              </label>
            )}

            <div
              className="inline-flex rounded-full p-0.5"
              style={{ background: 'var(--color-surface-offset)', border: '1px solid var(--color-divider)' }}
            >
              <button
                type="button"
                onClick={() => setTableMode('progressive')}
                className="px-3 py-1 rounded-full text-xs font-semibold transition-colors"
                style={{
                  background: tableMode === 'progressive' ? 'var(--color-primary)' : 'transparent',
                  color: tableMode === 'progressive' ? '#fff' : 'var(--color-text-muted)',
                }}
              >
                {isDaily ? 'Evolução diária' : 'Evolução acumulada'}
              </button>
              <button
                type="button"
                onClick={() => setTableMode('matrix')}
                className="px-3 py-1 rounded-full text-xs font-semibold transition-colors"
                style={{
                  background: tableMode === 'matrix' ? 'var(--color-primary)' : 'transparent',
                  color: tableMode === 'matrix' ? '#fff' : 'var(--color-text-muted)',
                }}
              >
                Matriz anual (Ano × Mês)
              </button>
            </div>
          </div>
        </div>

        <div className="section-card-body table-responsive">
          {loading ? (
            <div className="flex flex-col gap-2">
              {[...Array(4)].map((_, i) => (
                <div key={i} className="h-9 skeleton rounded" />
              ))}
            </div>
          ) : chartData.length === 0 ? (
            <p className="text-xs py-4 text-center" style={{ color: 'var(--color-text-faint)' }}>
              Sem dados de rentabilidade para o período selecionado
            </p>
          ) : tableMode === 'progressive' ? (
            <table
              className="w-full min-w-[900px]"
              data-testid={isDaily ? 'rentabilidade-diaria-table' : 'rentabilidade-crescimento-table'}
            >
              <thead>
                <tr style={{ borderBottom: '1px solid oklch(from var(--color-text) l c h / 0.08)' }}>
                  {(isDaily
                    ? [
                        'Data',
                        'TWR no dia',
                        'TWR em crescimento (período)',
                        'TWR desde o início',
                        'CDI acum.',
                        '% do CDI',
                        'IBOV acum.',
                        'Fluxo líquido',
                        'Proventos',
                        'Patrimônio fechado',
                      ]
                    : [
                        'Mês',
                        'TWR no mês',
                        'TWR em crescimento (período)',
                        'TWR desde o início',
                        'CDI acum.',
                        '% do CDI',
                        'IBOV acum.',
                        'IPCA acum.',
                        'Patrimônio fechado',
                      ]
                  ).map((header, idx, arr) => (
                    <th
                      key={header}
                      className={`pb-2.5 text-xs font-medium ${idx === 0 ? 'text-left' : 'text-right'} ${idx < arr.length - 1 ? 'pr-3' : ''}`}
                      style={{ color: 'var(--color-text-faint)' }}
                    >
                      {header}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {progressiveRows.map(row => (
                  <tr
                    key={row.period}
                    className="border-b"
                    style={{
                      borderColor: 'oklch(from var(--color-text) l c h / 0.06)',
                      opacity: isDaily && row.isWeekend && row.carteiraMes === 0 ? 0.72 : 1,
                    }}
                  >
                    <td className="py-2.5 pr-3">
                      <div className="flex flex-col">
                        <div className="flex items-center gap-1.5">
                          <span className="text-xs font-semibold" style={{ color: 'var(--color-text)' }}>
                            {isDaily ? row.fullLabel : row.label}
                          </span>
                          {(row.partial || row.estimated) && (
                            <span
                              title={
                                row.partial
                                  ? 'Snapshot com cobertura parcial de preços'
                                  : 'Retorno marcado como estimado'
                              }
                              className="text-[10px] px-1.5 py-0.5 rounded-full font-medium"
                              style={{
                                background: 'oklch(from var(--color-warning, #f59e0b) l c h / 0.14)',
                                color: 'var(--color-warning, #d97706)',
                              }}
                            >
                              {row.partial ? 'Parcial' : 'Estimado'}
                            </span>
                          )}
                        </div>
                        {!isDaily && (
                          <span className="text-[10px]" style={{ color: 'var(--color-text-faint)' }}>
                            {new Date(`${row.snapshotDate}T12:00:00`).toLocaleDateString('pt-BR')}
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="py-2.5 pr-3 text-right">
                      <span className="text-xs tabular-nums font-medium" style={{ color: pnlColor(row.carteiraMes) }}>
                        {formatSignedPct(row.carteiraMes)}
                      </span>
                    </td>
                    <td className="py-2.5 pr-3 text-right">
                      <span className="text-xs tabular-nums font-semibold" style={{ color: pnlColor(row.carteiraCrescimento) }}>
                        {formatSignedPct(row.carteiraCrescimento)}
                      </span>
                    </td>
                    <td className="py-2.5 pr-3 text-right">
                      <span className="text-xs tabular-nums font-semibold" style={{ color: pnlColor(row.carteiraDesdeInicio) }}>
                        {formatSignedPct(row.carteiraDesdeInicio)}
                      </span>
                    </td>
                    <td className="py-2.5 pr-3 text-right">
                      <span className="text-xs tabular-nums" style={{ color: 'var(--color-text-muted)' }}>
                        {formatSignedPct(row.cdiCrescimento)}
                      </span>
                    </td>
                    <td className="py-2.5 pr-3 text-right">
                      <span
                        className="text-xs tabular-nums font-medium"
                        style={{
                          color:
                            row.pctCdiCrescimento == null
                              ? 'var(--color-text-muted)'
                              : row.pctCdiCrescimento >= 100
                                ? 'var(--color-success)'
                                : 'var(--color-text-muted)',
                        }}
                      >
                        {row.pctCdiCrescimento != null ? formatPercent(row.pctCdiCrescimento) : '—'}
                      </span>
                    </td>
                    <td className="py-2.5 pr-3 text-right">
                      <span className="text-xs tabular-nums" style={{ color: pnlColor(row.ibovCrescimento) }}>
                        {formatSignedPct(row.ibovCrescimento)}
                      </span>
                    </td>
                    {isDaily ? (
                      <>
                        <td className="py-2.5 pr-3 text-right">
                          <span className="text-xs tabular-nums" style={{ color: row.netExternalFlow !== 0 ? 'var(--color-text)' : 'var(--color-text-faint)' }}>
                            {row.netExternalFlow !== 0 ? formatBRL(row.netExternalFlow) : '—'}
                          </span>
                        </td>
                        <td className="py-2.5 pr-3 text-right">
                          <span className="text-xs tabular-nums" style={{ color: row.dividendsDay > 0 ? 'var(--color-success)' : 'var(--color-text-faint)' }}>
                            {row.dividendsDay > 0 ? formatBRL(row.dividendsDay) : '—'}
                          </span>
                        </td>
                      </>
                    ) : (
                      <td className="py-2.5 pr-3 text-right">
                        <span className="text-xs tabular-nums" style={{ color: 'var(--color-text-muted)' }}>
                          {formatSignedPct(row.ipcaCrescimento)}
                        </span>
                      </td>
                    )}
                    <td className="py-2.5 text-right">
                      <span className="text-xs tabular-nums font-medium" style={{ color: 'var(--color-text)' }}>
                        {formatBRL(row.patrimonioFechamento)}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <table className="w-full min-w-[880px]" data-testid="rentabilidade-matriz-anual-table">
              <thead>
                <tr style={{ borderBottom: '1px solid oklch(from var(--color-text) l c h / 0.08)' }}>
                  <th className="pb-2.5 pr-3 text-left text-xs font-medium" style={{ color: 'var(--color-text-faint)' }}>
                    Ano
                  </th>
                  {MONTH_SHORT.map(m => (
                    <th key={m} className="pb-2.5 pr-2 text-right text-xs font-medium" style={{ color: 'var(--color-text-faint)' }}>
                      {m}
                    </th>
                  ))}
                  <th className="pb-2.5 pr-3 text-right text-xs font-semibold" style={{ color: 'var(--color-text)' }}>
                    No Ano
                  </th>
                  <th className="pb-2.5 text-right text-xs font-semibold" style={{ color: 'var(--color-primary)' }}>
                    Acumulado desde o início
                  </th>
                </tr>
              </thead>
              <tbody>
                {yearMatrix.map(row => (
                  <tr
                    key={row.year}
                    className="border-b"
                    style={{ borderColor: 'oklch(from var(--color-text) l c h / 0.06)' }}
                  >
                    <td className="py-2.5 pr-3 text-xs font-semibold tabular-nums" style={{ color: 'var(--color-text)' }}>
                      {row.year}
                    </td>
                    {row.months.map((val, idx) => (
                      <td key={idx} className="py-2.5 pr-2 text-right text-xs tabular-nums" style={{ color: pnlColor(val) }}>
                        {val != null ? formatSignedPct(val) : '—'}
                      </td>
                    ))}
                    <td className="py-2.5 pr-3 text-right text-xs font-semibold tabular-nums" style={{ color: pnlColor(row.ytdPct) }}>
                      {formatSignedPct(row.ytdPct)}
                    </td>
                    <td className="py-2.5 text-right text-xs font-bold tabular-nums" style={{ color: pnlColor(row.cumulativePct) }}>
                      {formatSignedPct(row.cumulativePct)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  )
}
