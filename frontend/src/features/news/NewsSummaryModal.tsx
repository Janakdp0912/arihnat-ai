import { useEffect } from 'react'
import type { NewsSummary } from '../../shared/types'
import ImpactChip from '../../shared/ImpactChip'

interface Props {
  summary: NewsSummary | null
  loading: boolean
  onClose: () => void
  onOpenFull: (id: number) => void
}

export default function NewsSummaryModal({ summary, loading, onClose, onOpenFull }: Props) {
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const hasStock = Boolean(summary?.symbol)

  return (
    <div className="modal-backdrop news-modal-backdrop" onClick={onClose}>
      <div
        className="modal summary-modal"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-label="Stock summary"
      >
        <button className="drawer-close" onClick={onClose} aria-label="Close">×</button>
        {loading || !summary ? (
          <div className="empty">Summarising this stock…</div>
        ) : (
          <>
            <div className="modal-head">
              <span className="eyebrow">STOCK SUMMARY · {summary.market}</span>
              <h2>{summary.headline}</h2>
              <div className="modal-tickers">
                {hasStock ? (
                  <span className={`ticker-tag ${summary.direction}`}>
                    {summary.exchange}:{summary.symbol} · {summary.company_name}
                  </span>
                ) : (
                  <span className="ticker-tag neutral">No listed stock linked</span>
                )}
                {summary.event_type && (
                  <span className="ticker-tag neutral">
                    {summary.event_type.replace(/_/g, ' ')}
                  </span>
                )}
              </div>
            </div>

            {hasStock && (
              <section className="chance-block">
                <div className="chance-head">
                  <span className="eyebrow">AI READ</span>
                  {summary.impact
                    ? <ImpactChip impact={summary.impact} />
                    : <ImpactChip impact="" pending />}
                </div>
                <p className="chance-basis">
                  The AI’s judgement from the story itself, not a forecast or a probability,
                  and not investment advice.
                </p>
              </section>
            )}

            <section className="reason-block">
              <div className="section-title">
                <h3>Brief</h3>
                <span className="source-badge">{summary.source}</span>
              </div>
              <p>{summary.summary}</p>
            </section>

            {summary.key_points.length > 0 && (
            <section className="summary-points">
              <h3>Key points</h3>
              <ul>
                {summary.key_points.map((point) => (
                  <li key={point}>{point}</li>
                ))}
              </ul>
            </section>
            )}

            <div className="modal-footer">
              <button
                className="btn btn-ghost btn-small"
                onClick={() => onOpenFull(summary.news_id)}
              >
                Full brief &amp; chart
              </button>
              <button className="btn btn-small" onClick={onClose}>Close</button>
            </div>
          </>
        )}
      </div>
    </div>
  )
}
