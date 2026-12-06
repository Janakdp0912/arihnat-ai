import { useEffect, useState } from 'react'
import { api } from '../../shared/api'
import type { MorningRun } from '../../shared/types'
import type { Notify } from '../../app/useBanner'

// The morning list loads only while its tab is open.
export function useMorning(active: boolean, market: string, refreshToken: number, notify: Notify) {
  const [run, setRun] = useState<MorningRun | null>(null)
  const [loading, setLoading] = useState(false)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!active) return
    let live = true
    setLoading(true)
    api.morning(market)
      .then((value) => { if (live) setRun(value) })
      .catch((error) => { if (live) notify((error as Error).message, 'error') })
      .finally(() => { if (live) setLoading(false) })
    return () => { live = false }
  }, [active, market, refreshToken, notify])

  async function build() {
    setBusy(true)
    notify('')
    try {
      const next = await api.buildMorning(market)
      setRun(next)
      notify(`Morning list built: ${next.items.length} stocks with reasons.`)
    } catch (error) {
      notify((error as Error).message, 'error')
    } finally {
      setBusy(false)
    }
  }

  return { run, loading, busy, build }
}
