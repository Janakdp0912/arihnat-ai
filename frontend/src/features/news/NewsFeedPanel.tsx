import type { ReactNode } from 'react'
import type { FeedItem, NewsTicker } from '../../shared/types'
import ImpactChip from '../../shared/ImpactChip'
import { formatDate, timezoneLabel } from '../../shared/api'
import SavedSessions from './SavedSessions'

interface Props {
  /** The section switcher (Generic / Tracked / Preferred) and its controls. */
  toolbar?: ReactNode
  /** Replaces the default 'no stories' advice (Tracked / Preferred sections). */
  emptyText?: string
  /** Tracked / Preferred: every window reads newest first. */
  newestFirst?: boolean
  /** Hide the text search (Tracked / Preferred: the stock list is the filter). */
  hideSearch?: boolean
  items: FeedItem[]
  range: string
  loading: boolean
  live: boolean
  marketOpen: boolean
  marketLabel: string
  market: string
  lastUpdated: string
  liveBusy: boolean
  query: string
  keywords: string[]
  onQueryChange: (value: string) => void
  onOpenKeywords: () => void
  onRangeChange: (value: string) => void
  onOpen: (id: number) => void
  onSummary: (id: number) => void
  onAnalyse: (stock: NewsTicker) => void
  onLiveRefresh: () => void
}

const ranges = [
  { value: 'today', label: 'Today' },
  { value: 'session', label: 'Live session' },
  { value: '1d', label: '24 hours' },
  { value: '3d', label: '3 days' },
  { value: '7d', label: '7 days' },
]

export default function NewsFeedPanel({
  toolbar, emptyText, newestFirst = false, hideSearch = false, items, range, loading,
  live, marketOpen, marketLabel, market, lastUpdated, liveBusy,
  query, keywords,
  onQueryChange, onOpenKeywords, onRangeChange,
  onOpen, onSummary, onAnalyse, onLiveRefresh,
}: Props) {
  const shown = items
  const rangeLabel = ranges.find((r) => r.value === range)?.label.toLowerCase() || range
  const pastFirst = !newestFirst && (range === '1d' || range === '3d' || range === '7d')
  const closedText = marketLabel === 'All markets'
    ? 'All markets are closed'
    : `${marketLabel} market is closed`
  return (
    <section className="panel news-panel">
      <div className="panel-head">
        <div>
          <h2>Stock news</h2>
          <p className="muted">
            {pastFirst
              ? `Stories from the last ${rangeLabel}, ordered from the earliest day through today.`
              : range === 'session'
                ? `Continuous live category: stories since the current session opened, newest first.`
                : range === 'today'
                  ? `Today's stock news, newest first.`
                  : `Stories from the last ${rangeLabel}, newest first.`}
          </p>
          {live && (
            <p className={`live-note ${marketOpen ? 'live-on' : 'live-off'}`}>
              {marketOpen
                ? `● Live stream · new stories appear here as they publish${lastUpdated ? ` · updated ${lastUpdated}` : ''}.`
                : `◷ ${closedText} — new stories still appear here by themselves (checked every few minutes)${lastUpdated ? ` · updated ${lastUpdated}` : ''}.`}
            </p>
          )}
        </div>
      </div>

      {toolbar}

      <div className="feed-controls feed-controls-row">
          <div className="segmented">
            <button
              className={`live-chip ${marketOpen ? 'live-on' : 'live-off'}`}
              onClick={onLiveRefresh}
              disabled={liveBusy || (!marketOpen && range === 'session')}
              title={`Fetch the latest ${marketLabel} news now (it is also fetched by itself every minute or so)`}
            >
              <span className="live-dot" />
              {liveBusy
                ? 'Refreshing…'
                : marketOpen
                  ? `Live · ${marketLabel} open`
                  : `Paused · ${marketLabel} closed`}
            </button>
            <span className="seg-divider" aria-hidden="true" />
            {ranges.map((r) => (
              <button
                key={r.value}
                className={range === r.value ? 'active' : ''}
                onClick={() => onRangeChange(r.value)}
              >
                {r.label}
              </button>
            ))}
          </div>
      </div>

      {range === 'session' && (
        <SavedSessions market={market} onOpenNews={onOpen} />
      )}

      <div className="feed-search-row">
        {!hideSearch && (
          <input
            className="search"
            placeholder="Search stock, company, event or broker…"
            aria-label="Search stories"
            value={query}
            onChange={(e) => onQueryChange(e.target.value)}
          />
        )}
        <div className="event-chips">
          <button
            type="button"
            className={`keyword-open ${keywords.length ? 'active' : ''}`}
            onClick={onOpenKeywords}
            title="Choose category keywords"
          >
            <span className="keyword-plus" aria-hidden="true">+</span>
            Categories
            {keywords.length > 0 && <span className="keyword-count">{keywords.length}</span>}
          </button>
          {keywords.slice(0, 8).map((keyword) => (
            <span
              key={keyword}
              className="chip chip-active keyword-chip"
              title={`Filter: ${keyword}`}
            >
              {keyword}
            </span>
          ))}
          {keywords.length > 8 && (
            <span className="chip">+{keywords.length - 8} more</span>
          )}
        </div>
      </div>

      {range === 'session' && !marketOpen ? (
        <div className="empty">
          <div className="empty-icon">◷</div>
          <h3>Live session unavailable — market closed</h3>
          <p>
            Live session news starts by itself when India or the US opens.
            Switch to <strong>Today</strong>, <strong>24 hours</strong>, <strong>3 days</strong> or
            {' '}<strong>7 days</strong> to read stored news now.
          </p>
        </div>
      ) : loading ? (
        <div className="empty">Loading news…</div>
      ) : shown.length === 0 ? (
        <div className="empty">
          <div className="empty-icon">◷</div>
          <h3>No stories in this window</h3>
          <p>
            {emptyText || 'Try a longer range, clear the search, or check again when the market opens.'}
          </p>
        </div>
      ) : (
        <div className="news-list" key={range}>
          {shown.map((item, index) => (
            <article
              className={`news-card${index === 0 && !pastFirst ? ' top-headline' : ''}`}
              key={item.id}
              role="button"
              tabIndex={0}
              onClick={() => onOpen(item.id)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault()
                  onOpen(item.id)
                }
              }}
            >
              {index === 0 && !pastFirst && (
                <span className="top-badge">TOP HEADLINE</span>
              )}
              {item.kind === 'news' && (
                <span className={`seen-badge ${item.seen ? 'seen' : 'unseen'}`}>
                  {item.seen ? 'SEEN' : 'UNSEEN'}
                </span>
              )}
              <span className="news-rank">{String(index + 1).padStart(2, '0')}</span>
              <span className="news-body">
                <span className="news-meta">
                  {item.kind === 'report' ? (
                    <span className="news-source">BROKERAGE{item.priority === 1 ? ' · PRIORITY' : ''}</span>
                  ) : (
                    <span className="news-source">{item.source_name}</span>
                  )}
                  <span>
                    {formatDate(item.published_at, item.market)}
                    {timezoneLabel(item.market) && (
                      <span className="tz-label"> {timezoneLabel(item.market)}</span>
                    )}
                  </span>
                  <span className="news-market">{item.market}</span>
                  {item.is_demo && <span className="demo-tag">DEMO</span>}
                </span>
                <span className="news-title">{item.title}</span>
                <span className="news-brief">{item.brief}</span>
                <span className="news-tags">
                  {item.tickers.length > 0 ? (
                    item.tickers.slice(0, 3).map((t) => (
                      <button
                        type="button"
                        key={t.symbol + t.exchange}
                        className={`ticker-tag ${t.direction}`}
                        title={`Open ${t.company_name} in Analysis`}
                        onClick={(e) => { e.stopPropagation(); onAnalyse(t) }}
                        onKeyDown={(e) => e.stopPropagation()}
                      >
                        {t.exchange}:{t.symbol} · {t.event_type.replace('_', ' ')}
                        {t.impact && <span className={`prob-mini impact-text-${t.impact}`}>{t.impact}</span>}
                        {' ↗'}
                      </button>
                    ))
                  ) : (
                    <>
                      <span
                        className="ticker-tag neutral"
                        title="This story has not been confidently linked to a stock yet"
                      >
                        {item.source_name}
                      </span>
                      {item.ai_pending ? (
                        <ImpactChip impact="" pending />
                      ) : (
                        <span className="no-stock-note">
                          No listed stock in this story · chart may be unavailable
                        </span>
                      )}
                    </>
                  )}
                  {item.kind === 'news' && item.tickers.length > 0 && (
                    <>
                      <span className="chart-hint">▤ brief &amp; chart</span>
                      <button
                        type="button"
                        className="summary-chip"
                        onClick={(e) => {
                          e.stopPropagation()
                          onSummary(item.id)
                        }}
                        title="Short summary about this stock"
                      >
                        ⌁ Summary
                      </button>
                    </>
                  )}
                  {item.kind === 'report' && (
                    <span className="ticker-tag neutral">{item.source_name}</span>
                  )}
                </span>
              </span>
              <span className="news-arrow">↗</span>
            </article>
          ))}
        </div>
      )}
    </section>
  )
}
