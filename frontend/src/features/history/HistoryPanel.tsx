import type { ViewedNews } from '../../shared/types'
import { formatDate, timezoneLabel } from '../../shared/api'

interface Props {
  viewed: ViewedNews[]
  onOpenNews: (id: number) => void
}

export default function HistoryPanel({ viewed, onOpenNews }: Props) {
  return (
    <section className="panel history-panel">
      <div className="panel-head">
        <div>
          <h2>History</h2>
          <p className="muted">
            Every stock story you open is saved here automatically.
          </p>
        </div>
      </div>

      <div className="history-section">
        <div className="section-title">
          <h3>Viewed news · {viewed.length}</h3>
          <span className="muted">Open any story again for its summary and linked stocks</span>
        </div>
        {viewed.length === 0 ? (
          <div className="empty empty-small">
            <div className="empty-icon">◷</div>
            <h3>No viewed stories yet</h3>
            <p>Open any stock news item and it will be saved here.</p>
          </div>
        ) : (
          <div className="viewed-list">
            {viewed.map((item) => (
              <button className="viewed-card" key={item.id} onClick={() => onOpenNews(item.id)}>
                <span className="viewed-meta">
                  <span className="viewed-source">{item.source_name}</span>
                  <span>
                    viewed {formatDate(item.viewed_at)}
                    {item.view_count > 1 ? ` · ${item.view_count}×` : ''}
                  </span>
                </span>
                <span className="viewed-title">{item.title}</span>
                <span className="viewed-brief">{item.brief}</span>
                <span className="news-tags">
                  {item.tickers.slice(0, 3).map((t) => (
                    <span key={t.symbol + t.exchange} className={`ticker-tag ${t.direction}`}>
                      {t.exchange}:{t.symbol} · {t.event_type.replace('_', ' ')}
                    </span>
                  ))}
                  <span className="chart-hint">▤ open story</span>
                  <span className="news-market">
                    {item.market}
                    {timezoneLabel(item.market) ? ` · ${timezoneLabel(item.market)}` : ''}
                  </span>
                </span>
              </button>
            ))}
          </div>
        )}
      </div>
    </section>
  )
}
