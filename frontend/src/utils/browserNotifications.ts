import type { ProventoCalendarEvent } from '@/services/proventosService'
import { formatBRL, formatDate } from '@/utils/format'

export type BrowserNotifPermission = NotificationPermission | 'unsupported'

const ENABLED_KEY = 'sgi:browser-notif-proventos'
const SENT_PREFIX = 'sgi:browser-notif-sent:'

export function isBrowserNotificationSupported(): boolean {
  return typeof window !== 'undefined' && 'Notification' in window
}

export function getBrowserNotificationPermission(): BrowserNotifPermission {
  if (!isBrowserNotificationSupported()) return 'unsupported'
  return Notification.permission
}

export function isBrowserNotificationEnabled(): boolean {
  if (!isBrowserNotificationSupported()) return false
  try {
    return Notification.permission === 'granted' && window.localStorage.getItem(ENABLED_KEY) === '1'
  } catch {
    return false
  }
}

export function disableBrowserNotifications(): void {
  try {
    window.localStorage.setItem(ENABLED_KEY, '0')
  } catch {
    // ignora ambientes sem localStorage
  }
}

export async function showBrowserNotification(
  title: string,
  body: string,
  tag?: string,
): Promise<boolean> {
  if (!isBrowserNotificationSupported() || Notification.permission !== 'granted') {
    return false
  }
  const options: NotificationOptions = { body, tag }
  try {
    if ('serviceWorker' in navigator) {
      const reg = await navigator.serviceWorker.getRegistration()
      if (reg && typeof reg.showNotification === 'function') {
        await reg.showNotification(title, options)
        return true
      }
    }
  } catch {
    // fallback para Notification API direta
  }
  try {
    new Notification(title, options)
    return true
  } catch {
    return false
  }
}

export async function enableBrowserNotifications(): Promise<BrowserNotifPermission> {
  if (!isBrowserNotificationSupported()) return 'unsupported'
  let perm = Notification.permission
  if (perm === 'default') {
    perm = await Notification.requestPermission()
  }
  if (perm === 'granted') {
    try {
      window.localStorage.setItem(ENABLED_KEY, '1')
    } catch {
      // ignora
    }
    await showBrowserNotification(
      'Notificações de Proventos ativadas — SGI',
      'Você será avisado sobre pagamentos de proventos e datas-com próximas diretamente no navegador.',
      'sgi-proventos-welcome',
    )
  }
  return perm
}

export interface ProventoNotificationEvent {
  id: number
  ticker: string
  dividend_type: ProventoCalendarEvent['dividend_type']
  ex_date: string
  payment_date: string | null
  net_value: number
}

function getLocalTodayIso(now: Date = new Date()): string {
  const year = now.getFullYear()
  const month = String(now.getMonth() + 1).padStart(2, '0')
  const day = String(now.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

function diffDaysFromToday(isoDate: string, todayIso: string): number | null {
  if (!isoDate || isoDate.length < 10) return null
  const [ty, tm, td] = todayIso.slice(0, 10).split('-').map(Number)
  const [ey, em, ed] = isoDate.slice(0, 10).split('-').map(Number)
  if (!ty || !tm || !td || !ey || !em || !ed) return null
  const tUtc = Date.UTC(ty, tm - 1, td)
  const eUtc = Date.UTC(ey, em - 1, ed)
  return Math.round((eUtc - tUtc) / 86_400_000)
}

export async function notifySgiProventosOncePerDay(
  events: ProventoNotificationEvent[],
  options?: { daysAhead?: number; todayIso?: string },
): Promise<number> {
  if (!isBrowserNotificationEnabled() || !events.length) return 0
  const daysAhead = options?.daysAhead ?? 3
  const todayIso = options?.todayIso ?? getLocalTodayIso()
  let sent = 0

  for (const ev of events) {
    if (ev.payment_date) {
      const diff = diffDaysFromToday(ev.payment_date, todayIso)
      if (diff !== null && diff >= 0 && diff <= daysAhead) {
        const dedupKey = `${SENT_PREFIX}${todayIso}:pay:${ev.id}`
        if (window.localStorage.getItem(dedupKey) !== '1') {
          const title =
            diff === 0
              ? `Provento hoje: ${ev.ticker}`
              : `Provento em ${diff} dia(s): ${ev.ticker}`
          const body = `Pagamento de ${formatBRL(ev.net_value)} (${ev.dividend_type}) previsto para ${formatDate(ev.payment_date)}.`
          const ok = await showBrowserNotification(title, body, `sgi-pay-${ev.id}-${todayIso}`)
          if (ok) {
            window.localStorage.setItem(dedupKey, '1')
            sent += 1
          }
        }
      }
    }

    if (ev.ex_date) {
      const exDiff = diffDaysFromToday(ev.ex_date, todayIso)
      if (exDiff !== null && exDiff >= 0 && exDiff <= 1) {
        const dedupKey = `${SENT_PREFIX}${todayIso}:ex:${ev.id}`
        if (window.localStorage.getItem(dedupKey) !== '1') {
          const title =
            exDiff === 0
              ? `Data-ex hoje: ${ev.ticker}`
              : `Data-ex amanhã: ${ev.ticker}`
          const body = `Provento de ${formatBRL(ev.net_value)} (${ev.dividend_type}) com data-ex em ${formatDate(ev.ex_date)}.`
          const ok = await showBrowserNotification(title, body, `sgi-ex-${ev.id}-${todayIso}`)
          if (ok) {
            window.localStorage.setItem(dedupKey, '1')
            sent += 1
          }
        }
      }
    }
  }

  return sent
}
