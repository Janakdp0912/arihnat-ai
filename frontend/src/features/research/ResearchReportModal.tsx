import { useEffect, useRef, useState } from 'react'
import ModalPortal from '../../shared/ModalPortal'
import { api } from '../../shared/api'
import type { ResearchReportDetail } from '../../shared/types'
import { AnalystZone, MarketZone, OutlookChip, SourceBadge, inr, shortDate } from './format'

interface Props {
  reportId: number
  onClose: () => void
  onOpenCompany: (symbol: string) => void
}

const FIELD_LABEL: Record<string, string> = {
  rating: 'Rating',
  target_price: 'Target price',
  price_in_report: 'Price in report',
}

// One brokerage report: its PDF, and every company call extracted from it
// with the exact text each number came from.
export default function ResearchReportModal({ reportId, onClose, onOpenCompany }: Props) {
  const [report, setReport] = useState<ResearchReportDetail | null>(null)
  const [error, setError] = useState('')
  const closeButton = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    let active = true
    setReport(null)
    setError('')
    api.researchReport(reportId)
      .then((value) => { if (active) setReport(value) })
      .catch((err) => { if (active) setError((err as Error).message) })
    return () => { active = false }
  }, [reportId])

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

  return (
    <ModalPortal>
    <div className="modal-backdrop news-modal-backdrop" onClick={onClose}>
      <div className="modal rr-modal" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true" aria-label="Brokerage report">
        <div className="news-detail-toolbar">
          <span>ARIHANT DESK / BROKERAGE REPORT</span>
          <button ref={closeButton} type="button" className="news-detail-close" onClick={onClose} aria-label="Close report">
            <span>Close</span><span aria-hidden="true">×</span>
          </button>
        </div>
        {error ? (
          <div className="notice" role="alert">Could not load this report: {error}</div>
        ) : !report ? (
          <div className="empty">Loading report…</div>
        ) : (
          <>
            <div className="modal-head">
              <span className="eyebrow">
                {report.broker.toUpperCase()} · {shortDate(report.published_at)}
                {report.report_type ? ` · ${report.report_type.toUpperCase()} REPORT` : ''}
              </span>
              <h2>{report.title || 'Untitled report'}</h2>
              <div className="rr-actions">
                <SourceBadge call={{ kind: report.kind, has_pdf: report.has_pdf }} />
                {report.has_pdf ? (
                  <>
                    <a className="btn btn-small btn-primary" href={`/api/research/reports/${report.id}/pdf`} target="_blank" rel="noreferrer">
                      Open PDF
                    </a>
                    <a className="btn btn-small" href={`/api/research/reports/${report.id}/pdf?download=true`}>
                      Download PDF
                    </a>
                  </>
                ) : (
                  <span className="muted">The broker’s full report is not public. This call comes from news coverage.</span>
                )}
                <a className="btn btn-small btn-ghost" href={report.source_url} target="_blank" rel="noreferrer">
                  Original source ↗
                </a>
                {report.page_count > 0 && <span className="muted">{report.page_count} pages</span>}
              </div>
            </div>

            {report.calls.length === 0 ? (
              <div className="notice">{report.status_note || 'No company-specific calls found in this report.'}</div>
            ) : report.status_note ? (
              <p className="muted">{report.status_note}</p>
            ) : null}

            {report.calls.map((call) => (
              <section key={call.id} className="rr-call-detail">
                <div className="rr-call-head">
                  <div>
                    <h3>{call.company}</h3>
                    <span className="muted">
                      {call.symbol === 'UNKNOWN' ? 'Listed ticker not confirmed' : `${call.exchange}:${call.symbol}`}
                      {call.call_type === 'technical' && ' · Short-term technical trade'}
                    </span>
                  </div>
                  {call.symbol !== 'UNKNOWN' && (
                    <button type="button" className="btn btn-small btn-ghost" onClick={() => onOpenCompany(call.symbol)}>
                      All broker views →
                    </button>
                  )}
                </div>
                <div className="rr-zones">
                  <MarketZone market={call.market} />
                  <AnalystZone call={call} />
                  <div className="rr-zone rr-zone-ai">
                    <span className="rr-zone-label">AI read</span>
                    <OutlookChip outlook={call.outlook} label="Outlook" />
                  </div>
                </div>
                {call.summary.length > 0 && (
                  <ol className="rr-summary">{call.summary.map((line) => <li key={line}>{line}</li>)}</ol>
                )}
                <div className="rr-factors">
                  {call.positives.length > 0 && (
                    <div><h4>Positives in the report</h4><ul>{call.positives.map((p) => <li key={p}>{p}</li>)}</ul></div>
                  )}
                  {call.negatives.length > 0 && (
                    <div><h4>Risks in the report</h4><ul>{call.negatives.map((p) => <li key={p}>{p}</li>)}</ul></div>
                  )}
                </div>
                {call.evidence.length > 0 && (
                  <details className="rr-evidence">
                    <summary>Where these numbers come from</summary>
                    <ul>
                      {call.evidence.map((e) => (
                        <li key={e.field}>
                          <strong>{FIELD_LABEL[e.field] ?? e.field}</strong>
                          {e.page > 0 && <span className="muted"> · page {e.page}</span>}
                          <q>{e.quote}</q>
                        </li>
                      ))}
                    </ul>
                    {call.price_in_report !== null && (
                      <p className="muted">Price stated in the report: {inr(call.price_in_report)}.</p>
                    )}
                  </details>
                )}
              </section>
            ))}

            <p className="browse-preference-note">
              {report.disclaimer}
              {report.model ? ` Read by ${report.model}.` : ''}
            </p>
          </>
        )}
      </div>
    </div>
    </ModalPortal>
  )
}
