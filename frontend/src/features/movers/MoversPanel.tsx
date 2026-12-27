import { useSessionState } from '../../shared/useSessionState'
import type { Mover } from '../../shared/types'
import ImpactChip from '../../shared/ImpactChip'
import { formatDate } from '../../shared/api'
import { yahooSymbol } from '../watchlist/format'
import type { Watchlist } from '../watchlist/useWatchlist'

interface Props {
  movers: Mover[]
  market: string
  sourceKind: string | null
  watchlist: Watchlist
}

function tone(value: string): string {
  if (value === 'up' || value === 'high' || value === 'buy') return 'good'
  if (value === 'down' || value === 'sell') return 'bad'
  return 'neutral'
}

// Stocks ranked by how likely a news-driven move is. The star pins a stock to
// the Watchlist tab.
export default function MoversPanel({ movers, market, sourceKind, watchlist }: Props) {
  const [query, setQuery] = useSessionState('ari-movers-query', '')
  // Keep only the stock's key, so the open drawer shows fresh data after a reload.
  const [selectedKey, setSelectedKey] = useSessionState<string | null>('ari-movers-selected', null)
  const keyOf = (m: Mover) => `${m.ticker.exchange}:${m.ticker.symbol}`
  const selected = movers.find((m) => keyOf(m) === selectedKey) ?? null
  const setSelected = (m: Mover | null) => setSelectedKey(m ? keyOf(m) : null)

  function pinMover(mover: Mover) {
    void watchlist.pin({
      symbol: yahooSymbol(mover),
      exchange: mover.ticker.exchange,
      company_name: mover.ticker.company_name,
      market: mover.ticker.market,
    })
  }

  const rows = movers.filter((m) => {
    if (market !== 'ALL' && m.ticker.market !== market) return false
    if (!query.trim()) return true
    const q = query.toLowerCase()
    return `${m.ticker.symbol} ${m.ticker.company_name} ${m.signal} ${m.reasoning}`.toLowerCase().includes(q)
  })

  return (
    <section className="panel">
      <div className="panel-head">
        <div>
          <h2>Movers</h2>
          <p className="muted">
            Stocks the AI ranks most likely to make a news-driven move over the next 1–5 sessions.
            {sourceKind === 'llm' && <span className="chip chip-llm">AI ranked</span>}
          </p>
        </div>
        <input
          className="search"
          placeholder="Filter tickers or reasons…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      </div>

      {watchlist.message && <p className="wl-note">{watchlist.message}</p>}
      {watchlist.error && <p className="wl-error">{watchlist.error}</p>}

      {rows.length === 0 ? (
        <EmptyState />
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th className="col-rank">#</th>
                <th>Company</th>
                <th>Event signal</th>
                <th>Lean</th>
                <th>Confidence</th>
                <th>Impact</th>
                <th title="News stories about this stock in the 14 days before ranking">News</th>
                <th></th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {rows.map((m) => {
                const symbol = yahooSymbol(m)
                const isPinned = watchlist.pinned.has(symbol)
                return (
                  <tr key={`${m.run_at}-${m.ticker.symbol}`} onClick={() => setSelected(m)} className="clickable">
                    <td className="col-rank rank-cell">{m.rank}</td>
                    <td>
                      <div className="ticker-name">{m.ticker.company_name}</div>
                      <div className="ticker-symbol">{m.ticker.exchange}:{m.ticker.symbol}</div>
                    </td>
                    <td className="signal-cell" title={m.reasoning}>{m.signal}</td>
                    <td><span className={`chip ${tone(m.direction)}`}>{m.direction}</span></td>
                    <td><span className={`chip ${tone(m.confidence)}`}>{m.confidence}</span></td>
                    <td className="center">
                      <ImpactChip impact={m.impact} compact />
                    </td>
                    <td
                      className="center news-count"
                      title="The same announcement filed on NSE and BSE counts twice"
                    >
                      <div>{m.signal_count} {m.signal_count === 1 ? 'story' : 'stories'}</div>
                      <div className="muted">from {m.source_count} {m.source_count === 1 ? 'feed' : 'feeds'}</div>
                    </td>
                    <td className="center">
                      <button
                        type="button"
                        className={`star-btn ${isPinned ? 'star-on' : ''}`}
                        title={isPinned ? 'On your watchlist' : 'Add to watchlist and track live movement'}
                        onClick={(e) => {
                          e.stopPropagation()
                          if (!isPinned) pinMover(m)
                        }}
                        disabled={isPinned || watchlist.pinBusy}
                      >
                        {isPinned ? '★' : '☆'}
                      </button>
                    </td>
                    <td className="chevron">›</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}

      {selected && (
        <div className="drawer-backdrop" onClick={() => setSelected(null)}>
          <aside className="drawer" onClick={(e) => e.stopPropagation()}>
            <button className="drawer-close" onClick={() => setSelected(null)} aria-label="Close">×</button>
            <div className="drawer-eyebrow">Rank {selected.rank} · {formatDate(selected.run_at)}</div>
            <h2>{selected.ticker.company_name}</h2>
            <div className="ticker-symbol">{selected.ticker.exchange}:{selected.ticker.symbol} · {selected.ticker.sector || '—'}</div>
            <div className="chip-row">
              <span className={`chip ${tone(selected.direction)}`}>{selected.direction}</span>
              <span className={`chip ${tone(selected.confidence)}`}>{selected.confidence} confidence</span>
              <ImpactChip impact={selected.impact} />
              <span className={`chip ${selected.source_kind === 'llm' ? 'chip-llm' : ''}`}>{selected.source_kind}</span>
            </div>
            <p className="drawer-note">Ranked by AI from its reading of the news below. Impact is a judgement, not a forecast or probability.</p>

            <h3>Why it ranked here</h3>
            <p className="reasoning">{selected.reasoning}</p>

            <h3>Evidence ({selected.evidence.length})</h3>
            <div className="evidence-list">
              {selected.evidence.map((e) => (
                <article className="evidence" key={e.id}>
                  <div className="evidence-meta">
                    <span className="source">{e.source_name}</span>
                    <span>{formatDate(e.published_at)}</span>
                    {e.is_demo && <span className="chip chip-demo">DEMO</span>}
                  </div>
                  <a href={e.url} target="_blank" rel="noreferrer">{e.title}</a>
                  {e.event_type && <div className="event-tag">{e.event_type.replace('_', ' ')}</div>}
                  {e.signal_reasoning && <p className="evidence-reason">{e.signal_reasoning}</p>}
                </article>
              ))}
            </div>
          </aside>
        </div>
      )}
    </section>
  )
}

function EmptyState() {
  return (
    <div className="empty">
      <div className="empty-icon">⌁</div>
      <h3>No ranking yet</h3>
      <p>Click <strong>Generate</strong> to fetch fresh news. The AI ranks stocks once it has read the stories.</p>
    </div>
  )
}
