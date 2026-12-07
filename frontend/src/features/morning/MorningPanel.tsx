import type { MorningItem, MorningRun } from '../../shared/types'
import { formatDate } from '../../shared/api'
import ImpactChip from '../../shared/ImpactChip'

interface Props {
  run: MorningRun | null
  loading: boolean
  busy: boolean
  market: string
  onBuild: () => void
}

function ItemCard({ item }: { item: MorningItem }) {
  const direction = item.direction === 'up' ? 'good' : 'bad'
  // The AI's overview, its key points, then the calls and stories it is based on.
  const summary = item.reasons.find((r) => r.kind === 'ai')
  const points = item.reasons.filter((r) => r.kind === 'ai_point')
  const sources = item.reasons.filter((r) => r.kind !== 'ai' && r.kind !== 'ai_point')
  return (
    <article className="morning-card">
      <div className="morning-card-head">
        <div>
          <span className="morning-symbol">{item.exchange}:{item.symbol}</span>
          <span className="morning-company">{item.company_name}</span>
        </div>
        <span className={`chip ${direction}`}>
          {item.direction === 'up' ? 'LIKELY UP' : 'LIKELY DOWN'}
        </span>
      </div>
      <div className="morning-metrics">
        <ImpactChip impact={item.impact} />
        <span>{item.brokerage_count} brokerage</span>
        <span>{item.news_count} news</span>
      </div>
      {summary && <p className="morning-summary">{summary.text}</p>}
      {points.length > 0 && (
        <ul className="morning-points">
          {points.map((point, index) => <li key={`${item.id}-p${index}`}>{point.text}</li>)}
        </ul>
      )}
      {sources.length > 0 && (
        <>
          <h4 className="morning-sources-title">Sources</h4>
          <ul className="morning-reasons">
            {sources.map((reason, index) => (
              <li key={`${item.id}-${index}`}>
                {reason.url ? (
                  <a href={reason.url} target="_blank" rel="noreferrer">{reason.text}</a>
                ) : reason.text}
              </li>
            ))}
          </ul>
        </>
      )}
    </article>
  )
}

export default function MorningPanel({ run, loading, busy, market, onBuild }: Props) {
  const items = run?.items || []
  const up = items.filter((item) => item.direction === 'up')
  const down = items.filter((item) => item.direction === 'down')

  return (
    <section className="panel morning-panel">
      <div className="panel-head">
        <div>
          <h2>Morning brief</h2>
          <p className="muted">
            Stocks the AI expects to move today, with the brokerage calls and news behind each pick.
          </p>
        </div>
        <div className="feed-controls">
          <button className="btn" onClick={onBuild} disabled={busy}>
            {busy ? 'Building…' : '↻ Build today’s list'}
          </button>
        </div>
      </div>

      {loading ? (
        <div className="empty">Loading the morning list…</div>
      ) : !run || !run.available || items.length === 0 ? (
        <div className="empty">
          <div className="empty-icon">☀</div>
          <h3>No list for {run?.run_date || 'today'} yet</h3>
          <p>
            {run?.note || 'The list is built automatically at 07:30 IST on weekdays.'}
          </p>
          <button className="btn btn-primary" onClick={onBuild} disabled={busy}>
            {busy ? 'Building…' : 'Build now'}
          </button>
        </div>
      ) : (
        <>
          <p className="morning-meta">
            {run.run_date} · {run.market} · as of {formatDate(run.created_at || null)}
            {run.method ? ` · ${run.method}` : ''}
          </p>
          {run.note && <p className="morning-note">{run.note}</p>}
          <div className="morning-columns">
            <div>
              <h3 className="morning-col-title good-text">Likely up</h3>
              {up.length === 0
                ? <p className="muted">No upward candidates today.</p>
                : up.map((item) => <ItemCard key={item.id} item={item} />)}
            </div>
            <div>
              <h3 className="morning-col-title bad-text">Likely down</h3>
              {down.length === 0
                ? <p className="muted">No downward candidates today.</p>
                : down.map((item) => <ItemCard key={item.id} item={item} />)}
            </div>
          </div>
          <p className="footnote">
            Picked by AI from brokerage research calls (Brokerage tab, India) and AI-read news. Impact is the AI’s judgement, not a
            forecast or probability. Verify against the original reports. Market: {market}.
          </p>
        </>
      )}
    </section>
  )
}
