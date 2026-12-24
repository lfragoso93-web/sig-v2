import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ProventoCalendarEvent } from '@/services/proventosService'
import {
  disableBrowserNotifications,
  enableBrowserNotifications,
  isBrowserNotificationEnabled,
  notifySgiProventosOncePerDay,
} from './browserNotifications'

describe('SGI browserNotifications (Proventos)', () => {
  const created: Array<{ title: string; options?: NotificationOptions }> = []

  beforeEach(() => {
    created.length = 0
    window.localStorage.clear()

    class MockNotification {
      static permission: NotificationPermission = 'default'
      static requestPermission = vi.fn(async () => {
        MockNotification.permission = 'granted'
        return 'granted' as NotificationPermission
      })
      constructor(title: string, options?: NotificationOptions) {
        created.push({ title, options })
      }
    }

    vi.stubGlobal('Notification', MockNotification)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('enables and disables browser notifications cleanly', async () => {
    expect(isBrowserNotificationEnabled()).toBe(false)
    const perm = await enableBrowserNotifications()
    expect(perm).toBe('granted')
    expect(isBrowserNotificationEnabled()).toBe(true)
    expect(created.some((n) => n.title.includes('Notificações de Proventos ativadas'))).toBe(true)

    disableBrowserNotifications()
    expect(isBrowserNotificationEnabled()).toBe(false)
  })

  it('notifies upcoming dividend payments and data-ex once per day without spamming', async () => {
    await enableBrowserNotifications()
    created.length = 0

    const events: ProventoCalendarEvent[] = [
      {
        id: 101,
        ticker: 'MXRF11',
        asset_type: 'FII',
        dividend_type: 'RENDIMENTO',
        status: 'A_RECEBER',
        record_date: '2026-12-23',
        ex_date: '2026-12-24',
        payment_date: '2026-12-26',
        quantity: 100,
        value_per_unit: 0.1,
        gross_value: 10,
        net_value: 10,
      },
      {
        id: 102,
        ticker: 'PETR4',
        asset_type: 'ACAO',
        dividend_type: 'DIVIDENDO',
        status: 'A_RECEBER',
        record_date: '2027-01-10',
        ex_date: '2027-01-11',
        payment_date: '2027-01-20',
        quantity: 50,
        value_per_unit: 1.0,
        gross_value: 50,
        net_value: 50,
      },
    ]

    const firstCount = await notifySgiProventosOncePerDay(events, {
      daysAhead: 3,
      todayIso: '2026-12-24',
    })
    expect(firstCount).toBe(2) // 1 pagamento em 2 dias + 1 data-ex hoje para MXRF11 (PETR4 fora da janela)
    expect(created.map((n) => n.title)).toEqual([
      'Provento em 2 dia(s): MXRF11',
      'Data-ex hoje: MXRF11',
    ])

    // Segunda execução no mesmo dia não deve duplicar
    const secondCount = await notifySgiProventosOncePerDay(events, {
      daysAhead: 3,
      todayIso: '2026-12-24',
    })
    expect(secondCount).toBe(0)
  })
})
