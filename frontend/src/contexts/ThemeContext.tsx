import { createContext, useCallback, useContext, useEffect, useMemo, useState, ReactNode } from 'react'

type Theme = 'dark' | 'light'

interface ThemeContextData {
  theme: Theme
  toggleTheme: () => void
  setTheme: (t: Theme) => void
}

const ThemeContext = createContext<ThemeContextData>({} as ThemeContextData)

function readInitialTheme(): Theme {
  try {
    const stored = localStorage.getItem('sig_theme')
    if (stored === 'dark' || stored === 'light') return stored
    const legacy = JSON.parse(localStorage.getItem('sig-app') ?? '{}')
    if (legacy?.state?.theme === 'light' || legacy?.state?.theme === 'dark') {
      return legacy.state.theme
    }
    return 'dark'
  } catch {
    return 'dark'
  }
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setThemeState] = useState<Theme>(readInitialTheme)

  useEffect(() => {
    const root = document.documentElement
    // tokens.css usa [data-theme="dark"] — CSS vars
    root.setAttribute('data-theme', theme)
    // Tailwind darkMode: 'class' precisa da classe .dark no <html>
    if (theme === 'dark') {
      root.classList.add('dark')
    } else {
      root.classList.remove('dark')
    }
    try { localStorage.setItem('sig_theme', theme) } catch { /* sandboxed */ }
  }, [theme])

  const setTheme = useCallback((t: Theme) => setThemeState(t), [])
  const toggleTheme = useCallback(() => setThemeState((prev) => (prev === 'dark' ? 'light' : 'dark')), [])

  const value = useMemo(
    () => ({ theme, toggleTheme, setTheme }),
    [theme, toggleTheme, setTheme],
  )

  return (
    <ThemeContext.Provider value={value}>
      {children}
    </ThemeContext.Provider>
  )
}

export const useTheme = () => useContext(ThemeContext)
