import { useCallback, useEffect, useState } from 'react'
import { api } from '../shared/api'
import type { Mover, Status, Summary } from '../shared/types'
import type { Notify } from './useBanner'

// The data every tab shares: market status, the Home briefing, the movement
// ranking. Reloads after each generated batch.
export function useDeskData(refreshToken: number, notify: Notify) {
  const [status, setStatus] = useState<Status | null>(null)
  const [summary, setSummary] = useState<Summary | null>(null)
  const [movers, setMovers] = useState<Mover[]>([])
  const [loading, setLoading] = useState(true)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const [s, sum, m] = await Promise.all([api.status(), api.summary(), api.movers()])
      setStatus(s)
      setSummary(sum)
      setMovers(m)
    } catch (error) {
      notify((error as Error).message, 'error')
    } finally {
      setLoading(false)
    }
  }, [notify])

  useEffect(() => {
    void load()
  }, [load, refreshToken])

  return { status, setStatus, summary, movers, loading }
}
