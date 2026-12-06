import { useEffect, useRef, useState } from 'react'
import ModalPortal from '../../shared/ModalPortal'
import { Bar, BarChart, CartesianGrid, Cell, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api } from '../../shared/api'
import type { ResearchCall, ResearchCompany, ResearchPoint } from '../../shared/types'
import { AnalystZone, OutlookChip, RatingTag, SourceBadge, inr, pct, shortDate, tone } from './format'

interface Props {
  symbol: string
  onClose: () => void
  onOpenReport: (reportId: number) => void
}

const CONSENSUS: Record<string, string> = {
  agree: 'Brokers broadly agree',
  mixed: 'Brokers are mixed',
  conflict: 'Brokers disagree',
}

const BAR_COLOR: Record<string, string> = { buy: '#16a34a', hold: '#d97706', sell: '#dc2626' }

// Everything brokers say about one company: each broker's call, target
// comparison, and a consolidated AI read that cites the calls it used.
export default function ResearchCompanyModal({ symbol, onClose, onOpenReport }: Props) {
  const [company, setCompany] = useState<ResearchCompany | null>(null)
  const [error, setError] = useState('')
  const closeButton = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    let active = true
    setCompany(null)
    setError('')
    api.researchCompany(symbol)
      .then((value) => { if (active) setCompany(value) })
      .catch((err) => { if (active) setError((err as Error).message) })
    return () => { active = false }
  }, [symbol])

  useEffect(() => {
    closeButton.current?.focus()
    const previous = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    function onKey(e: KeyboardEvent) { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => {
      document.body.style.overflow = previous
      window.removeEventListener('keydown', onKey)
    }
  }, [onClose])

  const research = company?.calls.filter((c) => c.call_type === 'research') ?? []
  const technical = company?.calls.filter((c) => c.call_type === 'technical') ?? []
  const byId = new Map((company?.calls ?? []).map((c) => [c.id, c]))
  const chart = research
    .filter((c) => c.target_price)
    .map((c) => ({ broker: c.broker, target: c.target_price, rating: c.rating }))

  function cites(point: ResearchPoint) {
    return point.calls.map((id) => {
      const call = byId.get(id)
      return (
        <button key={id} type="button" className="rr-cite" onClick={() => call && onOpenReport(call.report_id)}>
          {call?.broker ?? `call ${id}`}
        </button>
      )
    })
  }

  return (
    <ModalPortal>
    <div className="modal-backdrop news-modal-backdrop" onClick={onClose}>
      <div className="modal rr-modal" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true" aria-label="Company analysis">
        <div className="news-detail-toolbar">
          <span>ARIHANT DESK / COMPANY ANALYSIS</span>
          <button ref={closeButton} type="button" className="news-detail-close" onClick={onClose} aria-label="Close">
            <span>Close</span><span aria-hidden="true">×</span>
          </button>
        </div>
        {error ? (
          <div className="notice" role="alert">Could not load this company: {error}</div>
        ) : !company ? (
          <div className="empty">Loading broker views…</div>
        ) : (
          <>
            <div className="modal-head rr-company-head">
              <div>
                <span className="eyebrow">{company.exchange}:{company.symbol}</span>
                <h2>{company.company}</h2>
                <span className="muted">
                  {research.length} research call{research.length === 1 ? '' : 's'}
                  {technical.length ? ` · ${technical.length} short-term trade call${technical.length === 1 ? '' : 's'}` : ''}
                  {' '}in the last 90 days
                </span>
              </div>
            </div>

            <div className="rr-company-grid">
              <section className="rr-panel">
                <h4>1 · Market price <span className="muted">(delayed, Yahoo Finance)</span></h4>
                <strong className="rr-big">{inr(company.market.price)}</strong>
                <span className={tone(company.market.change_percent)}>
                  {company.market.change !== null ? `${company.market.change > 0 ? '+' : ''}${company.market.change.toFixed(2)} ` : ''}
                  ({pct(company.market.change_percent)}) today
                </span>
              </section>
              <section className="rr-panel">
                <h4>2 · What the analysts say</h4>
                <div className="rr-split">
                  <span className="rr-rating rr-rating-buy">Buy {company.counts.buy}</span>
                  <span className="rr-rating rr-rating-hold">Hold {company.counts.hold}</span>
                  <span className="rr-rating rr-rating-sell">Sell {company.counts.sell}</span>
                  {company.counts.unrated > 0 && <span className="rr-rating rr-rating-none">Unrated {company.counts.unrated}</span>}
                </div>
                <p>
                  Average target <strong>{inr(company.avg_target)}</strong>
                  {company.market.upside_percent !== null && (
                    <span className={tone(company.market.upside_percent)}> ({pct(company.market.upside_percent)} vs price)</span>
                  )}
                </p>
                <p className="muted">
                  Range {inr(company.low_target)} – {inr(company.high_target)} from {company.targets} target{company.targets === 1 ? '' : 's'}
                </p>
              </section>
              <section className="rr-panel">
                <h4>3 · AI read across brokers</h4>
                {company.view ? (
                  <>
                    <OutlookChip outlook={company.view.outlook} label="Overall" />
                    <p className="muted">{CONSENSUS[company.view.consensus] ?? ''}</p>
                  </>
                ) : (
                  <p className="muted">Written once two or more brokers cover this stock.</p>
                )}
              </section>
            </div>

            {chart.length > 0 && (
              <section className="chart-block">
                <div className="section-title">
                  <h3>Target price comparison</h3>
                  <span className="muted">Bars: broker targets · dashed: current price · dotted: average target</span>
                </div>
                <ResponsiveContainer width="100%" height={Math.max(120, chart.length * 42 + 40)}>
                  <BarChart data={chart} layout="vertical" margin={{ top: 8, right: 24, left: 8, bottom: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--grid)" />
                    <XAxis type="number" domain={['auto', 'auto']} tick={{ fontSize: 10, fill: 'var(--muted)' }} />
                    <YAxis type="category" dataKey="broker" width={150} tick={{ fontSize: 11, fill: 'var(--text)' }} />
                    <Tooltip formatter={(value) => [inr(Number(value)), 'Target']} contentStyle={{ background: 'var(--panel)', border: '1px solid var(--line)', borderRadius: 8, fontSize: 12 }} />
                    <Bar dataKey="target" radius={[0, 4, 4, 0]}>
                      {chart.map((row) => <Cell key={row.broker} fill={BAR_COLOR[row.rating] ?? '#64748b'} />)}
                    </Bar>
                    {company.market.price && <ReferenceLine x={company.market.price} stroke="var(--text)" strokeDasharray="6 4" />}
                    {company.avg_target && <ReferenceLine x={company.avg_target} stroke="#2563eb" strokeDasharray="2 3" />}
                  </BarChart>
                </ResponsiveContainer>
              </section>
            )}

            {company.view && (
              <section className="rr-ai-view">
                <div className="section-title">
                  <h3>Consolidated AI analysis</h3>
                  <span className="muted">
                    {company.view.up_to_date ? '' : 'Newer calls arrived; updates on the next run · '}
                    {shortDate(company.view.generated_at)}
                  </span>
                </div>
                <p>{company.view.summary}</p>
                <div className="rr-factors">
                  <div>
                    <h4>Positives across reports</h4>
                    <ul>{company.view.positives.map((p) => <li key={p.text}>{p.text} {cites(p)}</li>)}</ul>
                  </div>
                  <div>
                    <h4>Negatives across reports</h4>
                    <ul>{company.view.negatives.map((p) => <li key={p.text}>{p.text} {cites(p)}</li>)}</ul>
                  </div>
                </div>
              </section>
            )}

            <section>
              <h3 className="rr-section-title">Broker calls</h3>
              <CallList calls={research} onOpenReport={onOpenReport} />
              {technical.length > 0 && (
                <>
                  <h3 className="rr-section-title">Short-term technical trades <span className="muted">(not in target averages)</span></h3>
                  <CallList calls={technical} onOpenReport={onOpenReport} />
                </>
              )}
              {company.history.length > 0 && (
                <details className="rr-evidence">
                  <summary>Earlier and superseded calls ({company.history.length})</summary>
                  <CallList calls={company.history} onOpenReport={onOpenReport} />
                </details>
              )}
            </section>

            <p className="browse-preference-note">{company.disclaimer}</p>
          </>
        )}
      </div>
    </div>
    </ModalPortal>
  )
}

function CallList({ calls, onOpenReport }: { calls: ResearchCall[]; onOpenReport: (id: number) => void }) {
  if (!calls.length) return <p className="muted">None.</p>
  return (
    <ul className="rr-call-list">
      {calls.map((call) => (
        <li key={call.id}>
          <button type="button" onClick={() => onOpenReport(call.report_id)}>
            <div className="rr-call-row">
              <strong>{call.broker}</strong>
              <span className="muted">{shortDate(call.published_at)}</span>
              <SourceBadge call={call} />
              <RatingTag rating={call.rating} raw={call.rating_raw} />
              <OutlookChip outlook={call.outlook} />
            </div>
            <AnalystZone call={call} />
            {call.summary.length > 0 && (
              <ol className="rr-summary">{call.summary.map((line) => <li key={line}>{line}</li>)}</ol>
            )}
          </button>
        </li>
      ))}
    </ul>
  )
}
