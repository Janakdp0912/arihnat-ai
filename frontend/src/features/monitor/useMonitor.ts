import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../../shared/api'
import type { MonitorAlert, MonitorState, StockPick } from '../../shared/types'
import type { Notify } from '../../app/useBanner'

const LAST_KEY = 'ari-monitor-last-alert'
const DESKTOP_KEY = 'ari-monitor-desktop'
const POLL_MS = 20_000
const MAX_TOASTS = 3

export type DesktopState = 'unsupported' | 'off' | 'on' | 'blocked'

function desktopState(): DesktopState {
  if (typeof Notification === 'undefined') return 'unsupported'
  if (Notification.permission === 'denied') return 'blocked'
  return Notification.permission === 'granted' && localStorage.getItem(DESKTOP_KEY) === 'on' ? 'on' : 'off'
}

const EMPTY: MonitorState = { stocks: [], alerts: [], unread: 0 }

// Follow stocks, poll for news alerts, and queue a pop-up for each new one.
// Alerts that existed before this browser first looked are not popped up.
export function useMonitor(notify: Notify) {
  const [state, setState] = useState<MonitorState>(EMPTY)
  const [toasts, setToasts] = useState<MonitorAlert[]>([])
  const [loaded, setLoaded] = useState(false)
  const lastSeen = useRef<number | null>(null)
  const [desktop, setDesktop] = useState<DesktopState>(desktopState)
  // The app sets this to open a story when a desktop notification is clicked.
  const opener = useRef<(newsId: number) => void>(() => undefined)

  const apply = useCallback((next: MonitorState, announce: boolean) => {
    setState(next)
    setLoaded(true)
    const newest = next.alerts.reduce((max, a) => Math.max(max, a.id), 0)
    if (lastSeen.current === null) {
      const stored = Number(localStorage.getItem(LAST_KEY))
      lastSeen.current = Number.isFinite(stored) && stored > 0 ? stored : newest
    }
    const fresh = next.alerts
      .filter((a) => a.id > (lastSeen.current ?? 0) && !a.read)
      .sort((a, b) => a.id - b.id)
    // A desktop notification only when the user is not looking at this tab.
    if (announce && fresh.length && desktopState() === 'on' && (document.hidden || !document.hasFocus())) {
      for (const alert of fresh.slice(-MAX_TOASTS)) {
        try {
          const popup = new Notification(`${alert.stock.name} · new story`, {
            body: `${alert.title}\n${alert.source_name}`,
            tag: `monitor-${alert.id}`,
          })
          popup.onclick = () => {
            window.focus()
            opener.current(alert.news_id)
            popup.close()
          }
        } catch { /* the browser refused (for example on some phones): the in-page pop-up still shows */ }
      }
    }
    if (announce && fresh.length) {
      setToasts((prev) => [...prev, ...fresh.filter((f) => !prev.some((p) => p.id === f.id))].slice(-MAX_TOASTS))
    }
    if (newest > (lastSeen.current ?? 0)) {
      lastSeen.current = newest
      try { localStorage.setItem(LAST_KEY, String(newest)) } catch { /* optional */ }
    }
  }, [])

  const refresh = useCallback(async (announce = true) => {
    try {
      apply(await api.monitor(), announce)
    } catch { /* offline: try again on the next poll */ }
  }, [apply])

  useEffect(() => {
    void refresh(true)
    const timer = window.setInterval(() => {
      if (!document.hidden) void refresh(true)
    }, POLL_MS)
    const onVisible = () => { if (!document.hidden) void refresh(true) }
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [refresh])

  async function follow(stock: StockPick) {
    try {
      apply(await api.monitorFollow(stock), false)
      notify(`Following ${stock.name}. You will get a pop-up when news appears.`)
    } catch (error) {
      notify((error as Error).message, 'error')
    }
  }

  async function unfollow(id: number) {
    try {
      apply(await api.monitorUnfollow(id), false)
    } catch (error) {
      notify((error as Error).message, 'error')
    }
  }

  async function checkNow() {
    try {
      await api.monitorRun()
      notify('Checking for new stories…')
      window.setTimeout(() => void refresh(true), 12_000)
    } catch (error) {
      notify((error as Error).message, 'error')
    }
  }

  /** Ask the browser for permission (must come from a click) and turn desktop alerts on. */
  async function enableDesktop() {
    if (typeof Notification === 'undefined') { setDesktop('unsupported'); return }
    const permission = await Notification.requestPermission()
    if (permission === 'granted') {
      localStorage.setItem(DESKTOP_KEY, 'on')
      new Notification('Desktop alerts are on', { body: 'You will be told here when a followed stock has news.' })
    }
    setDesktop(desktopState())
  }

  function disableDesktop() {
    localStorage.setItem(DESKTOP_KEY, 'off')
    setDesktop(desktopState())
  }

  function dismiss(id: number) {
    setToasts((prev) => prev.filter((t) => t.id !== id))
  }

  /** The user opened (or dismissed) a story: its alerts are read. */
  function markStoryRead(newsId: number) {
    setToasts((prev) => prev.filter((t) => t.news_id !== newsId))
    setState((prev) => {
      const unread = prev.alerts.filter((a) => a.news_id === newsId && !a.read).length
      return {
        ...prev,
        unread: Math.max(0, prev.unread - unread),
        alerts: prev.alerts.map((a) => (a.news_id === newsId ? { ...a, read: true } : a)),
      }
    })
    void api.monitorRead({ news_id: newsId }).catch(() => undefined)
  }

  function markAllRead() {
    setToasts([])
    setState((prev) => ({ ...prev, unread: 0, alerts: prev.alerts.map((a) => ({ ...a, read: true })) }))
    void api.monitorRead({}).catch(() => undefined)
  }

  return { ...state, loaded, toasts, desktop, opener, enableDesktop, disableDesktop, follow, unfollow, checkNow, dismiss, markStoryRead, markAllRead }
}

export type Monitor = ReturnType<typeof useMonitor>
