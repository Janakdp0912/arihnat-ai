import { useEffect, useRef, useState } from 'react'
import { api } from '../../shared/api'
import { useSessionState } from '../../shared/useSessionState'
import type { NewsFocus, StockPick } from '../../shared/types'
import type { Notify } from '../../app/useBanner'

interface Props {
  market: string
  focus: NewsFocus | null
  limit: number
  onLimitChange: (value: number) => void
  aiEnabled: boolean
  onApply: (focus: NewsFocus) => void
  onClear: () => void
  notify: Notify
}

const MAX_STOCKS = 8
const LIMITS = [10, 20, 30, 50, 80, 100]

const keyOf = (s: StockPick) => `${s.exchange}:${s.symbol}`

// Pick one or more stocks, press Generate news, and the feed shows fresh news
// about those companies only (fetched now, then filtered to them).
export default function StockNewsPicker({ market, focus, limit, onLimitChange, aiEnabled, onApply, onClear, notify }: Props) {
  const [selected, setSelected] = useSessionState<StockPick[]>('ari-news-stocks', [])
  const [query, setQuery] = useState('')
  const [results, setResults] = useState<StockPick[]>([])
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const seq = useRef(0)
  const box = useRef<HTMLDivElement>(null)

  // Type-ahead: wait a moment after typing, ignore out-of-order answers.
  useEffect(() => {
    const text = query.trim()
    if (!text) { setResults([]); return }
    const mine = ++seq.current
    const timer = window.setTimeout(() => {
      api.newsStockSearch(text)
        .then((list) => { if (mine === seq.current) setResults(list) })
        .catch(() => { if (mine === seq.current) setResults([]) })
    }, 180)
    return () => window.clearTimeout(timer)
  }, [query])

  useEffect(() => {
    const close = (event: MouseEvent) => {
      if (box.current && !box.current.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [])

  function add(stock: StockPick) {
    setQuery('')
    setResults([])
    setOpen(false)
    if (selected.some((s) => keyOf(s) === keyOf(stock))) return
    if (selected.length >= MAX_STOCKS) {
      notify(`You can follow up to ${MAX_STOCKS} stocks at once.`, 'error')
      return
    }
    setSelected([...selected, stock])
  }

  async function generate() {
    if (!selected.length || busy) return
    setBusy(true)
    notify('')
    try {
      const result = await api.newsStocks(selected, market)
      onApply(result.focus)
      const fresh = result.pending ? ' Checking for newer stories; they will appear here by themselves.' : ''
      const note = (result.notes.length ? ` ${result.notes.join(' ')}` : '') + fresh
      notify(
        result.matched
          ? `${result.matched} stories about ${result.focus.label}.${note}`
          : `No recent stories found for ${result.focus.label}.${note}`,
      )
    } catch (error) {
      notify((error as Error).message, 'error')
    } finally {
      setBusy(false)
    }
  }

  function clear() {
    setSelected([])
    setQuery('')
    onClear()
  }

  return (
    <div className="stock-picker">
      <div className="stock-picker-row">
        <div className="stock-picker-search" ref={box}>
          <input
            className="search"
            value={query}
            placeholder="Add a stock — name or symbol (e.g. Reliance, INFY, Apple)"
            aria-label="Add a stock to follow"
            onChange={(event) => { setQuery(event.target.value); setOpen(true) }}
            onFocus={() => setOpen(true)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && results[0]) { event.preventDefault(); add(results[0]) }
              if (event.key === 'Escape') setOpen(false)
            }}
          />
          {open && query.trim() && (
            <ul className="stock-picker-menu" role="listbox">
              {results.length === 0 ? (
                <li className="stock-picker-empty">No match yet…</li>
              ) : results.map((stock) => (
                <li key={keyOf(stock)}>
                  <button type="button" onMouseDown={(event) => event.preventDefault()} onClick={() => add(stock)}>
                    <span className="stock-picker-name">{stock.name}</span>
                    <span className="stock-picker-sym">{stock.exchange}:{stock.symbol}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
        <label className="limit-select" title="How many stories to show">
          Show
          <select value={limit} onChange={(e) => onLimitChange(Number(e.target.value))} disabled={busy}>
            {LIMITS.map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
        </label>
        <button
          type="button"
          className="btn btn-primary"
          onClick={() => void generate()}
          disabled={!selected.length || busy || !aiEnabled}
          title={aiEnabled ? 'Fetch fresh news for the selected stocks only' : 'Add an AI key to label the news'}
        >
          {busy ? 'Fetching news…' : 'Generate news'}
        </button>
        {(selected.length > 0 || focus) && (
          <button type="button" className="btn btn-ghost" onClick={clear} disabled={busy}>
            Clear
          </button>
        )}
      </div>
      {selected.length > 0 && (
        <div className="stock-picker-chips" aria-label="Selected stocks">
          {selected.map((stock) => (
            <span className="chip chip-llm stock-chip" key={keyOf(stock)}>
              {stock.name}
              <button
                type="button"
                aria-label={`Remove ${stock.name}`}
                onClick={() => setSelected(selected.filter((s) => keyOf(s) !== keyOf(stock)))}
                disabled={busy}
              >
                ×
              </button>
            </span>
          ))}
        </div>
      )}
      <p className="stock-picker-hint">
        {focus
          ? `Showing only: ${focus.label}. Clear to see all news again.`
          : 'Choose up to 8 stocks, pick how many stories to show, then press Generate news.'}
      </p>
    </div>
  )
}
