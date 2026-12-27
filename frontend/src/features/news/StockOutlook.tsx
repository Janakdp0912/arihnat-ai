import { useCallback, useEffect, useState } from 'react'
import { formatDate } from '../../shared/api'
import ImpactChip from '../../shared/ImpactChip'
import type { StockOutlook as Outlook } from '../../shared/types'

const CALL_LABEL: Record<Outlook['outlook'], string> = {
  likely_up: 'Likely higher',
  likely_down: 'Likely lower',
  unclear: 'No clear direction',
}

const CALL_CLASS: Record<Outlook['outlook'], string> = {
  likely_up: 'outlook-up',
  likely_down: 'outlook-down',
  unclear: 'outlook-unclear',
}

interface Props {
  /** Fetch the outlook; `refresh` skips the 30-minute server cache. */
  load: (refresh: boolean) => Promise<Outlook>
  /** Changes when a different stock or story is shown, to reload. */
  loadKey: string
  /** Hide the company name in the heading (the page already shows it). */
  compactTitle?: boolean
}

function money(price: number, exchange: string): string {
  const symbol = exchange === 'NSE' || exchange === 'BSE' ? '₹' : ['NASDAQ', 'NYSE', 'AMEX'].includes(exchange) ? '$' : ''
  return `${symbol}${price.toLocaleString(undefined, { maximumFractionDigits: 2 })}`
}

// AI call on where a stock is more likely to head next, built from a fresh
// news search plus stored stories. Every reason cites numbered sources, and
// price levels come from market data, never from the AI.
export default function StockOutlook({ load: fetchOutlook, loadKey, compactTitle }: Props) {
  const anchor = loadKey.replace(/[^a-zA-Z0-9]/g, '-')
  const [data, setData] = useState<Outlook | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const load = useCallback(async (refresh: boolean) => {
    setLoading(true)
    setError('')
    try {
      setData(await fetchOutlook(refresh))
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setLoading(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loadKey])

  useEffect(() => {
    void load(false)
  }, [load])

  const ok = data?.status === 'ok'

  return (
    <section className="outlook-block" aria-busy={loading}>
      <div className="section-title">
        <h3>
          AI outlook{data?.company && !compactTitle ? ` · ${data.company}` : ''}
          {data?.symbol && <span className="muted"> {data.exchange}:{data.symbol}</span>}
        </h3>
        <div className="reason-actions">
          {data?.generated_at && !loading && (
            <span className="muted" title={data.cached ? 'Reused from the last 30 minutes' : ''}>
              {data.cached ? 'Cached · ' : ''}{formatDate(data.generated_at)}
            </span>
          )}
          <button className="btn btn-small" onClick={() => void load(true)} disabled={loading}>
            {loading ? 'Reading news…' : 'Refresh'}
          </button>
        </div>
      </div>

      {loading && !data && (
        <p className="muted">Searching the latest news about this stock and reading it… this can take up to 30 seconds.</p>
      )}
      {error && <div className="notice" role="alert">{error}</div>}

      {data && !ok && <p className="muted">{data.note}</p>}

      {data && ok && (
        <>
          <div className="outlook-call">
            <span className={`outlook-chip ${CALL_CLASS[data.outlook]}`}>{CALL_LABEL[data.outlook]}</span>
            <span className="muted">AI confidence: {data.confidence}</span>
          </div>
          {data.summary && <p>{data.summary}</p>}

          {data.reasons.length > 0 && (
            <>
              <h4 className="outlook-sub">Why</h4>
              <ul className="outlook-reasons">
                {data.reasons.map((reason) => (
                  <li key={reason.text}>
                    {reason.text}{' '}
                    {reason.sources.map((n) => (
                      <a key={n} className="assistant-ref" href={`#outlook-src-${anchor}-${n}`}>[{n}]</a>
                    ))}
                  </li>
                ))}
              </ul>
            </>
          )}
          {data.price_view.watch.length > 0 && (
            <>
              <h4 className="outlook-sub">Price levels to watch</h4>
              {data.price_view.text && <p className="outlook-view">{data.price_view.text}</p>}
              <ul className="outlook-levels">
                {data.price_view.watch.map((level) => (
                  <li key={level.key}>
                    <span className="outlook-level-price">{money(level.price, data.exchange)}</span>
                    <span className="outlook-level-label">{level.label}</span>
                    <span className="outlook-level-why">{level.why}</span>
                  </li>
                ))}
              </ul>
            </>
          )}
          {data.risk && (
            <p className="outlook-risk"><strong>What could make this wrong:</strong> {data.risk}</p>
          )}
        </>
      )}

      {data && data.sources.length > 0 && (
        <>
          <h4 className="outlook-sub">
            Sources ({data.sources.length} stories, last 7 days
            {data.fresh_stories > 0 ? `, ${data.fresh_stories} new from this search` : ''})
          </h4>
          <ol className="outlook-sources">
            {data.sources.map((s) => (
              <li key={s.n} id={`outlook-src-${anchor}-${s.n}`} className={s.cited ? 'cited' : ''}>
                <span className="assistant-ref">[{s.n}]</span>
                <a href={s.url} target="_blank" rel="noreferrer">{s.title}</a>
                <span className="assistant-story-meta">
                  {s.source_name} · {formatDate(s.published_at)}
                  {s.sentiment && ` · ${s.sentiment}`}
                </span>
                {s.impact && <ImpactChip impact={s.impact} compact />}
              </li>
            ))}
          </ol>
        </>
      )}

      <p className="browse-preference-note">
        AI judgement from public news headlines and summaries{data?.model ? ` (${data.model})` : ''}, plus
        Angel One daily closes (NSE/BSE). Price levels are real past prices the AI chose to highlight, not
        targets. Not a forecast or investment advice.
      </p>
    </section>
  )
}
