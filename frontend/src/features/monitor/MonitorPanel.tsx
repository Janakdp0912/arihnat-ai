import { useEffect, useRef, useState } from 'react'
import { api, formatDate } from '../../shared/api'
import type { StockPick } from '../../shared/types'
import type { Monitor } from './useMonitor'

const keyOf = (s: StockPick) => `${s.exchange}:${s.symbol}`

interface Props {
  monitor: Monitor
  onOpenStory: (id: number) => void
}

export default function MonitorPanel({ monitor, onOpenStory }: Props) {
  const [query, setQuery] = useState('')
  const [results, setResults] = useState<StockPick[]>([])
  const [open, setOpen] = useState(false)
  const seq = useRef(0)
  const box = useRef<HTMLDivElement>(null)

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
    void monitor.follow(stock)
  }

  return (
    <section className="panel monitor">
      <div className="panel-head">
        <div>
          <h2>Monitor</h2>
          <p className="muted">
            Add the stocks you care about. When news appears about one of them, a pop-up shows on
            screen and you can read it. New stories are checked every few minutes.
          </p>
        </div>
        <button type="button" className="btn btn-ghost" onClick={() => void monitor.checkNow()} disabled={!monitor.stocks.length}>
          Check now
        </button>
      </div>

      <div className="monitor-desktop">
        <span className="muted">
          {monitor.desktop === 'unsupported' && 'Desktop notifications are not supported in this browser.'}
          {monitor.desktop === 'blocked' && 'Desktop notifications are blocked. Allow them for this site in your browser settings.'}
          {monitor.desktop === 'off' && 'Get a desktop notification when this tab is in the background.'}
          {monitor.desktop === 'on' && 'Desktop notifications are on. Keep this tab open (it can be in the background).'}
        </span>
        {monitor.desktop === 'off' && (
          <button type="button" className="btn btn-ghost btn-small" onClick={() => void monitor.enableDesktop()}>
            Turn on desktop notifications
          </button>
        )}
        {monitor.desktop === 'on' && (
          <button type="button" className="btn btn-ghost btn-small" onClick={monitor.disableDesktop}>Turn off</button>
        )}
      </div>

      <div className="stock-picker-search monitor-search" ref={box}>
        <input
          className="search"
          value={query}
          placeholder="Add a stock to follow — name or symbol (e.g. Reliance, INFY, Apple)"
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

      {monitor.stocks.length > 0 && (
        <div className="stock-picker-chips" aria-label="Followed stocks">
          {monitor.stocks.map((stock) => (
            <span className="chip chip-llm stock-chip" key={stock.id}>
              {stock.name}
              <button type="button" aria-label={`Stop following ${stock.name}`} onClick={() => void monitor.unfollow(stock.id)}>×</button>
            </span>
          ))}
        </div>
      )}

      <div className="section-title monitor-alerts-head">
        <h3>Alerts{monitor.unread > 0 ? ` · ${monitor.unread} unread` : ''}</h3>
        {monitor.unread > 0 && (
          <button type="button" className="btn btn-ghost btn-small" onClick={monitor.markAllRead}>Mark all read</button>
        )}
      </div>

      {!monitor.stocks.length ? (
        <div className="empty">Follow a stock above and its news will show up here and pop up on screen.</div>
      ) : !monitor.alerts.length ? (
        <div className="empty">No new stories yet. You will be told the moment one appears.</div>
      ) : (
        <ul className="monitor-list">
          {monitor.alerts.map((alert) => (
            <li key={alert.id}>
              <button
                type="button"
                className={`monitor-item${alert.read ? '' : ' unread'}`}
                onClick={() => { onOpenStory(alert.news_id); monitor.markStoryRead(alert.news_id) }}
              >
                <span className="monitor-item-stock">{alert.stock.name}</span>
                <span className="monitor-item-title">{alert.title}</span>
                <span className="muted monitor-item-meta">
                  {alert.source_name}{alert.published_at ? ` · ${formatDate(alert.published_at)}` : ''}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
