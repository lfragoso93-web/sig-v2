/**
 * LogoSGI — marca visual do SG Investimentos (SGI)
 *
 * Variantes:
 *   <LogoSGI size={24} iconOnly />          → só ícone (favicon/sidebar colapsada)
 *   <LogoSGI size={26} />                   → ícone + wordmark (topbar desktop)
 *   <LogoSGI size={40} variant="auth" />    → ícone grande + nome + subtítulo (login)
 */

interface Props {
  /** Altura do ícone em px. Default: 28 */
  size?: number
  /** Exibe apenas o ícone, sem wordmark */
  iconOnly?: boolean
  /** Variante de contexto: altera proporções do texto */
  variant?: 'default' | 'auth'
  className?: string
}

export default function LogoSGI({
  size = 28,
  iconOnly = false,
  variant = 'default',
  className,
}: Props) {
  const isAuth = variant === 'auth'
  const r      = size / 28   // fator de escala

  return (
    <span
      className={`inline-flex items-center select-none ${className ?? ''}`}
      style={{ gap: Math.round(9 * r) }}
      aria-label="SG Investimentos (SGI)"
    >
      {/* ── Ícone ────────────────────────────────────────────── */}
      <svg
        width={size}
        height={size}
        viewBox="0 0 32 32"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        aria-hidden="true"
        style={{ flexShrink: 0 }}
      >
        <defs>
          <linearGradient id="sgiLogoGrad" x1="0" y1="0" x2="32" y2="32" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#01696f" />
            <stop offset="100%" stopColor="#3f8f9b" />
          </linearGradient>
        </defs>

        {/* Fundo com cantos arredondados — degradê teal do ecossistema SG */}
        <rect width="32" height="32" rx="8" fill="url(#sgiLogoGrad)" />

        {/* Barras de fundo em menta suave */}
        <rect x="6"    y="19"   width="3.8" height="7"    rx="1.4" fill="#9FE5EC" opacity="0.4" />
        <rect x="11.5" y="15"   width="3.8" height="11"   rx="1.4" fill="#9FE5EC" opacity="0.5" />
        <rect x="17"   y="11.5" width="3.8" height="14.5" rx="1.4" fill="#9FE5EC" opacity="0.6" />
        <rect x="22.5" y="8"    width="3.8" height="18"   rx="1.4" fill="#9FE5EC" opacity="0.4" />

        {/* Linha de tendência ascendente */}
        <polyline
          points="6.5,21.5 12.5,16 17.5,13 24,8.5"
          stroke="#FFFFFF"
          strokeWidth="2.2"
          strokeLinecap="round"
          strokeLinejoin="round"
        />

        {/* Ponto de destaque no pico */}
        <circle cx="24" cy="8.5" r="2.3" fill="#FFFFFF" />
      </svg>

      {/* ── Wordmark ─────────────────────────────────────────── */}
      {!iconOnly && (
        <span
          style={{
            display:       'flex',
            flexDirection: 'column',
            lineHeight:    1.05,
            gap:           isAuth ? Math.round(4 * r) : 0,
          }}
        >
          <span
            style={{
              fontSize:      isAuth ? Math.round(18 * r) : Math.round(13.5 * r),
              fontWeight:    700,
              letterSpacing: '-0.02em',
              color:         'var(--color-text)',
              whiteSpace:    'nowrap',
            }}
          >
            {isAuth ? (
              'SG Investimentos'
            ) : (
              <>
                <span className="sm:hidden">SGI</span>
                <span className="hidden sm:inline">SG Investimentos</span>
              </>
            )}
          </span>

          {isAuth && (
            <span
              style={{
                fontSize:      Math.round(11 * r),
                fontWeight:    400,
                color:         'var(--color-text-muted)',
                letterSpacing: '0.01em',
              }}
            >
              Gestão de Carteiras &amp; Patrimônio · SGI
            </span>
          )}
        </span>
      )}
    </span>
  )
}
