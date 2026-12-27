import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api } from '../../shared/api'
import { usePersistentState } from '../../shared/usePersistentState'
import { useSessionState } from '../../shared/useSessionState'
import type { AnalysisStock, HistoryPeriod, PriceHistory, WatchlistSearch } from '../../shared/types'
import StockOutlook from '../news/StockOutlook'
import OpeningRangeCard from './OpeningRangeCard'
import { ANALYSIS_STOCK_KEY } from './selection'

const RECENT_KEY = 'ari-desk-analysis-recent'
const MAX_RECENT = 6
const PERIODS: { id: HistoryPeriod; label: string }[] = [
  { id: '1d', label: '1D' },
  { id: '1m', label: '1M' },
  { id: '6m', label: '6M' },
  { id: '1y', label: '1Y' },
  { id: '5y', label: '5Y' },
  { id: 'max', label: 'Max' },
]

function readJson<T>(storage: Storage, key: string, fallback: T): T {
  try {
    const raw = storage.getItem(key)
    return raw ? (JSON.parse(raw) as T) : fallback
  } catch {
    return fallback
  }
}

function writeJson(storage: Storage, key: string, value: unknown) {
  try {
    storage.setItem(key, JSON.stringify(value))
  } catch { /* storage blocked: the tab still works */ }
}

function money(value: number | null, currency: string): string {
  if (value === null || value === undefined) return '—'
  const sign = currency === 'INR' ? '₹' : currency === 'USD' ? '$' : ''
  return `${sign}${value.toLocaleString(undefined, { maximumFractionDigits: 2 })}`
}

// "2026-11-27" -> "27 Nov 2026"; the Max chart has one point a month, so just the month.
function rangeDate(value: string | null | undefined, period: HistoryPeriod): string {
  if (!value) return '—'
  return new Date(`${value.slice(0, 10)}T00:00:00`).toLocaleDateString('en-IN', period === 'max'
    ? { month: 'short', year: 'numeric' }
    : { day: 'numeric', month: 'short', year: 'numeric' })
}

function toStock(listing: WatchlistSearch, query: string): AnalysisStock {
  return {
    symbol: listing.ticker,
    exchange: listing.exchange,
    name: listing.company_name,
    market: listing.market,
    query: query.trim().slice(0, 60),
  }
}

// Search any listed stock and see its price history, plus an AI outlook built
// from a fresh search of the latest news, with sources and price levels.
export default function AnalysisPanel() {
  const [stock, setStock] = useState<AnalysisStock | null>(() => readJson(sessionStorage, ANALYSIS_STOCK_KEY, null))
  const [recent, setRecent] = useState<AnalysisStock[]>(() => readJson(localStorage, RECENT_KEY, []))
  const [draft, setDraft] = useSessionState('ari-analysis-draft', '')
  const [results, setResults] = useState<WatchlistSearch[]>([])
  const [searching, setSearching] = useState(false)
  const [searchError, setSearchError] = useState('')
  const [period, setPeriod] = usePersistentState<HistoryPeriod>('ari-analysis-period', '1y', ['1d', '1m', '6m', '1y', '5y', 'max'])
  const [history, setHistory] = useState<PriceHistory | null>(null)
  const [historyLoading, setHistoryLoading] = useState(false)
  const searchSeq = useRef(0)

  // Search as the user types (debounced); stale answers are ignored.
  useEffect(() => {
    const text = draft.trim()
    if (text.length < 2) {
      setResults([])
      setSearchError('')
      return
    }
    const seq = ++searchSeq.current
    const timer = window.setTimeout(async () => {
      setSearching(true)
      try {
        const found = await api.watchlistSearch(text)
        if (seq === searchSeq.current) {
          setResults(found)
          setSearchError(found.length ? '' : `No listed stock found for “${text}”.`)
        }
      } catch (error) {
        if (seq === searchSeq.current) setSearchError((error as Error).message)
      } finally {
        if (seq === searchSeq.current) setSearching(false)
      }
    }, 350)
    return () => window.clearTimeout(timer)
  }, [draft])

  useEffect(() => {
    if (!stock) {
      setHistory(null)
      return
    }
    let cancelled = false
    setHistoryLoading(true)
    api.stockHistory(stock, period)
      .then((data) => { if (!cancelled) setHistory(data) })
      .catch(() => { if (!cancelled) setHistory(null) })
      .finally(() => { if (!cancelled) setHistoryLoading(false) })
    return () => { cancelled = true }
  }, [stock, period])

  // 1D view with Angel One: keep the price current while the tab is visible.
  const live = period === '1d' && !!history?.live
  useEffect(() => {
    if (!stock || !live) return
    let cancelled = false
    let pending = false
    const timer = window.setInterval(() => {
      if (pending || document.visibilityState !== 'visible') return
      pending = true
      api.stockHistory(stock, '1d')
        .then((data) => { if (!cancelled) setHistory(data) })
        .catch(() => { /* keep the last prices on screen */ })
        .finally(() => { pending = false })
    }, 5_000)
    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
  }, [stock, live])

  function pick(next: AnalysisStock) {
    setStock(next)
    writeJson(sessionStorage, ANALYSIS_STOCK_KEY, next)
    const updated = [next, ...recent.filter((r) => r.name !== next.name && (r.symbol !== next.symbol || r.exchange !== next.exchange))]
      .slice(0, MAX_RECENT)
    setRecent(updated)
    writeJson(localStorage, RECENT_KEY, updated)
    setDraft('')
    setResults([])
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (results[0]) pick(toStock(results[0], draft))
  }

  // Never show one range's (or stock's) figures under another's button while loading.
  const shown = history && stock && history.period === period
    && history.symbol.toUpperCase() === stock.symbol.toUpperCase()
    && history.exchange.toUpperCase() === stock.exchange.toUpperCase() ? history : null
  const series = shown?.series || []
  const up = (history?.change_pct ?? 0) >= 0
  // What the chosen range is measured from: yesterday's close for 1D, else the first close shown.
  const base = (shown?.period === '1d' ? shown.previous_close : null) ?? shown?.first_close ?? null
  const move = shown?.last_close != null && base != null ? shown.last_close - base : null
  const color = up ? '#16a34a' : '#dc2626'
  const stockKey = stock ? `${stock.exchange}:${stock.symbol}` : ''

  return (
    <section className="panel analysis">
      <div className="panel-head">
        <div>
          <h2>Stock analysis</h2>
          <p className="muted">
            Search any listed stock. The AI reads the latest news about it and explains which way it
            may move, with sources.
          </p>
        </div>
      </div>

      <form className="analysis-search" onSubmit={submit} role="search">
        <input
          className="search"
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          placeholder="Search a company or ticker, e.g. Tata Steel, INFY, NVIDIA"
          aria-label="Search a stock"
          autoComplete="off"
        />
        {searching && <span className="muted">Searching…</span>}
        {(results.length > 0 || searchError) && (
          <ul className="analysis-results" role="listbox">
            {searchError && <li className="muted analysis-result-empty">{searchError}</li>}
            {results.map((listing) => (
              <li key={listing.symbol}>
                <button type="button" onClick={() => pick(toStock(listing, draft))}>
                  <strong>{listing.company_name}</strong>
                  <span className="muted">
                    {listing.exchange}:{listing.ticker}
                    {listing.quote_type === 'ETF' ? ' · ETF' : ''}
                    {listing.market === 'GLOBAL' ? ' · outside India/US news coverage' : ''}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </form>

      {recent.length > 0 && (
        <div className="analysis-recent">
          <span className="muted">Recent:</span>
          {recent.map((r) => (
            <button
              key={`${r.exchange}:${r.symbol}`}
              type="button"
              className={`chip keyword-chip${stockKey === `${r.exchange}:${r.symbol}` ? ' active' : ''}`}
              onClick={() => pick(r)}
            >
              {r.name}
            </button>
          ))}
        </div>
      )}

      {!stock ? (
        <div className="empty">Pick a stock to see its price history and the AI’s read of the latest news.</div>
      ) : (
        <>
          <div className="analysis-head">
            <div>
              <h3>{stock.name}</h3>
              <span className="muted">{stock.exchange}:{stock.symbol}</span>
            </div>
            {shown?.available && (
              <div className="analysis-price">
                <strong>{money(shown.last_close, shown.currency)}</strong>
                <span className={up ? 'good-text' : 'bad-text'}>
                  {move !== null ? `${move >= 0 ? '+' : '−'}${money(Math.abs(move), shown.currency)} (` : ''}
                  {up ? '+' : ''}{shown.change_pct?.toFixed(2)}%{move !== null ? ')' : ''} · {shown.period_label}
                </span>
              </div>
            )}
          </div>

          {shown?.available && base !== null && (
            <div className={`analysis-compare ${up ? 'is-up' : 'is-down'}`}>
              <div>
                <span className="muted">
                  {shown.period === '1d' ? 'Previous close' : `Start · ${rangeDate(series[0]?.date, shown.period)}`}
                </span>
                <strong>{money(base, shown.currency)}</strong>
              </div>
              <span className="analysis-arrow" aria-hidden="true">→</span>
              <div>
                <span className="muted">Latest · {rangeDate(shown.as_of, shown.period)}</span>
                <strong>{money(shown.last_close, shown.currency)}</strong>
              </div>
            </div>
          )}

          <section className="chart-block">
            <div className="section-title">
              <h3>Price history</h3>
              <div className="segmented" role="group" aria-label="Chart range">
                {PERIODS.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    className={period === p.id ? 'active' : ''}
                    onClick={() => setPeriod(p.id)}
                  >
                    {p.label}
                  </button>
                ))}
              </div>
            </div>
            {historyLoading && !shown ? (
              <div className="empty">Loading prices…</div>
            ) : shown?.available ? (
              <>
                <ResponsiveContainer width="100%" height={280}>
                  <AreaChart data={series} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                    <defs>
                      <linearGradient id="analysisFill" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="0%" stopColor={color} stopOpacity={0.25} />
                        <stop offset="100%" stopColor={color} stopOpacity={0.02} />
                      </linearGradient>
                    </defs>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--grid)" />
                    <XAxis dataKey="date" tick={{ fontSize: 10, fill: 'var(--muted)' }} minTickGap={50} />
                    <YAxis domain={['auto', 'auto']} tick={{ fontSize: 10, fill: 'var(--muted)' }} width={64} />
                    <Tooltip
                      contentStyle={{ background: 'var(--panel)', border: '1px solid var(--line)', borderRadius: 8, fontSize: 12 }}
                      formatter={(value) => [money(Number(value), shown.currency), 'Close']}
                    />
                    <Area type="monotone" dataKey="close" stroke={color} strokeWidth={2} fill="url(#analysisFill)" />
                  </AreaChart>
                </ResponsiveContainer>
                <div className="analysis-range muted">
                  <span>From {series[0]?.date}: {money(shown.first_close, shown.currency)}</span>
                  <span>High {money(shown.high, shown.currency)}</span>
                  <span>Low {money(shown.low, shown.currency)}</span>
                  <span>{shown.note}</span>
                </div>
              </>
            ) : (
              <div className="notice">{shown?.note || 'Price history is unavailable for this stock.'}</div>
            )}
          </section>

          <OpeningRangeCard stock={stock} />

          <StockOutlook
            key={stockKey}
            loadKey={stockKey}
            compactTitle
            load={(refresh) => api.stockOutlook(stock, refresh)}
          />
        </>
      )}
    </section>
  )
}
