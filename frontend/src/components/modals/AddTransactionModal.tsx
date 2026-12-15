import { useEffect, useMemo, useRef, useState } from 'react'
import {
  X, TrendingUp, Building2, Globe, Landmark,
  Bitcoin, Banknote, BarChart2, CheckCircle2, Loader2, Zap, ArrowDownCircle, ArrowUpCircle, Globe2,
} from 'lucide-react'
import {
  FixedIncomeContractCreate,
  useCreateTransaction,
  useFixedIncomeContracts,
  useUpdateTransaction,
} from '@/hooks/useTransactions'
import { useAppStore } from '@/store/appStore'
import { useTickerQuote } from '@/hooks/useTickerQuote'
import { useTesouroSearch, TreasuryItem } from '@/hooks/useTesouroSearch'
import { useTickerSuggest, TickerSuggestion } from '@/hooks/useTickerSuggest'
import { useTreasuryPrice } from '@/hooks/useTreasuryPrice'
import { isFixedIncomeProductTaxExempt } from '@/utils/fixedIncomeTaxTreatment'
import { useEscapeKey } from '@/hooks/useEscapeKey'

interface Props { onClose: () => void }

type AssetTab = {
  key: string; label: string; icon: React.ReactNode
  assetType: string; currency: string
  tickerPlaceholder: string; tickerLabel: string
  extraFields?: 'renda_fixa' | 'tesouro'
  brapiEnabled?: boolean; brapiSuggestType?: string
}

const CRYPTO_SYNONYMS: Record<string, string> = {
  'BITCOIN': 'BTC',
  'ETHEREUM': 'ETH',
  'TETHER': 'USDT',
  'BINANCE COIN': 'BNB',
  'BINANCECOIN': 'BNB',
  'BNB': 'BNB',
  'SOLANA': 'SOL',
  'RIPPLE': 'XRP',
  'CARDANO': 'ADA',
  'DOGECOIN': 'DOGE',
  'POLKADOT': 'DOT',
  'AVALANCHE': 'AVAX',
  'CHAINLINK': 'LINK',
  'POLYGON': 'MATIC',
  'SHIBA INU': 'SHIB',
  'SHIBA': 'SHIB',
  'LITECOIN': 'LTC',
  'UNISWAP': 'UNI',
  'STELLAR': 'XLM',
  'MONERO': 'XMR',
  'COSMOS': 'ATOM',
  'BITCOIN CASH': 'BCH',
  'USD COIN': 'USDC',
}

const TABS: AssetTab[] = [
  { key: 'acao',       label: 'Ação',       icon: <TrendingUp size={12} />, assetType: 'ACAO',              currency: 'BRL', tickerLabel: 'Ticker',       tickerPlaceholder: 'ex: PETR4 ou Petrobras',    brapiEnabled: true,  brapiSuggestType: 'ACAO'              },
  { key: 'fii',        label: 'FII',        icon: <Building2  size={12} />, assetType: 'FII',               currency: 'BRL', tickerLabel: 'Ticker',       tickerPlaceholder: 'ex: MXRF11 ou Maxi Renda',  brapiEnabled: true,  brapiSuggestType: 'FII'               },
  { key: 'etf_br',     label: 'ETF BR',     icon: <BarChart2  size={12} />, assetType: 'ETF_NACIONAL',      currency: 'BRL', tickerLabel: 'Ticker',       tickerPlaceholder: 'ex: BOVA11 ou IVVB11',      brapiEnabled: true,  brapiSuggestType: 'ETF_NACIONAL'      },
  { key: 'bdr',        label: 'BDR',        icon: <Globe2     size={12} />, assetType: 'BDR',               currency: 'BRL', tickerLabel: 'Ticker',       tickerPlaceholder: 'ex: NVDC34 ou AAPL34',      brapiEnabled: true,  brapiSuggestType: 'BDR'               },
  { key: 'stock',      label: 'Stock',      icon: <Globe      size={12} />, assetType: 'STOCK',             currency: 'USD', tickerLabel: 'Ticker',       tickerPlaceholder: 'ex: AAPL ou Apple',         brapiEnabled: true,  brapiSuggestType: 'STOCK'             },
  { key: 'etf_int',    label: 'ETF INT',    icon: <Globe      size={12} />, assetType: 'ETF_INTERNACIONAL', currency: 'USD', tickerLabel: 'Ticker',       tickerPlaceholder: 'ex: VTI ou Vanguard',       brapiEnabled: true,  brapiSuggestType: 'ETF_INTERNACIONAL' },
  { key: 'tesouro',    label: 'Tesouro',    icon: <Landmark   size={12} />, assetType: 'TESOURO_DIRETO',    currency: 'BRL', tickerLabel: 'Título',       tickerPlaceholder: 'ex: Tesouro IPCA 2029',     brapiEnabled: false, extraFields: 'tesouro'        },
  { key: 'renda_fixa', label: 'Renda Fixa', icon: <Banknote   size={12} />, assetType: 'RENDA_FIXA',        currency: 'BRL', tickerLabel: 'Código/Nome',  tickerPlaceholder: 'ex: CDB Banco XP 110% CDI', brapiEnabled: false, extraFields: 'renda_fixa'     },
  { key: 'cripto',     label: 'Cripto',     icon: <Bitcoin    size={12} />, assetType: 'CRIPTO',            currency: 'BRL', tickerLabel: 'Ticker',       tickerPlaceholder: 'ex: BTC ou Bitcoin',        brapiEnabled: true,  brapiSuggestType: 'CRIPTO'            },
]

const RF_INDEXERS = ['CDI', 'IPCA', 'Prefixado', 'SELIC', 'IGP-M', 'Outro']
const TD_INDEXERS = ['IPCA+', 'Prefixado', 'SELIC']
const RF_PRODUCT_TYPES = [
  ['CDB', 'CDB'], ['RDB', 'RDB'], ['LCI', 'LCI'], ['LCA', 'LCA'],
  ['LC', 'LC'], ['LIG', 'LIG'], ['CRI', 'CRI'], ['CRA', 'CRA'],
  ['DEBENTURE', 'Debênture'], ['DEBENTURE_INCENTIVADA', 'Debênture incentivada'],
  ['LETRA_FINANCEIRA', 'Letra Financeira'], ['OUTRO', 'Outro'],
] as const
function getLocalTodayISO(): string {
  const now = new Date()
  const year = now.getFullYear()
  const month = String(now.getMonth() + 1).padStart(2, '0')
  const day = String(now.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}
const TODAY = getLocalTodayISO()

function canonicalContractIndexer(value: string): string | null {
  const map: Record<string, string> = {
    CDI: 'CDI', SELIC: 'SELIC', IPCA: 'IPCA_PLUS',
    'IPCA+': 'IPCA_PLUS', Prefixado: 'PREFIXADO', 'IGP-M': 'IGPM_PLUS',
  }
  return map[value] ?? null
}

function contractRateUnit(indexer: string | null): string | null {
  if (indexer === 'CDI' || indexer === 'SELIC') return 'PERCENT_OF_INDEXER'
  if (indexer === 'PREFIXADO') return 'ANNUAL_PERCENT'
  if (indexer === 'IPCA_PLUS' || indexer === 'IGPM_PLUS') return 'ANNUAL_SPREAD_PERCENT'
  return null
}

function formIndexer(indexer?: string | null): string {
  const map: Record<string, string> = {
    CDI: 'CDI', SELIC: 'SELIC', IPCA_PLUS: 'IPCA',
    PREFIXADO: 'Prefixado', IGPM_PLUS: 'IGP-M',
  }
  return indexer ? map[indexer] ?? '' : ''
}

function normalizeTreasurySearch(value: string | null | undefined) {
  return String(value ?? '')
    .trim()
    .toLowerCase()
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
}

function treasuryIdentity(item: TreasuryItem) {
  return normalizeTreasurySearch(item.slug || item.ticker || item.name)
}

function matchesTreasuryItem(item: TreasuryItem, value: string) {
  const normalized = normalizeTreasurySearch(value)
  if (!normalized) return false
  return [
    item.name,
    item.ticker,
    item.slug,
    item.slug || item.ticker,
  ].some(candidate => normalizeTreasurySearch(candidate) === normalized)
}

function uniqueTreasuryCatalogMatch(items: TreasuryItem[], value: string) {
  if (items.length !== 1) return null
  const normalized = normalizeTreasurySearch(value)
  if (!normalized) return null

  const item = items[0]
  const searchable = normalizeTreasurySearch(
    [item.name, item.ticker, item.slug].filter(Boolean).join(' '),
  )
  const terms = normalized.split(/\s+/).filter(Boolean)
  return terms.every(term => searchable.includes(term)) ? item : null
}

function inferTreasuryIndexer(value: string | null | undefined) {
  const normalized = normalizeTreasurySearch(value)
  if (normalized.includes('selic')) return 'SELIC'
  if (normalized.includes('ipca') || normalized.includes('renda') || normalized.includes('educa')) return 'IPCA+'
  if (normalized.includes('igp')) return 'IGP-M'
  if (normalized.includes('prefixado')) return 'Prefixado'
  return ''
}

function inferTreasuryMaturity(value: string | null | undefined) {
  const raw = String(value ?? '')
  const compactMatch = raw.match(/(\d{2})(\d{2})(20\d{2})$/)
  if (compactMatch) {
    const [, day, month, year] = compactMatch
    return `${year}-${month}-${day}`
  }

  const isoMatch = raw.match(/(20\d{2})-(\d{2})-(\d{2})/)
  if (isoMatch) {
    const [, year, month, day] = isoMatch
    return `${year}-${month}-${day}`
  }

  return ''
}

const fieldStyle: React.CSSProperties = { display: 'flex', flexDirection: 'column', gap: '0.3rem' }
const labelStyle: React.CSSProperties = {
  fontSize: 'var(--text-xs)', fontWeight: 500,
  color: 'var(--color-text-muted)', letterSpacing: '0.01em',
}
const inputStyle: React.CSSProperties = {
  width: '100%', padding: '0.5rem 0.75rem',
  borderRadius: 'var(--radius-md)',
  border: '1px solid oklch(from var(--color-text) l c h / 0.11)',
  background: 'var(--color-surface-2)',
  color: 'var(--color-text)',
  fontSize: 'var(--text-xs)',
  outline: 'none',
  transition: 'border-color 150ms ease, box-shadow 150ms ease',
  boxSizing: 'border-box',
}
const inputFocusStyle: React.CSSProperties = {
  borderColor: 'var(--color-primary)',
  boxShadow: '0 0 0 3px oklch(from var(--color-primary) l c h / 0.14)',
}

function Field({ label, required, badge, children, style }: {
  label: string; required?: boolean; badge?: React.ReactNode;
  children: React.ReactNode; style?: React.CSSProperties
}) {
  return (
    <div style={{ ...fieldStyle, ...style }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 4 }}>
        <label style={labelStyle}>
          {label}{required && <span style={{ color: 'var(--color-notification)', marginLeft: 2 }}>*</span>}
        </label>
        {badge}
      </div>
      {children}
    </div>
  )
}

function Input(props: React.InputHTMLAttributes<HTMLInputElement> & { highlight?: boolean }) {
  const { highlight, style, onFocus, onBlur, ...rest } = props
  return (
    <input
      {...rest}
      style={{
        ...inputStyle,
        ...(highlight ? { borderColor: 'oklch(from var(--color-primary) l c h / 0.5)' } : {}),
        ...style,
      }}
      onFocus={e => { Object.assign(e.target.style, inputFocusStyle); onFocus?.(e) }}
      onBlur={e  => {
        e.target.style.borderColor = highlight ? 'oklch(from var(--color-primary) l c h / 0.5)' : 'oklch(from var(--color-text) l c h / 0.11)'
        e.target.style.boxShadow = 'none'
        onBlur?.(e)
      }}
    />
  )
}

function Select(props: React.SelectHTMLAttributes<HTMLSelectElement>) {
  const { style, onFocus, onBlur, ...rest } = props
  return (
    <select
      {...rest}
      style={{ ...inputStyle, ...style }}
      onFocus={e => { Object.assign(e.target.style, inputFocusStyle); onFocus?.(e) }}
      onBlur={e  => {
        e.target.style.borderColor = 'oklch(from var(--color-text) l c h / 0.11)'
        e.target.style.boxShadow = 'none'
        onBlur?.(e)
      }}
    />
  )
}

// ── Toggle pill (Liquidez diária) ────────────────────────────────────────────
function TogglePill({ label, checked, onChange, disabled }: {
  label: string; checked: boolean; onChange: (v: boolean) => void; disabled?: boolean
}) {
  return (
    <button
      type="button"
      onClick={() => onChange(!checked)}
      disabled={disabled}
      style={{
        display: 'flex', alignItems: 'center', gap: 6,
        padding: '4px 10px',
        borderRadius: 'var(--radius-full)',
        border: checked
          ? '1px solid oklch(from var(--color-success) l c h / 0.35)'
          : '1px solid oklch(from var(--color-text) l c h / 0.15)',
        background: checked
          ? 'oklch(from var(--color-success) l c h / 0.12)'
          : 'var(--color-surface-2)',
        color: checked ? 'var(--color-success)' : 'var(--color-text-muted)',
        fontSize: 'var(--text-xs)', fontWeight: checked ? 600 : 400,
        cursor: disabled ? 'not-allowed' : 'pointer', opacity: disabled ? 0.72 : 1,
        transition: 'all 150ms ease',
        whiteSpace: 'nowrap',
      }}
    >
      <span style={{
        display: 'inline-block',
        width: 8, height: 8,
        borderRadius: '50%',
        background: checked ? 'var(--color-success)' : 'oklch(from var(--color-text) l c h / 0.25)',
        transition: 'background 150ms ease',
        flexShrink: 0,
      }} />
      {label}
    </button>
  )
}

// ── Extrai mensagem amigável do erro do backend ───────────────────────────────────
function extractErrorMessage(err: unknown): string {
  const e = err as {
    response?: { status?: number; data?: { detail?: unknown } }
    message?: string
  }
  const detail = e?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail
      .map((d: unknown) => {
        const msg = (d as { msg?: unknown })?.msg
        return typeof msg === 'string' ? msg : JSON.stringify(d)
      })
      .join('; ')
  }
  if (e?.response?.status === 422)
    return 'Dados inválidos. Verifique o ticker, tipo de ativo e a data.'
  if (e?.response?.status === 400) return typeof detail === 'string' ? detail : 'Operação inválida.'
  if (e?.response?.status === 401) return 'Sessão expirada. Faça login novamente.'
  if (e?.response?.status === 404) return 'Carteira não encontrada.'
  if (e?.message) return e.message
  return 'Erro ao salvar lançamento. Tente novamente.'
}

export function sanitizeDecimalInput(value: string, maxDecimals: number): string {
  if (!value) return ''
  const clean = value.replace(/[^\d.,]/g, '')
  const separatorMatch = clean.match(/[.,]/)
  if (!separatorMatch) {
    if (clean.length > 1 && clean.startsWith('0') && clean[1] !== '0') {
      return clean.replace(/^0+/, '')
    }
    return clean
  }
  const separator = separatorMatch[0]
  const sepIndex = separatorMatch.index!
  const integerPart = clean.slice(0, sepIndex).replace(/[.,]/g, '')
  const decimalPart = clean.slice(sepIndex + 1).replace(/[.,]/g, '').slice(0, maxDecimals)
  return `${integerPart}${separator}${decimalPart}`
}

export function formatRightToLeftDecimal(
  value: string,
  decimals: number = 2,
  options?: { allowEmpty?: boolean }
): string {
  if (!value) return options?.allowEmpty ? '' : `0,${'0'.repeat(decimals)}`
  const clean = String(value).trim()
  if (!clean) return options?.allowEmpty ? '' : `0,${'0'.repeat(decimals)}`

  // Quando o valor não tem separador e possui mais de 1 dígito, trata como inteiro direto (ex: paste ou teste '10', '1000')
  if (!clean.includes(',') && !clean.includes('.')) {
    const digitsOnly = clean.replace(/\D/g, '')
    if (digitsOnly.length > 1) {
      const num = Number(digitsOnly)
      if (!isNaN(num)) {
        return num.toLocaleString('pt-BR') + ',' + '0'.repeat(decimals)
      }
    }
  }

  // Digitação interativa da direita para a esquerda mantendo as casas decimais pré-definidas
  const digits = clean.replace(/\D/g, '').slice(0, 14)
  const cleanDigits = digits.replace(/^0+/, '')
  if (!cleanDigits) {
    return options?.allowEmpty ? '' : `0,${'0'.repeat(decimals)}`
  }
  const padded = cleanDigits.padStart(decimals + 1, '0')
  const integerPartStr = padded.slice(0, -decimals)
  const decimalPartStr = padded.slice(-decimals)
  const integerFormatted = Number(integerPartStr).toLocaleString('pt-BR')
  return `${integerFormatted},${decimalPartStr}`
}

export function parseNumeric(val: string | number | null | undefined): number {
  if (val == null) return 0
  if (typeof val === 'number') return isNaN(val) ? 0 : val
  const str = String(val).trim()
  if (!str) return 0
  if (str.includes(',')) {
    const num = parseFloat(str.replace(/\./g, '').replace(',', '.'))
    return isNaN(num) ? 0 : num
  }
  const num = parseFloat(str)
  return isNaN(num) ? 0 : num
}

export default function AddTransactionModal({ onClose }: Props) {
  useEscapeKey(onClose)
  const selectedPortfolioId                                 = useAppStore(s => s.selectedPortfolioId)
  const prefill                                             = useAppStore(s => s.transactionModal.prefill)
  const { mutateAsync: createAsync, isPending: isCreating } = useCreateTransaction()
  const { mutateAsync: updateAsync, isPending: isUpdating } = useUpdateTransaction()
  const isPending  = isCreating || isUpdating
  const isEditMode = !!prefill?.transactionId
  const initialTab = prefill?.tab ?? 'acao'
  const initialIsTesouro = initialTab === 'tesouro'
  const initialTreasuryIdentity = initialIsTesouro
    ? prefill?.treasurySlug || prefill?.ticker || ''
    : ''
  const initialTreasuryLabel = initialIsTesouro
    ? prefill?.assetName || prefill?.ticker || ''
    : ''
  const initialContractChoice = prefill?.fixedIncomeContractId != null
    ? String(prefill.fixedIncomeContractId)
    : initialTab === 'renda_fixa' && !isEditMode
      ? 'new'
      : 'legacy'
  const initialQuantity = isEditMode && initialTab === 'renda_fixa'
    && prefill?.quantity != null && prefill.price != null
    ? String(prefill.quantity * prefill.price)
    : prefill?.quantity != null
      ? String(prefill.quantity)
      : initialTab === 'renda_fixa' ? '0,00' : '0'

  const initialPrice = prefill?.price != null ? String(prefill.price) : '0,00'

  const [activeTab,      setActiveTab]      = useState(initialTab)
  const [operation,      setOperation]      = useState<'buy' | 'sell'>(prefill?.operation ?? 'buy')
  const [ticker,         setTicker]         = useState(prefill?.ticker    ?? '')
  const [assetName,      setAssetName]      = useState(prefill?.assetName ?? '')
  const [quantity,       setQuantity]       = useState(initialQuantity)
  const [price,          setPrice]          = useState(initialPrice)
  const [fees,           setFees]           = useState(prefill?.fees      != null ? String(prefill.fees)      : '')
  const [date,           setDate]           = useState(prefill?.date      ?? TODAY)
  const [notes,          setNotes]          = useState(prefill?.notes     ?? '')
  const [currency,       setCurrency]       = useState(prefill?.currency  ?? TABS.find(t => t.key === initialTab)?.currency ?? 'BRL')
  const [error,          setError]          = useState<string | null>(null)
  const [success,        setSuccess]        = useState(false)
  const [priceFromBrapi, setPriceFromBrapi] = useState(false)
  const [indexer,        setIndexer]        = useState(initialIsTesouro ? inferTreasuryIndexer(initialTreasuryLabel || initialTreasuryIdentity) : '')
  const [rate,           setRate]           = useState('')
  const [maturity,       setMaturity]       = useState(initialIsTesouro
    ? (prefill?.maturityDate?.slice(0, 10) || inferTreasuryMaturity(initialTreasuryLabel || initialTreasuryIdentity))
    : '')
  const [dailyLiquidity, setDailyLiquidity] = useState(false)
  const [contractChoice, setContractChoice] = useState(initialContractChoice)
  const [productType, setProductType] = useState('CDB')
  const [gracePeriodEnd, setGracePeriodEnd] = useState('')
  const [activeSlug,     setActiveSlug]     = useState(initialTreasuryIdentity)
  const [priceEdited,    setPriceEdited]    = useState(isEditMode)
  const [showTDSugg,     setShowTDSugg]     = useState(false)
  const [showRVSugg,     setShowRVSugg]     = useState(false)
  const dropdownRef                          = useRef<HTMLDivElement>(null)
  const autoAppliedTreasuryRef               = useRef('')
  const hydratedContractRef                  = useRef<number | null>(null)

  const tab            = TABS.find(t => t.key === activeTab)!
  const isRF           = tab.extraFields === 'renda_fixa'
  const isTesouro      = tab.extraFields === 'tesouro'
  const indexerOptions = isTesouro ? TD_INDEXERS : RF_INDEXERS
  const { data: fixedIncomeContracts = [] } =
    useFixedIncomeContracts(selectedPortfolioId, isRF)
  const selectedContract = fixedIncomeContracts.find(
    contract => String(contract.id) === contractChoice,
  )
  const existingContractSelected = isRF && /^\d+$/.test(contractChoice)
  const legacyRFEdit = isRF && isEditMode && contractChoice === 'legacy'

  const modalTitle = isEditMode
    ? `Editar — ${ticker}`
    : prefill?.ticker
      ? `Adicionar Lançamento — ${prefill.ticker}`
      : 'Novo Lançamento'

  const effectiveQuoteTicker = useMemo(() => {
    const raw = ticker.trim().toUpperCase()
    if (tab.assetType === 'CRIPTO') {
      return CRYPTO_SYNONYMS[raw] || raw
    }
    if (['ACAO', 'FII', 'ETF_NACIONAL', 'BDR'].includes(tab.assetType)) {
      const oddMatch = raw.match(/^([A-Z0-9]{4}\d{1,2}[A-Z]?)F$/)
      if (oddMatch) {
        return oddMatch[1]
      }
    }
    return raw
  }, [ticker, tab.assetType])
  const { quote, loading: quoteLoading, error: quoteError } = useTickerQuote(effectiveQuoteTicker, !!tab.brapiEnabled && !isEditMode, date, tab.assetType)
  const { items: tdItems, loading: tdLoading, error: tdSearchError } = useTesouroSearch(ticker, isTesouro && !isEditMode)
  const { items: rvItems, loading: rvLoading, error: rvSearchError } = useTickerSuggest(ticker, !!tab.brapiSuggestType && !isEditMode, tab.brapiSuggestType)
  const { price: tdPrice, rate: tdRate, loading: tdPriceLoading, error: tdPriceError } = useTreasuryPrice(activeSlug, date, isTesouro && !!activeSlug && !priceEdited)
  const anyLoading = quoteLoading || tdLoading || rvLoading || tdPriceLoading
  const lookupError = quoteError ?? tdSearchError ?? rvSearchError ?? tdPriceError

  useEffect(() => {
    if (dailyLiquidity) {
      setMaturity('')
      setGracePeriodEnd('')
    }
  }, [dailyLiquidity])

  useEffect(() => {
    if (!isRF || isEditMode || !prefill?.ticker || contractChoice !== 'new') return
    const normalize = (value: string) => value.trim().replace(/\s+/g, ' ').toLocaleUpperCase('pt-BR')
    const names = new Set([prefill.ticker, prefill.assetName].filter(Boolean).map(value => normalize(value!)))
    const matches = fixedIncomeContracts.filter(contract => names.has(normalize(contract.display_name)))
    if (matches.length === 1) setContractChoice(String(matches[0].id))
  }, [contractChoice, fixedIncomeContracts, isEditMode, isRF, prefill?.assetName, prefill?.ticker])

  useEffect(() => {
    if (!selectedContract || hydratedContractRef.current === selectedContract.id) return
    hydratedContractRef.current = selectedContract.id
    setProductType(selectedContract.product_type)
    setIndexer(formIndexer(selectedContract.indexer))
    setRate(selectedContract.rate_value == null ? '' : String(selectedContract.rate_value))
    setMaturity(selectedContract.maturity_date ?? '')
    setDailyLiquidity(selectedContract.liquidity_type === 'DAILY')
    setGracePeriodEnd(selectedContract.grace_period_end ?? '')
    setCurrency(selectedContract.currency)
  }, [selectedContract])

  const prevDate = useRef(date)
  useEffect(() => {
    if (isEditMode) return
    const dateChanged = prevDate.current !== date
    prevDate.current = date

    if (dateChanged && tab.brapiEnabled && ticker.length >= 2) {
      setPriceEdited(false)
      if (quote && quote.price !== null) {
        setPrice(formatRightToLeftDecimal(quote.price.toFixed(2)))
        setPriceFromBrapi(true)
      } else {
        setPrice('0,00')
        setPriceFromBrapi(false)
      }
      if (quote?.name && !assetName) setAssetName(quote.name)
      if (quote?.currency) setCurrency(quote.currency.toUpperCase())
      return
    }

    if (!quote) { setPriceFromBrapi(false); return }
    const isPriceDefault = !price || price === '0,00' || price === '0.00' || price === '0'
    if (quote.price !== null && (isPriceDefault || !priceEdited)) {
      setPrice(formatRightToLeftDecimal(quote.price.toFixed(2)))
      setPriceFromBrapi(true)
    }
    if (quote.name && !assetName) setAssetName(quote.name)
    if (quote.currency) setCurrency(quote.currency.toUpperCase())
  }, [quote, date])

  useEffect(() => {
    if (tdPrice !== null && tdPrice !== undefined && isTesouro && !priceEdited) {
      setPrice(formatRightToLeftDecimal(Number(tdPrice).toFixed(2))); setPriceFromBrapi(true)
    }
  }, [tdPrice, isTesouro, priceEdited])

  useEffect(() => {
    if (tdRate !== null && tdRate !== undefined && isTesouro && !rate) {
      setRate(String(tdRate))
    }
  }, [tdRate, isTesouro, rate])

  useEffect(() => {
    if (isTesouro && activeSlug && !priceEdited) { setPrice('0,00'); setPriceFromBrapi(false) }
  }, [date, isTesouro, activeSlug])

  useEffect(() => {
    if (!isTesouro || isEditMode || tdItems.length === 0) {
      setShowTDSugg(false)
      return
    }

    const catalogItem = tdItems.find(item => matchesTreasuryItem(item, ticker))
      ?? uniqueTreasuryCatalogMatch(tdItems, ticker)
    if (catalogItem) {
      const key = treasuryIdentity(catalogItem)
      if (key && autoAppliedTreasuryRef.current !== key) {
        autoAppliedTreasuryRef.current = key
        applyTDSuggestion(catalogItem)
      }
      setShowTDSugg(false)
      return
    }

    setShowTDSugg(true)
  }, [tdItems, isTesouro, isEditMode, ticker])

  const classFilteredRvItems = useMemo(
    () => rvItems.filter(item => !item.type || item.type === tab.assetType),
    [rvItems, tab.assetType],
  )

  useEffect(() => {
    if (tab.brapiSuggestType && classFilteredRvItems.length > 0) setShowRVSugg(true); else setShowRVSugg(false)
  }, [classFilteredRvItems, tab.brapiSuggestType])

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (dropdownRef.current && !dropdownRef.current.contains(e.target as Node)) {
        setShowTDSugg(false); setShowRVSugg(false)
      }
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [])

  function applyTDSuggestion(item: TreasuryItem) {
    setTicker(item.name); setAssetName(item.name)
    setActiveSlug(item.slug || item.ticker)
    if (item.indexer) setIndexer(item.indexer)
    if (item.rate != null) setRate(String(item.rate))
    if (item.maturity_date) setMaturity(item.maturity_date.slice(0, 10))
    setPrice('0,00'); setPriceFromBrapi(false); setPriceEdited(false); setShowTDSugg(false)
  }

  function applyRVSuggestion(item: TickerSuggestion) {
    setTicker(item.ticker); setAssetName(item.name)
    setPrice('0,00'); setPriceFromBrapi(false); setPriceEdited(false); setShowRVSugg(false)
  }

  function handleTabChange(key: string) {
    const t = TABS.find(t => t.key === key)!
    setActiveTab(key); setCurrency(t.currency)
    if (!prefill?.ticker) { setTicker(''); setAssetName('') }
    setPrice('0,00')
    setQuantity(key === 'renda_fixa' ? '0,00' : '0')
    setIndexer(''); setRate(''); setMaturity('')
    setDailyLiquidity(false)
    setContractChoice(key === 'renda_fixa' ? (isEditMode ? 'legacy' : 'new') : 'legacy')
    setProductType('CDB'); setGracePeriodEnd('')
    hydratedContractRef.current = null
    setActiveSlug(''); setPriceEdited(false); setPriceFromBrapi(false)
    setShowTDSugg(false); setShowRVSugg(false); setError(null)
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault(); setError(null)

    if (!selectedPortfolioId) {
      setError('Selecione uma carteira antes de lançar.')
      return
    }

    const fee = parseNumeric(fees)

    if (!ticker.trim()) { setError('Informe o ticker/código do ativo.'); return }
    if (((isRF && !existingContractSelected && !legacyRFEdit) || isTesouro) && !indexer) {
      setError('Selecione o indexador.')
      return
    }

    let qty: number
    let prc: number

    if (isRF) {
      if (isEditMode && prefill?.quantity != null && prefill.price != null) {
        // Preserva a representação contábil original, inclusive lotes legados.
        qty = prefill.quantity
        prc = prefill.price
      } else {
        // Novos registros legados usam quantity=1 e price=valor investido.
        const valorInvestido = parseNumeric(quantity)
        if (isNaN(valorInvestido) || valorInvestido <= 0) {
          setError('Informe o valor investido (deve ser maior que zero).')
          return
        }
        qty = 1
        prc = valorInvestido
      }
    } else {
      qty = parseNumeric(quantity)
      prc = parseNumeric(price)
      if (isNaN(qty) || qty <= 0) { setError('Quantidade deve ser maior que zero.'); return }
      if (isNaN(prc) || prc <= 0) { setError('Preço deve ser maior que zero.'); return }
    }

    if (isRF && contractChoice === 'new' && rate.trim()) {
      const parsedRate = Number(rate)
      if (!Number.isFinite(parsedRate) || parsedRate < 0) {
        setError('Informe uma taxa válida ou deixe o campo em branco.')
        return
      }
    }

    let enrichedNotes = notes.trim()
    const preserveExistingRFNotes = isRF && isEditMode && contractChoice !== 'new'
    if (assetName && !isEditMode) enrichedNotes = [assetName, enrichedNotes].filter(Boolean).join(' - ')
    if ((isRF || isTesouro) && !preserveExistingRFNotes) {
      const rateLabel = isRF
        // Renda Fixa: "110% do CDI" (percentual do indexador)
        ? rate && indexer && `${rate}% do ${indexer}`
        // Tesouro Direto: "Taxa: 5.82% a.a."
        : rate && `Taxa: ${rate}% a.a.`
      const extras = [
        indexer         && `Indexador: ${indexer}`,
        rateLabel,
        dailyLiquidity  && 'Liquidez: Diária',
        !dailyLiquidity && maturity && `Vencimento: ${maturity}`,
      ].filter(Boolean).join(' | ')
      enrichedNotes = [extras, enrichedNotes].filter(Boolean).join(' - ')
    }

    let finalTicker = isTesouro && activeSlug ? activeSlug : ticker.trim().toUpperCase()
    if (tab.assetType === 'CRIPTO') {
      finalTicker = CRYPTO_SYNONYMS[finalTicker] || finalTicker
    }
    if (['ACAO', 'FII', 'ETF_NACIONAL', 'BDR'].includes(tab.assetType)) {
      const oddMatch = finalTicker.match(/^([A-Z0-9]{4}\d{1,2}[A-Z]?)F$/)
      if (oddMatch) {
        finalTicker = oddMatch[1]
      }
    }
    const contractFields: {
      fixed_income_contract_id?: number | null
      fixed_income_contract?: FixedIncomeContractCreate | null
    } = {}
    if (isRF) {
      if (contractChoice === 'new') {
        const canonicalIndexer = canonicalContractIndexer(indexer)
        const rateUnit = contractRateUnit(canonicalIndexer)
        const parsedRate = rate.trim() && rateUnit ? Number(rate) : null
        contractFields.fixed_income_contract = {
          display_name: assetName.trim() || ticker.trim(),
          product_type: productType,
          issuer: null,
          indexer: canonicalIndexer,
          rate_value: parsedRate,
          rate_unit: parsedRate == null ? null : rateUnit,
          maturity_date: maturity || null,
          liquidity_type: dailyLiquidity ? 'DAILY' : maturity ? 'AT_MATURITY' : 'UNKNOWN',
          grace_period_end: dailyLiquidity ? null : gracePeriodEnd || null,
          tax_exempt: isFixedIncomeProductTaxExempt(productType),
          currency,
        }
      } else {
        contractFields.fixed_income_contract_id = /^\d+$/.test(contractChoice)
          ? Number(contractChoice)
          : null
      }
    }
    const payload = {
      ticker:     finalTicker,
      asset_type: tab.assetType,
      operation,
      quantity:   qty,
      price:      prc,
      fees:       isNaN(fee) ? 0 : fee,
      date,
      currency,
      notes:      isEditMode ? (enrichedNotes || null) : (enrichedNotes || undefined),
      ...contractFields,
    }

    try {
      if (isEditMode && prefill?.transactionId) {
        await updateAsync({ portfolioId: selectedPortfolioId, id: prefill.transactionId, data: payload })
      } else {
        await createAsync({ portfolioId: selectedPortfolioId, data: payload })
      }
      setSuccess(true)
    } catch (err: unknown) {
      setError(extractErrorMessage(err))
    }
  }

  function handleReset() {
    setSuccess(false)
    setTicker(prefill?.ticker ?? ''); setAssetName(prefill?.assetName ?? '')
    setQuantity(activeTab === 'renda_fixa' ? '0,00' : '0'); setPrice('0,00'); setFees(''); setDate(TODAY); setNotes('')
    setIndexer(''); setRate(''); setMaturity('')
    setProductType('CDB'); setGracePeriodEnd('')
    setContractChoice(isRF ? 'new' : 'legacy'); hydratedContractRef.current = null
    setDailyLiquidity(false)
    setActiveSlug(''); setPriceEdited(false); setPriceFromBrapi(false)
    setShowTDSugg(false); setShowRVSugg(false); setError(null)
  }

  const isBuy = operation === 'buy'

  const totalValue = (() => {
    if (isRF) {
      const val = parseNumeric(quantity)
      if (val <= 0) return null
      return val + (isBuy ? 1 : -1) * parseNumeric(fees)
    }
    const qty = parseNumeric(quantity)
    const prc = parseNumeric(price)
    if (qty <= 0 || prc <= 0) return null
    return qty * prc + (isBuy ? 1 : -1) * parseNumeric(fees)
  })()

  const total = totalValue !== null
    ? totalValue.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
    : null
  const totalLabel = isBuy ? 'Total a pagar' : 'Valor a receber'

  const showDropdown  = showTDSugg || showRVSugg
  const dropdownItems = showTDSugg
    ? tdItems.map(item => ({
        label:    item.name,
        sublabel: `${item.indexer}${item.rate ? ` ${item.rate}% a.a.` : ''}${item.maturity_date ? ` • venc. ${item.maturity_date.slice(0, 7)}` : ''}`,
        onSelect: () => applyTDSuggestion(item),
      }))
    : classFilteredRvItems.map(item => ({
        label: item.ticker, sublabel: item.name,
        onSelect: () => applyRVSuggestion(item),
      }))

  return (
    <div style={{
      position: 'fixed', inset: 0, zIndex: 50,
      display: 'flex', alignItems: 'center', justifyContent: 'center',
      padding: '1rem',
    }}>
      <div
        style={{ position: 'absolute', inset: 0, background: 'oklch(0.1 0.01 240 / 0.65)', backdropFilter: 'blur(6px)' }}
        onClick={onClose} aria-hidden
      />

      <div style={{
        position: 'relative', zIndex: 10,
        width: '100%', maxWidth: 500,
        background: 'var(--color-surface)',
        border: '1px solid oklch(from var(--color-text) l c h / 0.08)',
        borderRadius: 'var(--radius-xl)',
        boxShadow: 'var(--shadow-lg)',
        overflow: 'hidden',
        display: 'flex', flexDirection: 'column',
        maxHeight: '94dvh',
        minHeight: 0,
      }}>

        {/* Header */}
        <div style={{
          display: 'flex', alignItems: 'center', justifyContent: 'space-between',
          padding: '1rem 1.25rem',
          borderBottom: '1px solid oklch(from var(--color-text) l c h / 0.07)',
          flexShrink: 0,
        }}>
          <span style={{ fontSize: 'var(--text-sm)', fontWeight: 650, color: 'var(--color-text)', letterSpacing: '-0.01em' }}>
            {modalTitle}
          </span>
          <button
            onClick={onClose}
            style={{
              display: 'flex', alignItems: 'center', justifyContent: 'center',
              width: 28, height: 28, borderRadius: 'var(--radius-md)',
              border: 'none', background: 'transparent',
              color: 'var(--color-text-muted)', cursor: 'pointer',
            }}
            onMouseEnter={e => (e.currentTarget.style.background = 'oklch(from var(--color-text) l c h / 0.07)')}
            onMouseLeave={e => (e.currentTarget.style.background = 'transparent')}
            aria-label="Fechar"
          >
            <X size={15} />
          </button>
        </div>

        {/* Success */}
        {success ? (
          <div style={{
            display: 'flex', flexDirection: 'column', alignItems: 'center',
            justifyContent: 'center', gap: '1rem',
            padding: '3rem 1.5rem', textAlign: 'center',
          }}>
            <div style={{
              width: 52, height: 52, borderRadius: '50%',
              background: 'oklch(from var(--color-success) l c h / 0.12)',
              display: 'flex', alignItems: 'center', justifyContent: 'center',
            }}>
              <CheckCircle2 size={26} style={{ color: 'var(--color-success)' }} />
            </div>
            <div>
              <p style={{ fontSize: 'var(--text-sm)', fontWeight: 600, color: 'var(--color-text)', margin: 0 }}>
                {isEditMode ? 'Lançamento atualizado!' : 'Lançamento registrado!'}
              </p>
              <p style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)', marginTop: 4 }}>
                {isEditMode ? 'As alterações foram salvas com sucesso.' : 'O lançamento foi adicionado à sua carteira.'}
              </p>
            </div>
            <div style={{ display: 'flex', gap: '0.5rem', marginTop: '0.25rem' }}>
              {!isEditMode && (
                <button onClick={handleReset} className="btn btn-secondary" style={{ fontSize: 'var(--text-xs)', padding: '0.4375rem 1rem' }}>
                  Novo lançamento
                </button>
              )}
              <button onClick={onClose} className="btn btn-primary" style={{ fontSize: 'var(--text-xs)', padding: '0.4375rem 1rem' }}>
                Fechar
              </button>
            </div>
          </div>
        ) : (
          <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', flex: 1, minHeight: 0, overflow: 'hidden' }}>

            {/* Campos */}
            <div style={{
              flex: 1, overflowY: 'auto', overflowX: 'hidden',
              minHeight: 0,
              padding: '0.875rem 1.25rem 1rem',
              display: 'flex', flexDirection: 'column', gap: '0.875rem',
            }}>

              {/* Toggle Compra/Venda */}
              <div style={{
                display: 'grid', gridTemplateColumns: '1fr 1fr',
                borderRadius: 'var(--radius-lg)',
                border: '1px solid oklch(from var(--color-text) l c h / 0.1)',
                overflow: 'hidden', background: 'var(--color-surface-2)',
              }}>
                {(['buy', 'sell'] as const).map(op => {
                  const isSel = operation === op
                  const isBuyOp = op === 'buy'
                  const color = isBuyOp ? 'var(--color-success)' : 'var(--color-notification)'
                  return (
                    <button key={op} type="button" onClick={() => setOperation(op)}
                      style={{
                        display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6,
                        padding: '0.5625rem', border: 'none',
                        background: isSel ? `oklch(from ${color} l c h / 0.14)` : 'transparent',
                        color: isSel ? color : 'var(--color-text-muted)',
                        fontSize: 'var(--text-xs)', fontWeight: isSel ? 600 : 400,
                        cursor: 'pointer', transition: 'all 150ms ease',
                      }}
                    >
                      {isBuyOp
                        ? <ArrowDownCircle size={13} style={{ flexShrink: 0 }} />
                        : <ArrowUpCircle   size={13} style={{ flexShrink: 0 }} />}
                      {isBuyOp ? 'Compra' : 'Venda'}
                    </button>
                  )
                })}
              </div>

              <Field label="Tipo de ativo">
                <Select
                  value={activeTab}
                  onChange={e => handleTabChange(e.target.value)}
                  disabled={isEditMode}
                  aria-label="Tipo de ativo"
                >
                  {TABS.map(t => (
                    <option key={t.key} value={t.key}>{t.label}</option>
                  ))}
                </Select>
              </Field>

              {/* Ticker + Moeda */}
              <div style={{ display: 'flex', gap: '0.75rem' }}>
                <Field label={isRF ? 'Nome do t\u00edtulo' : tab.tickerLabel} style={{ flex: 1 }}>
                  <div ref={dropdownRef} style={{ position: 'relative' }}>
                    <Input
                      type="text" value={ticker}
                      onChange={e => {
                        if (isEditMode) return
                        const v = e.target.value
                        setTicker(v)
                        if (!prefill?.ticker) setAssetName('')
                        setPrice(''); setPriceFromBrapi(false); setPriceEdited(false)
                        if (isTesouro) {
                          setActiveSlug('')
                          autoAppliedTreasuryRef.current = ''
                        }
                      }}
                      onFocus={() => {
                        if (!isEditMode) {
                          if (isTesouro && tdItems.length > 0) setShowTDSugg(true)
                          if (tab.brapiSuggestType && classFilteredRvItems.length > 0) setShowRVSugg(true)
                        }
                      }}
                      placeholder={tab.tickerPlaceholder}
                      style={{ paddingRight: anyLoading ? '2.25rem' : '0.75rem', opacity: isEditMode ? 0.65 : 1 }}
                      readOnly={isEditMode}
                      autoFocus={!isEditMode}
                    />
                    {anyLoading && (
                      <span style={{ position: 'absolute', right: '0.625rem', top: '50%', transform: 'translateY(-50%)' }}>
                        <Loader2 size={13} style={{ color: 'var(--color-primary)', animation: 'spin 1s linear infinite' }} />
                      </span>
                    )}
                    {showDropdown && dropdownItems.length > 0 && (
                      <div style={{
                        position: 'absolute', top: 'calc(100% + 4px)', left: 0, right: 0, zIndex: 60,
                        background: 'var(--color-surface-2)',
                        border: '1px solid oklch(from var(--color-text) l c h / 0.1)',
                        borderRadius: 'var(--radius-lg)', boxShadow: 'var(--shadow-lg)',
                        overflow: 'hidden', maxHeight: 200, overflowY: 'auto',
                      }}>
                        {dropdownItems.map((item, i) => (
                          <button key={i} type="button" onMouseDown={item.onSelect}
                            style={{
                              width: '100%', textAlign: 'left',
                              padding: '0.5rem 0.75rem',
                              background: 'transparent', border: 'none',
                              borderBottom: i < dropdownItems.length - 1 ? '1px solid oklch(from var(--color-text) l c h / 0.06)' : 'none',
                              cursor: 'pointer',
                            }}
                            onMouseEnter={e => (e.currentTarget.style.background = 'oklch(from var(--color-primary) l c h / 0.07)')}
                            onMouseLeave={e => (e.currentTarget.style.background = 'transparent')}
                          >
                            <span style={{ display: 'block', fontSize: 'var(--text-xs)', fontWeight: 600, color: 'var(--color-text)' }}>{item.label}</span>
                            {item.sublabel && <span style={{ display: 'block', fontSize: '0.68rem', color: 'var(--color-text-muted)', marginTop: 1 }}>{item.sublabel}</span>}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                  {assetName  && <p style={{ fontSize: '0.68rem', color: 'var(--color-text-muted)', margin: 0 }}>{assetName}</p>}
                  {lookupError && !anyLoading && <p role="alert" style={{ fontSize: '0.68rem', color: 'var(--color-error)', margin: 0 }}>{lookupError}</p>}
                </Field>

                <Field label="Moeda" style={{ width: 86 }}>
                  <Select value={currency} onChange={e => setCurrency(e.target.value)}>
                    <option value="BRL">BRL</option>
                    <option value="USD">USD</option>
                    <option value="EUR">EUR</option>
                    <option value="BTC">BTC</option>
                  </Select>
                </Field>
              </div>

              {/* Campos RF / Tesouro */}
              {(isRF || isTesouro) && (
                <div style={{
                  borderRadius: 'var(--radius-lg)',
                  border: '1px solid oklch(from var(--color-primary) l c h / 0.15)',
                  background: 'oklch(from var(--color-primary) l c h / 0.04)',
                  padding: '0.875rem',
                  display: 'flex', flexDirection: 'column', gap: '0.75rem',
                }}>

                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                    <p style={{ fontSize: 'var(--text-xs)', fontWeight: 600, color: 'var(--color-primary)', margin: 0 }}>
                      {isTesouro ? 'Dados do Título' : contractChoice === 'new' ? 'Dados do Contrato' : 'Dados de Renda Fixa'}
                    </p>
                    {isRF && (
                      <TogglePill
                        label="Liquidez diária"
                        checked={dailyLiquidity}
                        onChange={setDailyLiquidity}
                        disabled={existingContractSelected || legacyRFEdit}
                      />
                    )}
                  </div>

                  {isRF && (contractChoice === 'new' || selectedContract) && (
                    <>
                      <Field label="Tipo de produto" required={!selectedContract}>
                        <Select
                          aria-label="Tipo de produto de Renda Fixa"
                          value={productType}
                          disabled={!!selectedContract}
                          onChange={e => {
                            const nextProductType = e.target.value
                            setProductType(nextProductType)
                          }}
                        >
                          {RF_PRODUCT_TYPES.map(([value, label]) => (
                            <option key={value} value={value}>{label}</option>
                          ))}
                        </Select>
                      </Field>
                      <p style={{ fontSize: '0.68rem', color: 'var(--color-text-muted)', margin: '-0.4rem 0 0' }}>
                        {`Tratamento tributario automatico: ${isFixedIncomeProductTaxExempt(productType) ? 'isento de IR, conforme enquadramento legal do titulo' : 'tributavel pela tabela regressiva, com retencao usual na fonte'}.` }
                      </p>
                    </>
                  )}

                  <div style={{ display: 'flex', gap: '0.75rem' }}>
                    <Field label="Indexador" required style={{ flex: 1 }}>
                      <Select
                        aria-label="Indexador"
                        value={indexer}
                        onChange={e => setIndexer(e.target.value)}
                        disabled={(isTesouro && !!activeSlug) || existingContractSelected || legacyRFEdit}
                      >
                        <option value="">Selecionar…</option>
                        {indexerOptions.map(o => <option key={o} value={o}>{o}</option>)}
                      </Select>
                    </Field>
                    {/* RF: % do indexador (ex: 110% do CDI) | Tesouro: taxa a.a. (ex: 5.82% a.a.) */}
                    <Field
                      label={isRF ? '% do Indexador' : 'Taxa (% a.a.)'}
                      style={{ width: 110 }}
                    >
                      <Input
                        type="number" value={rate} onChange={e => setRate(e.target.value)}
                        aria-label={isRF ? 'Taxa do contrato' : 'Taxa anual'}
                        readOnly={existingContractSelected || legacyRFEdit}
                        placeholder={isRF ? 'ex: 110' : 'ex: 5.82'}
                        min="0" step="any"
                      />
                    </Field>
                  </div>

                  <div style={{ display: 'flex', gap: '0.75rem' }}>
                    {!dailyLiquidity && (
                      <Field label="Vencimento" style={{ flex: 1 }}>
                        <Input
                          type="date"
                          aria-label="Vencimento"
                          value={maturity}
                          onChange={e => setMaturity(e.target.value)}
                          readOnly={(isTesouro && !!activeSlug) || existingContractSelected || legacyRFEdit}
                          style={(isTesouro && !!activeSlug) || existingContractSelected || legacyRFEdit ? { opacity: 0.75 } : undefined}
                        />
                      </Field>
                    )}
                    {dailyLiquidity && (
                      <div style={{
                        flex: 1, display: 'flex', alignItems: 'center',
                        padding: '0.5rem 0.75rem',
                        borderRadius: 'var(--radius-md)',
                        border: '1px dashed oklch(from var(--color-text) l c h / 0.15)',
                        background: 'oklch(from var(--color-text) l c h / 0.03)',
                      }}>
                        <span style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-faint)' }}>
                          Sem vencimento (resgate a qualquer dia)
                        </span>
                      </div>
                    )}
                  </div>

                  {isRF && (contractChoice === 'new' || selectedContract) && (
                    <>
                      {!dailyLiquidity && (
                        <Field label={'Fim da car\u00eancia'}>
                          <Input aria-label={'Fim da car\u00eancia'} type="date" value={gracePeriodEnd} onChange={e => setGracePeriodEnd(e.target.value)} />
                        </Field>
                      )}
                      {indexer === 'Outro' && rate && (
                        <p style={{ fontSize: '0.68rem', color: 'var(--color-text-muted)', margin: 0 }}>
                          A taxa e o indexador não catalogados ficarão nas observações, sem normalização automática.
                        </p>
                      )}
                    </>
                  )}
                </div>
              )}

              {/* Valor/Quantidade + Preço */}
              <div style={{ display: 'flex', gap: '0.75rem' }}>
                {isRF ? (
                  <Field label={`${isEditMode ? 'Valor registrado' : 'Valor Investido'} (${currency})`} style={{ flex: 1 }}>
                    <Input
                      type="text"
                      inputMode="decimal"
                      autoCapitalize="none"
                      autoCorrect="off"
                      spellCheck={false}
                      aria-label={isEditMode ? 'Valor registrado' : 'Valor investido'}
                      value={quantity}
                      onChange={e => {
                        const formatted = formatRightToLeftDecimal(e.target.value, 2)
                        setQuantity(formatted)
                        const target = e.target
                        requestAnimationFrame(() => {
                          target.setSelectionRange(target.value.length, target.value.length)
                        })
                      }}
                      onClick={e => {
                        const target = e.target as HTMLInputElement
                        target.setSelectionRange(target.value.length, target.value.length)
                      }}
                      onFocus={e => e.target.select()}
                      placeholder="0,00"
                      readOnly={isEditMode}
                    />
                  </Field>
                ) : (
                  <>
                    <Field label={isTesouro ? 'Quantidade (títulos)' : 'Quantidade'} style={{ flex: 1 }}>
                      <Input
                        type="text"
                        inputMode="decimal"
                        autoCapitalize="none"
                        autoCorrect="off"
                        spellCheck={false}
                        value={quantity}
                        onChange={e => setQuantity(sanitizeDecimalInput(e.target.value, 8))}
                        onFocus={e => e.target.select()}
                        placeholder="0"
                      />
                    </Field>
                    <Field
                      label={`${isTesouro ? 'PU / Preço unit.' : 'Preço'} (${currency})`}
                      style={{ flex: 1 }}
                      badge={priceFromBrapi && (
                        <span style={{
                          display: 'flex', alignItems: 'center', gap: 3,
                          fontSize: '0.65rem', fontWeight: 600,
                          color: 'var(--color-primary)',
                          background: 'oklch(from var(--color-primary) l c h / 0.1)',
                          border: '1px solid oklch(from var(--color-primary) l c h / 0.2)',
                          borderRadius: 'var(--radius-full)', padding: '1px 6px',
                        }}>
                          <Zap size={8} /> Cotação
                        </span>
                      )}
                    >
                      <Input
                        type="text"
                        inputMode="decimal"
                        autoCapitalize="none"
                        autoCorrect="off"
                        spellCheck={false}
                        value={price}
                        onChange={e => {
                          const formatted = formatRightToLeftDecimal(e.target.value, 2)
                          setPrice(formatted)
                          setPriceFromBrapi(false)
                          setPriceEdited(true)
                          const target = e.target
                          requestAnimationFrame(() => {
                            target.setSelectionRange(target.value.length, target.value.length)
                          })
                        }}
                        onClick={e => {
                          const target = e.target as HTMLInputElement
                          target.setSelectionRange(target.value.length, target.value.length)
                        }}
                        onFocus={e => e.target.select()}
                        placeholder="0,00"
                        highlight={priceFromBrapi}
                      />
                    </Field>
                  </>
                )}
              </div>

              {/* Taxas + Data */}
              <div style={{ display: 'flex', gap: '0.75rem' }}>
                <Field label="Taxas / Corretagem" style={{ flex: 1 }}>
                  <Input
                    type="text"
                    inputMode="decimal"
                    autoCapitalize="none"
                    autoCorrect="off"
                    spellCheck={false}
                    value={fees}
                    onChange={e => {
                      const formatted = formatRightToLeftDecimal(e.target.value, 2, { allowEmpty: true })
                      setFees(formatted)
                      const target = e.target
                      requestAnimationFrame(() => {
                        target.setSelectionRange(target.value.length, target.value.length)
                      })
                    }}
                    onClick={e => {
                      const target = e.target as HTMLInputElement
                      target.setSelectionRange(target.value.length, target.value.length)
                    }}
                    onFocus={e => e.target.select()}
                    placeholder="0,00"
                  />
                </Field>
                <Field label="Data da operação" style={{ flex: 1 }}>
                  <Input type="date" value={date} onChange={e => setDate(e.target.value)} />
                </Field>
              </div>

              {/* Total estimado */}
              {total && (
                <div style={{
                  display: 'flex', justifyContent: 'space-between', alignItems: 'center',
                  padding: '0.625rem 0.875rem',
                  borderRadius: 'var(--radius-lg)',
                  background: isBuy
                    ? 'oklch(from var(--color-success) l c h / 0.07)'
                    : 'oklch(from var(--color-notification) l c h / 0.07)',
                  border: isBuy
                    ? '1px solid oklch(from var(--color-success) l c h / 0.2)'
                    : '1px solid oklch(from var(--color-notification) l c h / 0.2)',
                }}>
                  <span style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)' }}>{totalLabel}</span>
                  <span style={{ fontSize: 'var(--text-xs)', fontWeight: 700, color: 'var(--color-text)', fontVariantNumeric: 'tabular-nums' }}>
                    {currency} {total}
                  </span>
                </div>
              )}

              {/* Observações */}
              <Field label="Observações" badge={<span style={{ fontSize: '0.68rem', color: 'var(--color-text-faint)' }}>opcional</span>}>
                <textarea
                  value={notes} onChange={e => setNotes(e.target.value)}
                  rows={2} placeholder="Anotações sobre o lançamento…"
                  style={{ ...inputStyle, resize: 'none', lineHeight: 1.5 }}
                  onFocus={e => Object.assign(e.target.style, inputFocusStyle)}
                  onBlur={e  => { e.target.style.borderColor = 'oklch(from var(--color-text) l c h / 0.11)'; e.target.style.boxShadow = 'none' }}
                />
              </Field>

              {/* Erro */}
              {error && (
                <div style={{
                  fontSize: 'var(--text-xs)', color: 'var(--color-notification)',
                  background: 'oklch(from var(--color-notification) l c h / 0.08)',
                  border: '1px solid oklch(from var(--color-notification) l c h / 0.2)',
                  borderRadius: 'var(--radius-md)', padding: '0.5rem 0.75rem',
                }}>
                  {error}
                </div>
              )}
            </div>

            {/* Footer */}
            <div style={{
              display: 'flex', justifyContent: 'flex-end', gap: '0.5rem',
              padding: '0.875rem 1.25rem',
              borderTop: '1px solid oklch(from var(--color-text) l c h / 0.07)',
              flexShrink: 0,
            }}>
              <button type="button" onClick={onClose} className="btn btn-secondary"
                style={{ fontSize: 'var(--text-xs)', padding: '0.4375rem 1rem' }}>
                Cancelar
              </button>
              <button type="submit" disabled={isPending} className="btn btn-primary"
                style={{ fontSize: 'var(--text-xs)', padding: '0.4375rem 1.125rem', fontWeight: 650 }}>
                {isPending ? 'Salvando…' : isEditMode ? 'Salvar Alterações' : 'Salvar Lançamento'}
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  )
}
