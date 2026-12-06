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
  const [error, setError] = useState('')
  const [quotesBusy, setQuotesBusy] = useState(false)
  const [pinBusy, setPinBusy] = useState(false)
  const [message, setMessage] = useState('')

  const loadQuotes = useCallback(async () => {
    setQuotesBusy(true)
    try {
      const list = await api.watchlistQuotes()
      setQuotes(list)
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

  // Live movement: refresh while the tab is open and visible. Prices come from
  // Yahoo, which is polled server-side and cached for 30 seconds.
  useEffect(() => {
    if (!active) return
    void loadQuotes()
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible') void loadQuotes()
    }, 30_000)
    return () => window.clearInterval(timer)
  }, [active, loadQuotes])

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
    quotes, quotesAt, quotesBusy, pinBusy, error, setError, message, pinned,
    loadQuotes, pin, unpin,
  }
}

export type Watchlist = ReturnType<typeof useWatchlist>
