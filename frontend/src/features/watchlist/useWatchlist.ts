import { useCallback, useEffect, useState } from 'react'
import { api } from '../../shared/api'
import type { WatchlistQuote } from '../../shared/types'

export interface PinRequest {
  symbol: string
  exchange: string
  company_name: string
  market: string
  currency?: string
}

// Pinned companies and their live quotes. Shared by the Watchlist tab and the
// star buttons on the Movers ranking. Quotes poll only while `active`.
export function useWatchlist(active: boolean) {
  const [quotes, setQuotes] = useState<WatchlistQuote[]>([])
  const [quotesAt, setQuotesAt] = useState('')
  const [loaded, setLoaded] = useState(false)
  const [error, setError] = useState('')
  const [quotesBusy, setQuotesBusy] = useState(false)
  const [pinBusy, setPinBusy] = useState(false)
  const [message, setMessage] = useState('')

  // quiet: a timed refresh, so the refresh button does not flicker every few seconds.
  const loadQuotes = useCallback(async (quiet = false) => {
    if (!quiet) setQuotesBusy(true)
    try {
      const list = await api.watchlistQuotes()
      setQuotes(list)
      setLoaded(true)
      setQuotesAt(new Date().toLocaleTimeString(undefined, {
        hour: '2-digit', minute: '2-digit', second: '2-digit',
      }))
      setError('')
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setQuotesBusy(false)
    }
  }, [])

  // Live movement: refresh while the tab is open and visible. Every few seconds
  // while an open market is served by Angel One, otherwise every 30 seconds
  // (quotes are cached server-side).
  const live = quotes.some((q) => q.source === 'Angel One' && q.market_open)
  useEffect(() => {
    if (active) void loadQuotes()
  }, [active, loadQuotes])
  useEffect(() => {
    if (!active) return
    let pending = false // never stack requests on a slow connection
    const timer = window.setInterval(() => {
      if (pending || document.visibilityState !== 'visible') return
      pending = true
      void loadQuotes(true).finally(() => { pending = false })
    }, live ? 3_000 : 30_000)
    return () => window.clearInterval(timer)
  }, [active, live, loadQuotes])

  async function pin(item: PinRequest): Promise<boolean> {
    setPinBusy(true)
    setError('')
    setMessage('')
    try {
      await api.addWatchlist({ ...item, currency: item.currency || '' })
      await loadQuotes()
      setMessage(`${item.company_name} added to your watchlist. Live movement is tracked on the Watchlist tab.`)
      return true
    } catch (err) {
      setError((err as Error).message)
      return false
    } finally {
      setPinBusy(false)
    }
  }

  async function unpin(id: number) {
    setPinBusy(true)
    setError('')
    try {
      await api.removeWatchlist(id)
      await loadQuotes()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setPinBusy(false)
    }
  }

  const pinned = new Set(quotes.map((q) => q.symbol))

  return {
    quotes, loaded, quotesAt, quotesBusy, pinBusy, error, setError, message, pinned,
    loadQuotes, pin, unpin,
  }
}

export type Watchlist = ReturnType<typeof useWatchlist>
