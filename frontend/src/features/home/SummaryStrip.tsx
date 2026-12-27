import type { Summary } from '../../shared/types'
import { formatDate } from '../../shared/api'

interface Props {
  summary: Summary | null
  onOpenNews: (id: number) => void
  onGoTo: (tab: 'news' | 'movers' | 'brokerage') => void
  onOpenRatingChanges: () => void
}

export default function SummaryStrip({ summary, onOpenNews, onGoTo, onOpenRatingChanges }: Props) {
  if (!summary) return null
  return (
    <section className="briefing">
      <div className="briefing-head">
        <div>
          <span className="eyebrow">TODAY'S BRIEFING</span>
          <h2>Market at a glance</h2>
        </div>
        <span className="muted">Updated continuously from public feeds</span>
      </div>

      <section className="focus-section" aria-labelledby="focus-heading">
        <div className="focus-heading">
          <h3 id="focus-heading">Headlines in focus</h3>
          <span>Latest stories worth a closer look</span>
        </div>
        {summary.top_headlines.length === 0 ? <p className="muted">No headlines yet.</p> : (
          <div className="focus-grid">
            {summary.top_headlines.map((headline, index) => (
              <button
                className={`focus-card${index > 1 ? ' focus-card-more' : ''}`}
                key={headline.id}
                onClick={() => onOpenNews(headline.id)}
              >
                <span className="focus-number">{String(index + 1).padStart(2, '0')}</span>
                <span className="focus-source">{headline.source_name} · {formatDate(headline.published_at)}</span>
                <span className="focus-title">{headline.title}</span>
                <span className="focus-arrow" aria-hidden="true">↗</span>
              </button>
            ))}
          </div>
        )}
      </section>

      <div className="stat-grid">
        <button className="stat-card" onClick={() => onGoTo('news')}>
          <span className="stat-icon">◷</span>
          <span className="stat-value">{summary.news_today}</span>
          <span className="stat-label">News today</span>
          <span className="stat-sub">{summary.news_7d} in last 7 days</span>
        </button>
        <button className="stat-card" onClick={() => onGoTo('movers')}>
          <span className="stat-icon">↗</span>
          <span className="stat-value">{summary.news_items}</span>
          <span className="stat-label">Tracked items</span>
          <span className="stat-sub">open movers →</span>
        </button>
        <button className="stat-card accent-green" onClick={onOpenRatingChanges}>
          <span className="stat-icon">＋</span>
          <span className="stat-value">{summary.new_buys}</span>
          <span className="stat-label">New / upgraded buys</span>
          <span className="stat-sub">brokers’ rating changes, last 7 days</span>
        </button>
        <button className="stat-card accent-red" onClick={onOpenRatingChanges}>
          <span className="stat-icon">↓</span>
          <span className="stat-value">{summary.downgrades}</span>
          <span className="stat-label">Downgrades to sell</span>
          <span className="stat-sub">brokers’ rating changes, last 7 days</span>
        </button>
      </div>

      <div className="briefing-brokerage">
        <h3>Brokerage desk</h3>
        <div className="brokerage-brief-list">
          {summary.top_calls.length === 0 && <p className="muted">No research calls read in the last 7 days.</p>}
          {summary.top_calls.map((c) => (
            <button className="mini-item" key={c.id} onClick={() => onGoTo('brokerage')}>
              <span className="mini-source">{c.broker}{c.action !== 'call' ? ` · ${c.action}` : ''}</span>
              <span className="mini-title">{c.ticker_symbol} <span className="rating-pill">{c.new_rating}</span></span>
            </button>
          ))}
        </div>
      </div>
    </section>
  )
}
