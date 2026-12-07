import { useEffect, useRef, useState } from 'react'
import { api } from '../../shared/api'
import type { PreferredStock, StockPick, WatchlistItem, WatchlistSearch } from '../../shared/types'
import type { Notify } from '../../app/useBanner'
import type { NewsView } from './useNewsFeed'

const LIMITS = [10, 20, 30, 50, 80, 100]

const SECTIONS: { id: NewsView; label: string; hint: string; icon: JSX.Element }[] = [
  {
    id: 'generic',
    label: 'Generic News',
    hint: 'Get the latest updates on all market news, as soon as they break.',
    icon: (
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h13v14H6a2 2 0 0 1-2-2V5Z" /><path d="M17 9h3v8a2 2 0 0 1-2 2" /><path d="M7.5 9h6M7.5 12.5h6M7.5 16h4" /></svg>
    ),
  },
  {
    id: 'tracked',
    label: 'Tracked News',
    hint: 'Watch all the news about the stocks on your Watchlist.',
    icon: (
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2.5 12s3.5-6.5 9.5-6.5S21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12Z" /><circle cx="12" cy="12" r="3" /></svg>
    ),
  },
  {
    id: 'preferred',
    label: 'Preferred News',
    hint: 'Watch all the news about your favourite companies (up to 25).',
    icon: (
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m12 3.5 2.6 5.3 5.9.9-4.25 4.1 1 5.8L12 16.9l-5.25 2.7 1-5.8L3.5 9.7l5.9-.9L12 3.5Z" /></svg>
    ),
  },
]

interface Props {
  view: NewsView
  onViewChange: (view: NewsView) => void
  client: string
  limit: number
  onLimitChange: (value: number) => void
  /** The Watchlist or the preferred list changed: reload the section's news. */
  onListChange: () => void
  onGoToWatchlist: () => void
  notify: Notify
}

const pickKey = (s: StockPick) => `${s.exchange}:${s.symbol}:${s.name}`

// The section switcher at the top of Stock news, plus each section's own
// controls: nothing for Generic, the Watchlist stocks for Tracked, and the
// add/remove list for Preferred.
export default function NewsSections({
  view, onViewChange, client, limit, onLimitChange, onListChange, onGoToWatchlist, notify,
}: Props) {
  return (
    <div className="news-sections">
      <div className="news-section-tabs" role="tablist" aria-label="News sections">
        {SECTIONS.map((section) => (
          <button
            key={section.id}
            type="button"
            role="tab"
            aria-selected={view === section.id}
            className={`news-section-card${view === section.id ? ' active' : ''}`}
            onClick={() => onViewChange(section.id)}
          >
            <span className="news-section-icon">{section.icon}</span>
            <span className="news-section-text">
              <span className="news-section-title">{section.label}</span>
              <span className="news-section-desc">{section.hint}</span>
            </span>
          </button>
        ))}
      </div>
      {view === 'tracked' && (
        <TrackedStocks
          limit={limit}
          onLimitChange={onLimitChange}
          onListChange={onListChange}
          onGoToWatchlist={onGoToWatchlist}
          notify={notify}
        />
      )}
      {view === 'preferred' && (
        <PreferredStocks
          client={client}
          limit={limit}
          onLimitChange={onLimitChange}
          onListChange={onListChange}
          notify={notify}
        />
      )}
    </div>
  )
}

function LimitSelect({ limit, onLimitChange }: { limit: number; onLimitChange: (v: number) => void }) {
  return (
    <label className="limit-select" title="How many stories to show">
      Show
      <select value={limit} onChange={(e) => onLimitChange(Number(e.target.value))}>
        {LIMITS.map((n) => <option key={n} value={n}>{n}</option>)}
      </select>
    </label>
  )
}

// Type-ahead search: waits a moment after typing and ignores out-of-order answers.
function useTypeahead<T>(query: string, search: (text: string) => Promise<T[]>) {
  const [results, setResults] = useState<T[]>([])
  const seq = useRef(0)
  useEffect(() => {
    const text = query.trim()
    if (!text) { setResults([]); return }
    const mine = ++seq.current
    const timer = window.setTimeout(() => {
      search(text)
        .then((list) => { if (mine === seq.current) setResults(list) })
        .catch(() => { if (mine === seq.current) setResults([]) })
    }, 180)
    return () => window.clearTimeout(timer)
    // search is a stable api function
  }, [query])
  return [results, setResults] as const
}

function useCloseOnOutside(box: React.RefObject<HTMLDivElement>, close: () => void) {
  useEffect(() => {
    const onDown = (event: MouseEvent) => {
      if (box.current && !box.current.contains(event.target as Node)) close()
    }
    document.addEventListener('mousedown', onDown)
    return () => document.removeEventListener('mousedown', onDown)
  }, [])
}

// Tracked News follows the Watchlist itself: adding or removing a stock here
// changes the Watchlist tab too.
function TrackedStocks({ limit, onLimitChange, onListChange, onGoToWatchlist, notify }: {
  limit: number
  onLimitChange: (v: number) => void
  onListChange: () => void
  onGoToWatchlist: () => void
  notify: Notify
}) {
  const [items, setItems] = useState<WatchlistItem[] | null>(null)
  const [query, setQuery] = useState('')
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [results, setResults] = useTypeahead<WatchlistSearch>(query, api.watchlistSearch)
  const box = useRef<HTMLDivElement>(null)
  useCloseOnOutside(box, () => setOpen(false))

  const load = () => api.watchlist().then(setItems).catch(() => setItems([]))
  useEffect(() => { void load() }, [])

  async function change(action: () => Promise<unknown>, done: string) {
    setBusy(true)
    try {
      await action()
      await load()
      onListChange()
      notify(done)
    } catch (error) {
      notify((error as Error).message, 'error')
    } finally {
      setBusy(false)
    }
  }

  function add(stock: WatchlistSearch) {
    setQuery('')
    setResults([])
    setOpen(false)
    if (stock.saved || items?.some((i) => i.symbol === stock.symbol)) {
      notify(`${stock.company_name} is already on your Watchlist.`)
      return
    }
    void change(
      () => api.addWatchlist({
        symbol: stock.symbol, exchange: stock.exchange, company_name: stock.company_name,
        market: stock.market, currency: stock.currency,
      }),
      `${stock.company_name} added to your Watchlist. Its latest news is being fetched and will appear here by itself.`,
    )
  }

  return (
    <div className="stock-picker">
      <div className="stock-picker-row">
        <div className="stock-picker-search" ref={box}>
          <input
            className="search"
            value={query}
            disabled={busy}
            placeholder="Add a stock to your Watchlist: name or symbol (e.g. Reliance, INFY, Apple)"
            aria-label="Add a stock to the Watchlist"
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
                <li key={`${stock.exchange}:${stock.symbol}`}>
                  <button type="button" onMouseDown={(event) => event.preventDefault()} onClick={() => add(stock)}>
                    <span className="stock-picker-name">{stock.company_name}{stock.saved ? ' ✓' : ''}</span>
                    <span className="stock-picker-sym">{stock.exchange ? `${stock.exchange}:` : ''}{stock.symbol}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
        <LimitSelect limit={limit} onLimitChange={onLimitChange} />
        <button type="button" className="btn btn-ghost" onClick={onGoToWatchlist}>
          Open Watchlist
        </button>
      </div>
      {items === null ? (
        <p className="stock-picker-hint">Loading your Watchlist…</p>
      ) : items.length === 0 ? (
        <p className="stock-picker-hint">Your Watchlist is empty. Search above to add stocks; their news shows here.</p>
      ) : (
        <div className="stock-picker-chips tracked-chips" aria-label="Watchlist stocks">
          {items.map((item) => (
            <span className="chip chip-llm stock-chip" key={item.id}>
              {item.company_name || item.symbol}
              <button
                type="button"
                aria-label={`Remove ${item.company_name || item.symbol} from the Watchlist`}
                disabled={busy}
                onClick={() => void change(
                  () => api.removeWatchlist(item.id),
                  `${item.company_name || item.symbol} removed from your Watchlist.`,
                )}
              >
                ×
              </button>
            </span>
          ))}
        </div>
      )}
    </div>
  )
}

function PreferredStocks({ client, limit, onLimitChange, onListChange, notify }: {
  client: string
  limit: number
  onLimitChange: (v: number) => void
  onListChange: () => void
  notify: Notify
}) {
  const [stocks, setStocks] = useState<PreferredStock[] | null>(null)
  const [max, setMax] = useState(25)
  const [query, setQuery] = useState('')
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [results, setResults] = useTypeahead<StockPick>(query, api.newsStockSearch)
  const box = useRef<HTMLDivElement>(null)
  useCloseOnOutside(box, () => setOpen(false))

  useEffect(() => {
    api.preferred(client)
      .then((state) => { setStocks(state.stocks); setMax(state.max) })
      .catch((error) => { setStocks([]); notify((error as Error).message, 'error') })
    // notify is stable
  }, [client])

  async function change(action: () => Promise<{ stocks: PreferredStock[]; max: number }>, done: string) {
    setBusy(true)
    try {
      const state = await action()
      setStocks(state.stocks)
      setMax(state.max)
      onListChange()
      notify(done)
    } catch (error) {
      notify((error as Error).message, 'error')
    } finally {
      setBusy(false)
    }
  }

  function add(stock: StockPick) {
    setQuery('')
    setResults([])
    setOpen(false)
    if (stocks?.some((s) => s.symbol === stock.symbol && s.exchange === stock.exchange && s.name === stock.name)) return
    if ((stocks?.length ?? 0) >= max) {
      notify(`You can choose up to ${max} stocks. Remove one first.`, 'error')
      return
    }
    void change(
      () => api.preferredAdd(client, stock),
      `${stock.name} added. Its latest news is being fetched and will appear here by itself.`,
    )
  }

  const full = (stocks?.length ?? 0) >= max
  return (
    <div className="stock-picker">
      <div className="stock-picker-row">
        <div className="stock-picker-search" ref={box}>
          <input
            className="search"
            value={query}
            disabled={busy || full}
            placeholder={full ? `List full (${max}). Remove a stock to add another.` : 'Add a stock: name or symbol (e.g. Reliance, INFY, Apple)'}
            aria-label="Add a preferred stock"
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
                <li key={pickKey(stock)}>
                  <button type="button" onMouseDown={(event) => event.preventDefault()} onClick={() => add(stock)}>
                    <span className="stock-picker-name">{stock.name}</span>
                    <span className="stock-picker-sym">{stock.exchange}:{stock.symbol}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
        <LimitSelect limit={limit} onLimitChange={onLimitChange} />
        <span className="preferred-count" aria-live="polite">{stocks?.length ?? 0} / {max}</span>
      </div>
      {stocks && stocks.length > 0 && (
        <div className="stock-picker-chips" aria-label="Preferred stocks">
          {stocks.map((stock) => (
            <span className="chip chip-llm stock-chip" key={stock.id}>
              {stock.name}
              <button
                type="button"
                aria-label={`Remove ${stock.name}`}
                disabled={busy}
                onClick={() => void change(() => api.preferredRemove(client, stock.id), `${stock.name} removed.`)}
              >
                ×
              </button>
            </span>
          ))}
        </div>
      )}
      {stocks && stocks.length === 0 && (
        <p className="stock-picker-hint">Search above and add the stocks you care about.</p>
      )}
    </div>
  )
}
