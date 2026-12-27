import { useEffect, useState } from 'react'
import { api } from '../../shared/api'
import { useSessionState } from '../../shared/useSessionState'
import type { WatchlistSearch } from '../../shared/types'
import { money, quoteChip, volume } from './format'
import type { PinRequest, Watchlist } from './useWatchlist'

interface Props {
  watchlist: Watchlist
}

// Pinned companies from any exchange; live quotes for NSE/BSE.
export default function WatchlistPanel({ watchlist }: Props) {
  const { quotesAt, quotesBusy, loadQuotes, setError } = watchlist
  const [search, setSearch] = useSessionState('ari-watchlist-search', '')
  const [results, setResults] = useState<WatchlistSearch[]>([])
  const [searching, setSearching] = useState(false)

  // Global company search is debounced so typing does not search on every key.
  useEffect(() => {
    const text = search.trim()
    if (text.length < 2) {
      setResults([])
      setSearching(false)
      return
    }
    let active = true
    setSearching(true)
    const timer = window.setTimeout(() => {
      api.watchlistSearch(text)
        .then((list) => { if (active) setResults(list) })
        .catch((error) => { if (active) setError((error as Error).message) })
        .finally(() => { if (active) setSearching(false) })
    }, 350)
    return () => {
      active = false
      window.clearTimeout(timer)
    }
  }, [search, setError])

  async function pin(item: PinRequest) {
    if (await watchlist.pin(item)) {
      setSearch('')
      setResults([])
    }
  }

  return (
    <section className="panel priority-panel">
      <div className="panel-head">
        <div>
          <h2>Watchlist · live movement</h2>
          <p className="muted">
            Pin any listed company. Prices come from Angel One for NSE and BSE and refresh
            while this tab is open; other exchanges show no price.
          </p>
        </div>
        <div className="priority-actions">
          {quotesAt && <span className="muted">Updated {quotesAt}</span>}
          <button className="btn btn-ghost" onClick={() => void loadQuotes()} disabled={quotesBusy}>
            {quotesBusy ? 'Refreshing…' : 'Refresh quotes'}
          </button>
        </div>
      </div>

      <div className="priority-search">
        <input
          className="search"
          placeholder="Search any company or ticker — Reliance, Toyota, SAP, 7203.T…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <span className="muted">
          {searching ? 'Searching world listings…' : 'Pick a listing below to add it to your watchlist.'}
        </span>
      </div>

      {results.length > 0 && (
        <div className="wl-results">
          {results.map((result) => (
            <button
              type="button"
              key={result.symbol}
              className="wl-result"
              onClick={() => void pin(result)}
              disabled={watchlist.pinBusy || result.saved}
            >
              <span>
                <span className="ticker-name">{result.company_name}</span>
                <span className="ticker-symbol">
                  {result.exchange}:{result.ticker} · {result.market} · {result.quote_type}
                </span>
              </span>
              <span className={`chip ${result.saved ? 'good' : ''}`}>
                {result.saved ? '★ Pinned' : '+ Pin'}
              </span>
            </button>
          ))}
        </div>
      )}

      {watchlist.message && <p className="wl-note">{watchlist.message}</p>}
      {watchlist.error && <p className="wl-error">{watchlist.error}</p>}

      {!watchlist.loaded && !watchlist.error ? (
        <p className="muted">Loading your watchlist…</p>
      ) : watchlist.quotes.length === 0 ? (
        <div className="empty wl-empty">
          <div className="empty-icon">☆</div>
          <h3>Your watchlist is empty</h3>
          <p>Search any company above, or tap the star on a ranked stock in the Movers tab.</p>
        </div>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Company</th>
                <th>Live price</th>
                <th>Change</th>
                <th>Day range</th>
                <th>Volume</th>
                <th>Session</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {watchlist.quotes.map((item) => (
                <tr key={item.id}>
                  <td>
                    <div className="ticker-name">{item.company_name}</div>
                    <div className="ticker-symbol">{item.exchange}:{item.ticker} · {item.market}</div>
                  </td>
                  <td className="mono">
                    {item.available && item.price !== null
                      ? `${money(item.price)} ${item.currency}`.trim()
                      : '—'}
                  </td>
                  <td>
                    {item.change_percent !== null ? (
                      <>
                        <span className={`chip ${quoteChip(item.change_percent)}`}>
                          {item.change_percent > 0 ? '▲' : item.change_percent < 0 ? '▼' : '·'}{' '}
                          {Math.abs(item.change_percent).toFixed(2)}%
                        </span>
                        <div className="ticker-symbol">
                          {item.change !== null && item.change > 0 ? '+' : ''}
                          {money(item.change)}
                        </div>
                      </>
                    ) : (
                      <span className="muted">—</span>
                    )}
                  </td>
                  <td className="mono muted nowrap">
                    {item.day_low !== null && item.day_high !== null
                      ? `${money(item.day_low)} – ${money(item.day_high)}`
                      : '—'}
                  </td>
                  <td className="mono muted">{volume(item.volume)}</td>
                  <td>
                    <span className={`chip ${
                      item.market_open === true ? 'good' : item.market_open === false ? 'neutral' : ''
                    }`}>
                      {item.market_open === true ? 'open' : item.market_open === false ? 'closed' : 'global'}
                    </span>
                    <div className="ticker-symbol">
                      {item.market_label}{item.available && item.source ? ` · ${item.source}` : ''}
                    </div>
                  </td>
                  <td className="center">
                    <button
                      type="button"
                      className="star-btn"
                      title="Remove from watchlist"
                      onClick={() => void watchlist.unpin(item.id)}
                      disabled={watchlist.pinBusy}
                    >
                      ×
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
