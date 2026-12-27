import { useEffect, useState } from 'react'
import { api } from '../../shared/api'
import type { AnalysisStock, OpeningRange } from '../../shared/types'

function money(value: number, currency: string): string {
  const sign = currency === 'INR' ? '₹' : currency === 'USD' ? '$' : ''
  return `${sign}${value.toLocaleString(undefined, { maximumFractionDigits: 2 })}`
}

const POSITION: Record<string, string> = {
  above: 'Last price is above the opening range',
  inside: 'Last price is inside the opening range',
  below: 'Last price is below the opening range',
}

// The first-15-minute high and low of the latest session, and how one fixed
// rule did over the past sessions. Plain numbers from Angel One 5-minute bars:
// past statistics, not a prediction or advice.
export default function OpeningRangeCard({ stock }: { stock: AnalysisStock }) {
  const [data, setData] = useState<OpeningRange | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    api.stockOpeningRange(stock)
      .then((result) => { if (!cancelled) setData(result) })
      .catch(() => { if (!cancelled) setData(null) })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [stock.symbol, stock.exchange])

  const latest = data?.latest
  const past = data?.past
  const share = (n: number) => (past && past.triggered ? Math.round((n / past.triggered) * 100) : 0)

  return (
    <section className="or-card" aria-label="Opening range">
      <div className="section-title">
        <h3>Opening range</h3>
        {latest && <span className="muted">{latest.date}{latest.partial ? ' · session in progress' : ''}</span>}
      </div>
      {loading ? (
        <div className="empty">Loading intraday prices…</div>
      ) : !data?.available || !latest || !past ? (
        <div className="notice">{data?.note || 'Intraday prices are unavailable for this stock.'}</div>
      ) : (
        <>
          <div className="or-grid">
            <div><span className="muted">High</span><strong>{money(latest.high, data.currency)}</strong></div>
            <div><span className="muted">Low</span><strong>{money(latest.low, data.currency)}</strong></div>
            <div><span className="muted">Range</span><strong>{money(latest.range, data.currency)}</strong></div>
            <div><span className="muted">Middle</span><strong>{money(latest.middle, data.currency)}</strong></div>
            <div><span className="muted">Day high / low</span>
              <strong>{money(latest.day_high, data.currency)} / {money(latest.day_low, data.currency)}</strong>
            </div>
          </div>
          <p className="muted or-line">
            First 15 minutes ({latest.window}). {POSITION[latest.position]} (
            {money(latest.last_price, data.currency)}).
          </p>

          <h4 className="or-sub">How often it worked in the past</h4>
          <p className="muted or-line">{data.rule}</p>
          {past.triggered > 0 ? (
            <>
              <div className="or-bar" role="img"
                aria-label={`${past.target_first} reached the target first, ${past.stop_first} fell back first, ${past.neither} neither`}>
                <span className="or-target" style={{ width: `${share(past.target_first)}%` }} />
                <span className="or-stop" style={{ width: `${share(past.stop_first)}%` }} />
                <span className="or-neither" style={{ width: `${share(past.neither)}%` }} />
              </div>
              <div className="or-legend">
                <span><i className="or-target" /> Target first {past.target_first} ({share(past.target_first)}%)</span>
                <span><i className="or-stop" /> Fell back first {past.stop_first} ({share(past.stop_first)}%)</span>
                <span><i className="or-neither" /> Neither by the close {past.neither} ({share(past.neither)}%)</span>
              </div>
            </>
          ) : null}
          <p className="or-verdict">
            {past.triggered} of the last {past.sessions} sessions had a close above the range. {past.verdict}
          </p>
          <p className="muted or-note">{data.note}</p>
        </>
      )}
    </section>
  )
}
