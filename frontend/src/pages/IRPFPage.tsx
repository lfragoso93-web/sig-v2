import { Fragment, useState, useCallback, useEffect, useMemo } from 'react'
import {
  FileText,
  Download,
  Wallet,
  TrendingUp,
  Landmark,
  Banknote,
  ChevronDown,
  ChevronRight,
  BadgePercent,
  Calendar,
  Copy,
  Check,
  Globe,
  ShieldCheck,
  AlertTriangle,
} from 'lucide-react'
import { useAppStore } from '@/store/appStore'
import {
  useIRPFAnos,
  useIRPFCanonicalAnnualAssessment,
  useIRPFCanonicalAssetsAssessment,
  useIRPFCanonicalCapitalGainsAssessment,
  useIRPFCanonicalIncomeAssessment,
} from '@/hooks/useIRPF'
import { formatBRL } from '@/utils/format'
import { reconcileIRPFYear } from '@/utils/irpfYearSelection'
import KpiCard from '@/components/ui/KpiCard'
import SkeletonCard from '@/components/ui/SkeletonCard'
import EmptyState from '@/components/ui/EmptyState'
import api from '@/services/api'
import type {
  BemDireito,
  GanhoCapitalMensal,
  VendaMensal,
  IRPFCanonicalIncomeAssessment,
  IRPFCanonicalCapitalGainsAssessment,
} from '@/types/irpf'
import clsx from 'clsx'

const MESES = ['Jan','Fev','Mar','Abr','Mai','Jun','Jul','Ago','Set','Out','Nov','Dez']

function mesLabel(mes: string) {
  const [, m] = mes.split('-')
  return MESES[parseInt(m, 10) - 1] ?? mes
}

function dateBR(iso?: string | null) {
  if (!iso) return '—'
  const [y, m, d] = iso.split('-')
  return `${d}/${m}/${y}`
}

function signCls(v: number) {
  if (v > 0) return 'text-[var(--color-success)]'
  if (v < 0) return 'text-[var(--color-error)]'
  return 'text-[var(--color-text-muted)]'
}

const num = (v: string | number | undefined | null) => Number(v ?? 0)

function Badge({ label, color }: { label: string; color: string }) {
  return (
    <span
      className="px-2 py-0.5 rounded-full text-xs font-medium border whitespace-nowrap"
      style={{ background: `${color}18`, color, borderColor: `${color}38` }}
    >
      {label}
    </span>
  )
}

const STATUS_META: Record<string, { label: string; color: string }> = {
  darf_devida: { label: 'DARF a emitir', color: 'var(--color-error)' },
  acumulado_minimo: { label: 'Abaixo de R$ 10 — acumula, não emitir', color: 'var(--color-warning, #f59e0b)' },
  isento: { label: 'Isento (ações ≤ R$ 20 mil)', color: 'var(--color-success)' },
  prejuizo: { label: 'Prejuízo a compensar', color: 'var(--color-text-muted)' },
  compensado: { label: 'Prejuízo compensado', color: 'var(--color-primary)' },
  sem_imposto: { label: 'Sem imposto', color: 'var(--color-text-muted)' },
}

function StatusBadge({ status }: { status?: string }) {
  const meta = STATUS_META[status ?? 'sem_imposto'] ?? STATUS_META.sem_imposto
  return <Badge label={meta.label} color={meta.color} />
}

function CopyButton({ text, label = 'Copiar' }: { text: string; label?: string }) {
  const [copied, setCopied] = useState(false)
  return (
    <button
      type="button"
      className="btn btn-secondary"
      style={{ padding: '0.2rem 0.5rem', fontSize: '0.7rem' }}
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text)
          setCopied(true)
          setTimeout(() => setCopied(false), 1500)
        } catch {
          /* clipboard indisponível */
        }
      }}
    >
      {copied ? <Check size={11} /> : <Copy size={11} />}
      {copied ? 'Copiado' : label}
    </button>
  )
}

function Notice({ tone = 'info', children }: { tone?: 'info' | 'ok' | 'warn'; children: React.ReactNode }) {
  const color = tone === 'ok' ? '34, 197, 94' : tone === 'warn' ? '245, 158, 11' : '59, 130, 246'
  const Icon = tone === 'warn' ? AlertTriangle : ShieldCheck
  return (
    <div
      className="rounded-lg border px-3.5 py-2.5 text-xs flex gap-2 items-start"
      style={{ background: `rgba(${color}, 0.08)`, borderColor: `rgba(${color}, 0.35)`, color: 'var(--color-text)' }}
    >
      <Icon size={14} style={{ color: `rgb(${color})`, flexShrink: 0, marginTop: 1 }} />
      <div>{children}</div>
    </div>
  )
}

function IRPFSectionCard({
  icon: Icon,
  title,
  subtitle,
  badge,
  children,
  noBodyPadding = false,
}: {
  icon: React.ElementType
  title: string
  subtitle?: string
  badge?: React.ReactNode
  children: React.ReactNode
  noBodyPadding?: boolean
}) {
  return (
    <section className="card settings-card">
      <div className="settings-card-header flex-wrap">
        <div className="flex items-center gap-3 min-w-0">
          <span className="settings-card-icon" aria-hidden="true">
            <Icon size={15} strokeWidth={2} />
          </span>
          <div className="min-w-0">
            <h2 className="text-sm font-semibold leading-tight" style={{ color: 'var(--color-text)' }}>{title}</h2>
            {subtitle && (
              <p className="text-xs mt-0.5 leading-snug" style={{ color: 'var(--color-text-muted)' }}>{subtitle}</p>
            )}
          </div>
        </div>
        {badge && <div className="shrink-0">{badge}</div>}
      </div>
      <div className={noBodyPadding ? 'p-0' : 'settings-card-body'}>{children}</div>
    </section>
  )
}

function Empty({ label }: { label: string }) {
  return <div className="py-6 text-center text-xs" style={{ color: 'var(--color-text-muted)' }}>{label}</div>
}

function ErrorNotice({ label }: { label: string }) {
  return (
    <div
      className="rounded-lg border px-3.5 py-2.5 text-xs"
      style={{ background: 'rgba(239, 68, 68, 0.08)', borderColor: 'rgba(239, 68, 68, 0.35)', color: 'var(--color-error)' }}
    >
      {label}
    </div>
  )
}

function SimpleTable({
  headers,
  rows,
  footer,
  alignRightFrom = 2,
}: {
  headers: string[]
  rows: React.ReactNode[][]
  footer?: React.ReactNode[]
  alignRightFrom?: number
}) {
  return (
    <div className="table-responsive">
      <table className="table-dense">
        <thead>
          <tr>
            {headers.map((h, idx) => (
              <th key={h} style={{ textAlign: idx >= alignRightFrom ? 'right' : 'left' }}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {r.map((c, j) => (
                <td key={j} className={j >= alignRightFrom ? 'tabular-nums' : undefined} style={{ textAlign: j >= alignRightFrom ? 'right' : 'left' }}>{c}</td>
              ))}
            </tr>
          ))}
        </tbody>
        {footer && (
          <tfoot>
            <tr style={{ borderTop: '2px solid var(--color-divider)' }}>
              {footer.map((c, j) => (
                <td key={j} className="tabular-nums font-semibold" style={{ textAlign: j >= alignRightFrom ? 'right' : 'left', padding: '0.6rem 1rem' }}>{c}</td>
              ))}
            </tr>
          </tfoot>
        )}
      </table>
    </div>
  )
}

/* ------------------------------ Bens e Direitos ------------------------------ */

function BensDireitosTable({ data, year }: { data: BemDireito[]; year: number }) {
  const [open, setOpen] = useState<string | null>(null)
  if (!data.length) return <Empty label="Nenhum bem ou direito encontrado." />
  const totalPrev = data.reduce((s, b) => s + num(b.situacao_anterior_brl), 0)
  const totalCurr = data.reduce((s, b) => s + num(b.situacao_atual_brl ?? b.custo_total), 0)
  return (
    <div className="table-responsive">
      <table className="table-dense">
        <thead>
          <tr>
            <th>Grupo / Código</th>
            <th>Ativo</th>
            <th style={{ textAlign: 'right' }}>Qtd</th>
            <th style={{ textAlign: 'right' }}>{`31/12/${year - 1}`}</th>
            <th style={{ textAlign: 'right' }}>{`31/12/${year}`}</th>
            <th style={{ textAlign: 'right' }}>Discriminação</th>
          </tr>
        </thead>
        <tbody>
          {data.map(b => {
            const key = `${b.asset_type}-${b.ticker}`
            const isOpen = open === key
            return (
              <Fragment key={key}>
                <tr>
                  <td className="tabular-nums text-xs" style={{ whiteSpace: 'nowrap' }}>
                    <span className="font-semibold">{b.codigo_grupo || '—'} / {b.codigo_irpf}</span>
                    <div style={{ color: 'var(--color-text-muted)' }}>{b.pais_codigo}</div>
                  </td>
                  <td>
                    <div className="font-medium" style={{ color: 'var(--color-text)' }}>{b.nome || b.ticker}</div>
                    {b.nome && b.nome !== b.ticker && (
                      <div className="text-xs" style={{ color: 'var(--color-text-muted)' }}>{b.ticker}</div>
                    )}
                    {b.encerrada_no_ano && <Badge label="Encerrada no ano" color="var(--color-warning, #f59e0b)" />}
                    {b.is_isento_ir && <Badge label="Isento de IR" color="var(--color-success)" />}
                  </td>
                  <td className="tabular-nums" style={{ textAlign: 'right' }}>
                    {b.quantidade.toLocaleString('pt-BR', { maximumFractionDigits: 6 })}
                  </td>
                  <td className="tabular-nums" style={{ textAlign: 'right' }}>{formatBRL(num(b.situacao_anterior_brl))}</td>
                  <td className="tabular-nums font-semibold" style={{ textAlign: 'right' }}>{formatBRL(num(b.situacao_atual_brl ?? b.custo_total))}</td>
                  <td style={{ textAlign: 'right' }}>
                    <div className="inline-flex gap-1">
                      <button type="button" className="btn btn-secondary" style={{ padding: '0.2rem 0.5rem', fontSize: '0.7rem' }} onClick={() => setOpen(isOpen ? null : key)}>
                        {isOpen ? <ChevronDown size={11} /> : <ChevronRight size={11} />} Ver
                      </button>
                      {b.discriminacao && <CopyButton text={b.discriminacao} />}
                    </div>
                  </td>
                </tr>
                {isOpen && (
                  <tr key={`${key}-d`}>
                    <td colSpan={6} className="text-xs" style={{ color: 'var(--color-text-muted)', whiteSpace: 'normal' }}>
                      <div className="font-medium" style={{ color: 'var(--color-text)' }}>{b.descricao_codigo}</div>
                      {b.discriminacao}
                    </td>
                  </tr>
                )}
              </Fragment>
            )
          })}
        </tbody>
        <tfoot>
          <tr style={{ borderTop: '2px solid var(--color-divider)' }}>
            <td colSpan={3} className="text-xs font-semibold" style={{ padding: '0.75rem 1rem' }}>Total</td>
            <td className="tabular-nums font-semibold" style={{ textAlign: 'right' }}>{formatBRL(totalPrev)}</td>
            <td className="tabular-nums font-bold" style={{ textAlign: 'right', color: 'var(--color-primary)' }}>{formatBRL(totalCurr)}</td>
            <td />
          </tr>
        </tfoot>
      </table>
    </div>
  )
}

/* ------------------------------ Renda Variável ------------------------------ */

function VendasDetalhe({ vendas }: { vendas: VendaMensal[] }) {
  return (
    <SimpleTable
      headers={['Data', 'Ticker', 'Qtd', 'Preço Venda', 'Custo Médio', 'Resultado', 'Alíquota', 'Tipo']}
      alignRightFrom={2}
      rows={vendas.map(v => [
        dateBR(v.data),
        <span className="font-medium">{v.ticker}</span>,
        v.quantidade.toLocaleString('pt-BR', { maximumFractionDigits: 4 }),
        formatBRL(v.preco_venda),
        formatBRL(v.custo_aquisicao),
        <span className={clsx('font-semibold', signCls(v.lucro_bruto))}>{formatBRL(v.lucro_bruto)}</span>,
        `${Math.round((v.aliquota ?? 0.15) * 100)}%`,
        v.is_day_trade
          ? <Badge label="Day Trade" color="var(--color-error)" />
          : v.is_isento
            ? <Badge label="Isento" color="var(--color-success)" />
            : <Badge label="Comum" color="var(--color-text-muted)" />,
      ])}
    />
  )
}

function RendaVariavelTable({
  data,
  paidMonths,
  onTogglePaid,
}: {
  data: GanhoCapitalMensal[]
  paidMonths: Set<string>
  onTogglePaid: (month: string) => void
}) {
  const [expanded, setExpanded] = useState<Set<string>>(new Set())
  const toggle = (mes: string) =>
    setExpanded(prev => {
      const next = new Set(prev)
      if (next.has(mes)) next.delete(mes)
      else next.add(mes)
      return next
    })

  if (!data.length) return <Empty label="Nenhuma venda em bolsa no ano." />

  return (
    <div className="flex flex-col gap-2.5">
      {data.map(gm => {
        const isOpen = expanded.has(gm.mes)
        const isPaid = paidMonths.has(gm.mes)
        return (
          <div key={gm.mes} className="rounded-lg overflow-hidden" style={{ border: '1px solid oklch(from var(--color-text) l c h / 0.08)' }}>
            <button
              type="button"
              onClick={() => toggle(gm.mes)}
              className="w-full flex items-center flex-wrap gap-3 px-4 py-3 text-left"
              style={{ background: 'var(--color-surface-offset)' }}
            >
              {isOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
              <span className="font-semibold text-sm w-10">{mesLabel(gm.mes)}</span>
              <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>Vendas: {formatBRL(gm.total_vendas)}</span>
              <span className={clsx('text-xs font-medium', signCls(gm.lucro_bruto))}>Resultado: {formatBRL(gm.lucro_bruto)}</span>
              <span className="ml-auto flex items-center gap-2">
                <StatusBadge status={gm.status_darf} />
                {gm.ir_a_recolher > 0 && <Badge label={`DARF 6015 ${formatBRL(gm.ir_a_recolher)}`} color="var(--color-error)" />}
              </span>
            </button>
            {isOpen && (
              <div className="p-4 flex flex-col gap-3">
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                  {[
                    { label: 'Vendas de ações (limite R$ 20 mil)', value: gm.total_vendas_acoes_swing ?? 0 },
                    { label: 'Lucro isento (Cód. 20)', value: gm.isencao_aplicada },
                    { label: 'Prejuízo compensado', value: (gm.prejuizo_compensado_swing ?? 0) + (gm.prejuizo_compensado_day_trade ?? 0) },
                    { label: 'Base de cálculo', value: gm.base_calculo },
                    { label: 'IR operações comuns', value: gm.ir_devido_swing },
                    { label: 'IR Day Trade (20%)', value: gm.ir_devido_day_trade },
                    { label: 'IRRF (dedo-duro) abatido', value: gm.ir_retido_fonte },
                    { label: 'Saldo < R$ 10 transportado', value: gm.saldo_acumulado_final ?? 0 },
                  ].map(({ label, value }) => (
                    <div key={label} className="rounded-lg p-3" style={{ background: 'var(--color-surface-offset)' }}>
                      <p className="text-xs" style={{ color: 'var(--color-text-muted)' }}>{label}</p>
                      <p className="text-sm font-semibold tabular-nums mt-0.5">{formatBRL(value)}</p>
                    </div>
                  ))}
                </div>
                {gm.ir_a_recolher > 0 ? (
                  <Notice tone="warn">
                    Emitir <b>DARF código 6015</b> no valor de <b>{formatBRL(gm.ir_a_recolher)}</b> com vencimento em{' '}
                    <b>{dateBR(gm.vencimento_darf)}</b> (último dia útil do mês seguinte).{' '}
                    <button type="button" className="underline font-semibold" onClick={() => onTogglePaid(gm.mes)}>
                      {isPaid ? 'Marcado como pago ✓' : 'Marcar como pago'}
                    </button>
                  </Notice>
                ) : gm.status_darf === 'acumulado_minimo' ? (
                  <Notice tone="info">Imposto do mês abaixo de R$ 10,00: <b>não emita DARF</b>; o valor é somado ao próximo mês com imposto.</Notice>
                ) : (
                  <Notice tone="ok">Nenhum DARF a emitir neste mês.</Notice>
                )}
                <VendasDetalhe vendas={gm.vendas} />
              </div>
            )}
          </div>
        )
      })}
    </div>
  )
}

/* ------------------------------ Página ------------------------------ */

const TABS = [
  { key: 'resumo',      label: 'Resumo & Checklist',   icon: FileText },
  { key: 'bens',        label: 'Bens e Direitos',      icon: Wallet },
  { key: 'isentos',     label: 'Rendimentos Isentos',  icon: Banknote },
  { key: 'exclusiva',   label: 'Tributação Exclusiva', icon: BadgePercent },
  { key: 'renda_var',   label: 'Renda Variável & DARF', icon: TrendingUp },
  { key: 'exterior',    label: 'Exterior & Cripto',    icon: Globe },
] as const

type Tab = typeof TABS[number]['key']

function IsentosSection({ income }: { income?: IRPFCanonicalIncomeAssessment }) {
  if (!income) return null
  const acoes = income.dividendos_acoes_br ?? []
  const fiis = income.rendimentos_fii ?? []
  const rf = income.renda_fixa_isenta ?? []
  const amort = income.amortizacoes_fii ?? []
  const lucro20k = num(income.lucro_isento_acoes_20k_brl)
  const sum = (arr: { total_recebido: number }[]) => arr.reduce((s, i) => s + i.total_recebido, 0)
  return (
    <>
      <Notice tone="ok">Ficha <b>Rendimentos Isentos e Não Tributáveis</b>. Nada aqui gera DARF. Informe por fonte pagadora (CNPJ do Informe de Rendimentos).</Notice>
      <IRPFSectionCard icon={Banknote} title="Código 09 — Lucros e dividendos recebidos" subtitle="Dividendos de ações brasileiras" badge={<Badge label={formatBRL(sum(acoes))} color="var(--color-success)" />} noBodyPadding={acoes.length > 0}>
        {acoes.length ? (
          <SimpleTable headers={['Ativo', 'Pagamentos', 'Valor']} alignRightFrom={1}
            rows={acoes.map(d => [<><b>{d.ticker}</b> <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>{d.nome !== d.ticker ? d.nome : ''}</span></>, d.quantidade_pgtos, formatBRL(d.total_recebido)])}
            footer={['Total', '', formatBRL(sum(acoes))]} />
        ) : <Empty label="Nenhum dividendo de ações no ano." />}
      </IRPFSectionCard>
      <IRPFSectionCard icon={Banknote} title="Código 26 — Outros (Rendimentos de FIIs)" subtitle="Rendimentos mensais de Fundos Imobiliários / FIAGRO" badge={<Badge label={formatBRL(sum(fiis))} color="var(--color-success)" />} noBodyPadding={fiis.length > 0}>
        {fiis.length ? (
          <SimpleTable headers={['Fundo', 'Pagamentos', 'Valor']} alignRightFrom={1}
            rows={fiis.map(d => [<b>{d.ticker}</b>, d.quantidade_pgtos, formatBRL(d.total_recebido)])}
            footer={['Total', '', formatBRL(sum(fiis))]} />
        ) : <Empty label="Nenhum rendimento de FII no ano." />}
      </IRPFSectionCard>
      <IRPFSectionCard icon={TrendingUp} title="Código 20 — Ganhos líquidos em ações (vendas ≤ R$ 20 mil/mês)" subtitle="Soma dos lucros em meses com vendas de ações até R$ 20.000" badge={<Badge label={formatBRL(lucro20k)} color="var(--color-success)" />}>
        <div className="text-sm">Valor a informar: <b>{formatBRL(lucro20k)}</b> <CopyButton text={lucro20k.toFixed(2).replace('.', ',')} /></div>
      </IRPFSectionCard>
      <IRPFSectionCard icon={ShieldCheck} title="Código 12 — Rendimentos de Renda Fixa isenta" subtitle="LCI, LCA, CRI, CRA, LIG e Debêntures Incentivadas" badge={<Badge label={formatBRL(num(income.total_renda_fixa_isenta_brl))} color="var(--color-success)" />} noBodyPadding={rf.length > 0}>
        {rf.length ? (
          <SimpleTable headers={['Título', 'Resgate', 'Valor resgatado', 'Rendimento']} alignRightFrom={2}
            rows={rf.map(r => [<><b>{r.nome}</b><div className="text-xs" style={{ color: 'var(--color-text-muted)' }}>{r.product_type}{r.emissor ? ` · ${r.emissor}` : ''}</div></>, dateBR(r.data_resgate), formatBRL(r.valor_resgate_brl), formatBRL(r.rendimento_brl)])} />
        ) : <Empty label="Nenhum resgate de renda fixa isenta no ano." />}
      </IRPFSectionCard>
      {amort.length > 0 && (
        <Notice tone="info">
          <b>Amortizações de FII</b> ({amort.map(a => `${a.ticker} ${formatBRL(a.total_recebido)}`).join(', ')}) são devolução de capital:
          não declare como rendimento — elas reduzem o custo de aquisição em Bens e Direitos.
        </Notice>
      )}
    </>
  )
}

function ExclusivaSection({ income }: { income?: IRPFCanonicalIncomeAssessment }) {
  if (!income) return null
  const jcp = income.jcp ?? []
  const rf = income.renda_fixa_exclusiva ?? []
  return (
    <>
      <Notice tone="ok">Ficha <b>Rendimentos Sujeitos à Tributação Exclusiva/Definitiva</b>. O IR <b>já foi descontado na fonte</b> — <b>não emita DARF</b>.</Notice>
      <IRPFSectionCard icon={BadgePercent} title="Código 10 — Juros sobre Capital Próprio" subtitle="Informe o valor LÍQUIDO recebido (após os 15% retidos)" badge={<Badge label={formatBRL(num(income.total_jcp_net_brl))} color="var(--color-primary)" />} noBodyPadding={jcp.length > 0}>
        {jcp.length ? (
          <SimpleTable headers={['Ativo', 'Bruto', 'IR retido (15%)', 'Valor a declarar']} alignRightFrom={1}
            rows={jcp.map(j => [<b>{j.ticker}</b>, formatBRL(j.total_bruto), formatBRL(j.ir_retido), <b>{formatBRL(j.total_liquido)}</b>])}
            footer={['Total', formatBRL(num(income.total_jcp_gross_brl)), formatBRL(num(income.total_jcp_withholding_brl)), formatBRL(num(income.total_jcp_net_brl))]} />
        ) : <Empty label="Nenhum JCP recebido no ano." />}
      </IRPFSectionCard>
      <IRPFSectionCard icon={Landmark} title="Código 06 — Aplicações financeiras (Renda Fixa e Tesouro Direto)" subtitle="CDB, RDB, LC, Debêntures comuns e Tesouro Direto — IR regressivo retido no resgate" badge={<Badge label={formatBRL(num(income.total_renda_fixa_exclusiva_brl))} color="var(--color-primary)" />} noBodyPadding={rf.length > 0}>
        {rf.length ? (
          <SimpleTable headers={['Título', 'Resgate', 'Valor resgatado', 'Rendimento estimado']} alignRightFrom={2}
            rows={rf.map(r => [<><b>{r.nome}</b><div className="text-xs" style={{ color: 'var(--color-text-muted)' }}>{r.product_type}{r.emissor ? ` · ${r.emissor}` : ''}</div></>, dateBR(r.data_resgate), formatBRL(r.valor_resgate_brl), formatBRL(r.rendimento_brl)])} />
        ) : <Empty label="Nenhum resgate tributado na fonte no ano." />}
      </IRPFSectionCard>
      {rf.length > 0 && <Notice tone="info">O rendimento do Código 06 é estimado pelo principal aplicado. Use o valor líquido do Informe de Rendimentos da instituição.</Notice>}
    </>
  )
}

function ExteriorSection({
  gains,
  income,
}: {
  gains?: IRPFCanonicalCapitalGainsAssessment
  income?: IRPFCanonicalIncomeAssessment
}) {
  const ext = gains?.exterior
  const cripto = gains?.cripto_mensal ?? []
  const divExt = income?.dividendos_exterior ?? []
  if (!ext?.operacoes?.length && !cripto.length && !divExt.length) {
    return <Empty label="Nenhuma operação no exterior, BDR com dividendos ou criptoativo no ano." />
  }
  return (
    <>
      {(ext?.operacoes?.length ?? 0) > 0 && ext && (
        <IRPFSectionCard icon={Globe} title="Alienações no exterior — Lei 14.754/2023" subtitle={ext.regime}>
          <Notice tone="info">{ext.observacao}</Notice>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mt-3">
            {[['Vendas', ext.total_vendas_brl], ['Custo', ext.total_custo_brl], ['Resultado', ext.resultado_liquido_brl], ['IR estimado na DAA (15%)', ext.imposto_estimado_daa]].map(([l, v]) => (
              <div key={l as string} className="rounded-lg p-3" style={{ background: 'var(--color-surface-offset)' }}>
                <p className="text-xs" style={{ color: 'var(--color-text-muted)' }}>{l}</p>
                <p className="text-sm font-semibold tabular-nums">{formatBRL(v as number)}</p>
              </div>
            ))}
          </div>
        </IRPFSectionCard>
      )}
      {divExt.length > 0 && (
        <IRPFSectionCard icon={Globe} title="Dividendos do exterior e de BDRs" subtitle="Não são dividendos isentos do Brasil" noBodyPadding>
          <SimpleTable headers={['Ativo', 'Regime', 'Bruto', 'Retido no exterior', 'Líquido']} alignRightFrom={2}
            rows={divExt.map(d => [<b>{d.ticker}</b>, <span className="text-xs">{d.regime}</span>, formatBRL(d.total_bruto_brl), formatBRL(d.imposto_retido_brl), formatBRL(d.total_liquido_brl)])} />
        </IRPFSectionCard>
      )}
      {cripto.length > 0 && (
        <IRPFSectionCard icon={Wallet} title="Criptoativos" subtitle={cripto[0].regime} noBodyPadding>
          <SimpleTable headers={['Mês', 'Vendas', 'Resultado', 'Situação']} alignRightFrom={1}
            rows={cripto.map(c => [mesLabel(c.mes), formatBRL(c.total_vendas_brl), formatBRL(c.lucro_bruto_brl),
              c.isento_limite_35k ? <Badge label="Isento (≤ R$ 35 mil)" color="var(--color-success)" /> : <Badge label="Apurar no GCAP (DARF 4600)" color="var(--color-error)" />])} />
        </IRPFSectionCard>
      )}
    </>
  )
}

export default function IRPFPage() {
  const portfolioId = useAppStore(s => s.selectedPortfolioId)
  const currentYear = new Date().getFullYear()
  const fallbackYear = currentYear - 1

  const [selectedYear, setSelectedYear] = useState<number>(fallbackYear)
  const [activeTab, setActiveTab] = useState<Tab>('resumo')
  const [downloading, setDownloading] = useState(false)
  const [downloadingCSV, setDownloadingCSV] = useState(false)
  const [paidDARFMonths, setPaidDARFMonths] = useState<Set<string>>(new Set())

  const paidDARFStorageKey = useMemo(
    () => portfolioId && selectedYear ? `sgi.irpf.darf.paid.${portfolioId}.${selectedYear}` : null,
    [portfolioId, selectedYear],
  )

  const { data: anos, isLoading: loadingAnos } = useIRPFAnos(portfolioId)

  useEffect(() => {
    setSelectedYear(current => reconcileIRPFYear(current, anos, fallbackYear))
    setActiveTab('resumo')
  }, [portfolioId, anos, fallbackYear])

  useEffect(() => {
    if (!paidDARFStorageKey) {
      setPaidDARFMonths(new Set())
      return
    }
    try {
      const stored = window.localStorage.getItem(paidDARFStorageKey)
      const months = stored ? JSON.parse(stored) : []
      setPaidDARFMonths(new Set(Array.isArray(months) ? months : []))
    } catch {
      setPaidDARFMonths(new Set())
    }
  }, [paidDARFStorageKey])

  const togglePaidDARFMonth = useCallback((month: string) => {
    if (!paidDARFStorageKey) return
    setPaidDARFMonths(previous => {
      const next = new Set(previous)
      if (next.has(month)) next.delete(month)
      else next.add(month)
      window.localStorage.setItem(paidDARFStorageKey, JSON.stringify([...next].sort()))
      return next
    })
  }, [paidDARFStorageKey])

  const { data: canonicalAssessment, isLoading: loadingCanonicalAssessment, isError: isCanonicalAssessmentError } =
    useIRPFCanonicalAnnualAssessment(portfolioId, selectedYear)
  const { data: canonicalAssets, isLoading: loadingCanonicalAssets, isError: isCanonicalAssetsError } =
    useIRPFCanonicalAssetsAssessment(portfolioId, selectedYear)
  const { data: canonicalCapitalGains, isLoading: loadingCanonicalCapitalGains, isError: isCanonicalCapitalGainsError } =
    useIRPFCanonicalCapitalGainsAssessment(portfolioId, selectedYear)
  const { data: canonicalIncome, isLoading: loadingCanonicalIncome, isError: isCanonicalIncomeError } =
    useIRPFCanonicalIncomeAssessment(portfolioId, selectedYear)

  const download = useCallback(async (kind: 'pdf' | 'csv') => {
    if (!portfolioId || !selectedYear) return
    const setBusy = kind === 'pdf' ? setDownloading : setDownloadingCSV
    setBusy(true)
    try {
      const url = kind === 'pdf'
        ? `/portfolios/${portfolioId}/irpf/${selectedYear}/pdf`
        : `/portfolios/${portfolioId}/irpf/${selectedYear}/csv`
      const res = await api.get(url, { responseType: 'blob' })
      const blobUrl = URL.createObjectURL(new Blob([res.data], { type: kind === 'pdf' ? 'application/pdf' : 'text/csv' }))
      const a = document.createElement('a')
      a.href = blobUrl
      a.download = `irpf_${selectedYear}_carteira${portfolioId}.${kind}`
      a.click()
      URL.revokeObjectURL(blobUrl)
    } finally {
      setBusy(false)
    }
  }, [portfolioId, selectedYear])

  if (!portfolioId) {
    return (
      <div className="p-6">
        <EmptyState icon={Landmark} title="Nenhuma carteira selecionada" description="Selecione uma carteira no menu superior para visualizar o IRPF." />
      </div>
    )
  }

  const paymentDue = num(canonicalAssessment?.total_payment_due_brl)
  const accumulatedTax = num(canonicalAssessment?.closing_accumulated_tax_brl)
  const commonLoss = num(canonicalAssessment?.closing_common_loss_carryforward_total_brl)
  const dtLoss = num(canonicalAssessment?.closing_day_trade_loss_carryforward_brl)
  const bensDireitos = canonicalAssets?.items ?? []
  const ganhosCapital = canonicalCapitalGains?.months ?? []
  const income = canonicalIncome
  const totalIsentos =
    num(income?.total_dividends_brl) + num(income?.lucro_isento_acoes_20k_brl) + num(income?.total_renda_fixa_isenta_brl)
  const totalExclusiva = num(income?.total_jcp_net_brl) + num(income?.total_renda_fixa_exclusiva_brl)
  const darfMonths = ganhosCapital.filter(m => m.ir_a_recolher > 0)
  const unpaid = darfMonths.filter(m => !paidDARFMonths.has(m.mes))

  return (
    <div className="page-container">
      <div className="flex items-center justify-between sm:justify-end gap-2 flex-wrap">
        <div
          className="inline-flex items-center rounded-lg px-2.5 gap-2"
          style={{ height: '2.15rem', background: 'var(--color-surface-2)', border: '1px solid oklch(from var(--color-text) l c h / 0.12)' }}
        >
          <Calendar size={13} style={{ color: 'var(--color-primary)', flexShrink: 0 }} />
          <span className="text-xs font-medium" style={{ color: 'var(--color-text-muted)' }}>Ano-base</span>
          <div className="relative flex items-center">
            <select
              aria-label="Selecionar ano-base do IRPF"
              value={selectedYear}
              onChange={e => setSelectedYear(Number(e.target.value))}
              className="appearance-none pl-1.5 pr-5 py-0.5 text-xs font-semibold tabular-nums cursor-pointer bg-transparent focus:outline-none"
              style={{ color: 'var(--color-text)', backgroundColor: 'var(--color-surface, #1e293b)' }}
              disabled={loadingAnos}
            >
              {(anos && anos.length > 0 ? anos : [fallbackYear]).map(y => (
                <option key={y} value={y} style={{ backgroundColor: 'var(--color-surface, #1e293b)', color: 'var(--color-text, #f8fafc)' }}>{y}</option>
              ))}
            </select>
            <ChevronDown size={12} className="absolute right-0.5 top-1/2 -translate-y-1/2 pointer-events-none" style={{ color: 'var(--color-text-muted)' }} />
          </div>
        </div>
        <button type="button" onClick={() => download('pdf')} disabled={downloading} className="btn btn-primary">
          <Download size={13} />{downloading ? 'Gerando...' : 'Exportar PDF'}
        </button>
        <button type="button" onClick={() => download('csv')} disabled={downloadingCSV} className="btn btn-secondary">
          <Download size={13} />{downloadingCSV ? 'Gerando...' : 'Exportar CSV'}
        </button>
      </div>

      <div className="kpi-grid">
        {loadingCanonicalAssessment ? (
          [...Array(4)].map((_, i) => <SkeletonCard key={i} />)
        ) : isCanonicalAssessmentError ? (
          <div className="col-span-full"><ErrorNotice label="Não foi possível carregar a apuração anual de IRPF." /></div>
        ) : (
          <>
            <KpiCard label="DARF a pagar (Cód. 6015)" value={formatBRL(paymentDue)}
              valueColor={paymentDue > 0 ? 'text-[var(--color-error)]' : 'text-[var(--color-success)]'}
              subLabel={paymentDue > 0 ? `${darfMonths.length} mês(es) com DARF` : 'Nenhum DARF no ano'} />
            <KpiCard label="Rendimentos isentos" value={formatBRL(totalIsentos)} valueColor="text-[var(--color-success)]" subLabel="Cód. 09, 26, 20 e 12" />
            <KpiCard label="Tributação exclusiva (já retido)" value={formatBRL(totalExclusiva)} subLabel="JCP + Renda Fixa/Tesouro — sem DARF" />
            <KpiCard label="Prejuízo a compensar" value={formatBRL(commonLoss + dtLoss)}
              valueColor={commonLoss + dtLoss > 0 ? 'text-[var(--color-error)]' : 'text-[var(--color-text-muted)]'}
              subLabel={`Comum ${formatBRL(commonLoss)} · DT ${formatBRL(dtLoss)}`} />
          </>
        )}
      </div>

      <div
        role="tablist"
        aria-label="Seções do relatório de IRPF"
        className="grid grid-cols-2 gap-1.5 p-1.5 rounded-xl w-full sm:inline-flex sm:flex-wrap sm:items-center sm:w-auto"
        style={{ background: 'var(--color-surface)', border: '1px solid oklch(from var(--color-text) l c h / 0.08)' }}
      >
        {TABS.map(({ key, label, icon: Icon }) => {
          const isActive = activeTab === key
          return (
            <button
              key={key}
              type="button"
              role="tab"
              aria-selected={isActive}
              onClick={() => setActiveTab(key)}
              className="min-h-[2.4rem] sm:min-h-[2.15rem] inline-flex items-center justify-start sm:justify-center gap-2 rounded-lg px-2.5 sm:px-3.5 py-2 sm:py-1.5 text-xs text-left leading-tight transition-colors"
              style={{
                background: isActive ? 'oklch(from var(--color-primary) l c h / 0.12)' : 'transparent',
                color: isActive ? 'var(--color-primary)' : 'var(--color-text-muted)',
                border: isActive ? '1px solid oklch(from var(--color-primary) l c h / 0.22)' : '1px solid transparent',
                fontWeight: isActive ? 600 : 500,
              }}
            >
              <Icon size={13} className="shrink-0" />
              <span className="truncate sm:whitespace-nowrap">{label}</span>
            </button>
          )
        })}
      </div>

      <div className="settings-stack">
        {activeTab === 'resumo' && (
          <IRPFSectionCard icon={FileText} title={`Checklist da declaração — ano-base ${selectedYear}`} subtitle="O que fazer com cada parte da sua carteira">
            <div className="flex flex-col gap-2">
              {loadingCanonicalCapitalGains || loadingCanonicalAssessment ? (
                <SkeletonCard />
              ) : isCanonicalCapitalGainsError || isCanonicalAssessmentError ? (
                <ErrorNotice label="Não foi possível confirmar o status de DARF mensal. Verifique a aba Renda Variável & DARF." />
              ) : unpaid.length > 0 ? (
                <Notice tone="warn">
                  <b>DARF pendente:</b> {unpaid.map(m => `${mesLabel(m.mes)} ${formatBRL(m.ir_a_recolher)} (venc. ${dateBR(m.vencimento_darf)})`).join(' · ')}.
                  DARF em atraso deve ser pago com multa e juros (Sicalc).
                </Notice>
              ) : (
                <Notice tone="ok">
                  {darfMonths.length || paymentDue > 0
                    ? 'Todos os DARFs do ano estão marcados como pagos.'
                    : 'Nenhum DARF de renda variável foi devido neste ano.'}
                </Notice>
              )}
              {accumulatedTax > 0 && (
                <Notice tone="info">Há {formatBRL(accumulatedTax)} de imposto abaixo do mínimo de R$ 10,00 acumulado para os próximos meses — não emita DARF agora.</Notice>
              )}
              <SimpleTable
                headers={['Ficha do Programa IRPF', 'Valor', 'Ação']}
                alignRightFrom={1}
                rows={[
                  ['Bens e Direitos (custo em 31/12)', formatBRL(num(canonicalAssets?.total_cost_brl)), <Badge label="Declarar" color="var(--color-primary)" />],
                  ['Isentos — Cód. 09 Dividendos de ações', formatBRL((income?.dividendos_acoes_br ?? []).reduce((s, i) => s + i.total_recebido, 0)), <Badge label="Sem DARF" color="var(--color-success)" />],
                  ['Isentos — Cód. 26 Rendimentos de FIIs', formatBRL((income?.rendimentos_fii ?? []).reduce((s, i) => s + i.total_recebido, 0)), <Badge label="Sem DARF" color="var(--color-success)" />],
                  ['Isentos — Cód. 20 Lucro em ações ≤ R$ 20 mil/mês', formatBRL(num(income?.lucro_isento_acoes_20k_brl)), <Badge label="Sem DARF" color="var(--color-success)" />],
                  ['Isentos — Cód. 12 Renda Fixa isenta', formatBRL(num(income?.total_renda_fixa_isenta_brl)), <Badge label="Sem DARF" color="var(--color-success)" />],
                  ['Exclusiva — Cód. 10 JCP (líquido)', formatBRL(num(income?.total_jcp_net_brl)), <Badge label="Já retido na fonte" color="var(--color-primary)" />],
                  ['Exclusiva — Cód. 06 Renda Fixa / Tesouro', formatBRL(num(income?.total_renda_fixa_exclusiva_brl)), <Badge label="Já retido na fonte" color="var(--color-primary)" />],
                  ['Renda Variável — DARF 6015', formatBRL(paymentDue), paymentDue > 0 ? <Badge label="Pagar DARF" color="var(--color-error)" /> : <Badge label="Nada a pagar" color="var(--color-success)" />],
                ]}
              />
              {loadingCanonicalIncome && <SkeletonCard />}
              {isCanonicalIncomeError && <ErrorNotice label="Não foi possível carregar Rendimentos." />}
            </div>
          </IRPFSectionCard>
        )}

        {activeTab === 'bens' && (
          <IRPFSectionCard icon={Wallet} title="Bens e Direitos" subtitle="Grupo/Código conforme tabela vigente da Receita. Use “Copiar” para colar a discriminação no programa."
            badge={bensDireitos.length > 0 ? <span className="badge badge-primary tabular-nums">{bensDireitos.length} itens</span> : undefined}
            noBodyPadding={bensDireitos.length > 0 && !loadingCanonicalAssets && !isCanonicalAssetsError}>
            {loadingCanonicalAssets ? <SkeletonCard /> : isCanonicalAssetsError
              ? <ErrorNotice label="Não foi possível carregar Bens e Direitos." />
              : <BensDireitosTable data={bensDireitos} year={selectedYear} />}
          </IRPFSectionCard>
        )}

        {activeTab === 'isentos' && (loadingCanonicalIncome ? <SkeletonCard /> : isCanonicalIncomeError
          ? <ErrorNotice label="Não foi possível carregar Rendimentos." /> : <IsentosSection income={income} />)}

        {activeTab === 'exclusiva' && (loadingCanonicalIncome ? <SkeletonCard /> : isCanonicalIncomeError
          ? <ErrorNotice label="Não foi possível carregar JCP." /> : <ExclusivaSection income={income} />)}

        {activeTab === 'renda_var' && (
          <IRPFSectionCard icon={TrendingUp} title="Renda Variável — apuração mensal (DARF 6015)"
            subtitle="Ações 15% (isenção até R$ 20 mil/mês), ETFs e BDRs 15%, FIIs 20%, Day Trade 20%. Prejuízos compensados por cesta; IRRF abatido; mínimo de R$ 10,00.">
            {loadingCanonicalCapitalGains ? <SkeletonCard /> : isCanonicalCapitalGainsError
              ? <ErrorNotice label="Não foi possível carregar Ganhos de Capital." />
              : <RendaVariavelTable data={ganhosCapital} paidMonths={paidDARFMonths} onTogglePaid={togglePaidDARFMonth} />}
          </IRPFSectionCard>
        )}

        {activeTab === 'exterior' && (loadingCanonicalCapitalGains || loadingCanonicalIncome
          ? <SkeletonCard />
          : <ExteriorSection gains={canonicalCapitalGains} income={income} />)}
      </div>

      <p className="text-xs" style={{ color: 'var(--color-text-faint)' }}>
        Relatório de apoio calculado a partir das suas transações. Confira sempre com os Informes de Rendimentos das corretoras e fontes pagadoras.
      </p>
    </div>
  )
}
