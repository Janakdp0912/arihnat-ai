import { useEffect, useState } from 'react'
import type {
  BrokerageAgentSummary, BrokerageReport, ReportContent,
} from '../../shared/types'
import { api, formatDate } from '../../shared/api'

interface Props {
  report: BrokerageReport | null
  onClose: () => void
}

function sentimentTone(sentiment: string): string {
  if (sentiment === 'Bullish') return 'good'
  if (sentiment === 'Bearish') return 'bad'
  return 'neutral'
}

export default function ReportDetailModal({ report, onClose }: Props) {
  const [content, setContent] = useState<ReportContent | null>(null)
  const [loading, setLoading] = useState(false)

  const [agentBrief, setAgentBrief] = useState<BrokerageAgentSummary | null>(null)
  const [agentLoading, setAgentLoading] = useState(false)
  const [agentError, setAgentError] = useState('')

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  useEffect(() => {
    if (!report) return
    let active = true
    setLoading(true)
    setContent(null)
    api.reportContent(report.id)
      .then((value) => { if (active) setContent(value) })
      .catch((error) => {
        if (active) {
          setContent({
            report_id: report.id, title: report.title, url: report.url,
            broker: report.broker, market: report.market,
            published_at: report.published_at, priority: report.priority,
            summary: report.summary, content: '', chars: 0, truncated: false,
            fetched_at: '', error: (error as Error).message || 'Could not load the report.',
          })
        }
      })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [report])

  useEffect(() => {
    if (!report) return
    let active = true
    setAgentBrief(null)
    setAgentError('')
    api.reportAgentSummaryCached(report.id)
      .then((value) => {
        if (active && value.available) setAgentBrief(value)
      })
      .catch(() => { /* a cached brief is optional */ })
    return () => { active = false }
  }, [report])

  async function generateAgentBrief() {
    if (!report) return
    setAgentLoading(true)
    setAgentError('')
    try {
      const value = await api.reportAgentSummary(report.id, Boolean(agentBrief?.available))
      setAgentBrief(value)
    } catch (error) {
      setAgentError((error as Error).message)
    } finally {
      setAgentLoading(false)
    }
  }

  if (!report) {
    return (
      <div className="modal-backdrop" onClick={onClose}>
        <div className="modal"><div className="empty">Loading report…</div></div>
      </div>
    )
  }

  const paragraphs = (content?.content || '')
    .split(/\n{2,}/)
    .map((part) => part.trim())
    .filter(Boolean)

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal report-modal" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true">
        <button className="drawer-close" onClick={onClose} aria-label="Close">×</button>
        <div className="modal-head">
          <span className="eyebrow">BROKERAGE REPORT · {report.market}</span>
          <div className="news-meta">
            <span className="news-source">{report.broker}</span>
            <span>{formatDate(report.published_at, report.market)}</span>
            {report.priority === 1 && <span className="chip good">PRIORITY 1</span>}
          </div>
          <h2>{report.title}</h2>
        </div>

        <div className="report-facts">
          <div><span>Broker</span><strong>{report.broker}</strong></div>
          <div><span>Market</span><strong>{report.market}</strong></div>
          <div><span>Published</span><strong>{formatDate(report.published_at, report.market)}</strong></div>
          <div><span>Priority</span><strong>{report.priority === 1 ? 'Preferred' : report.priority}</strong></div>
        </div>

        <section className="agent-brief">
          <div className="section-title">
            <h3>Agent summary</h3>
            <button
              type="button"
              className="btn btn-small"
              onClick={generateAgentBrief}
              disabled={agentLoading}
              title="Read the source and rewrite this report in plain English"
            >
              {agentLoading
                ? 'Reading the report…'
                : agentBrief?.available ? '↻ Regenerate' : '⌁ Summarise with agent'}
            </button>
          </div>
          {agentError && <p className="notice">{agentError}</p>}
          {!agentBrief && !agentLoading && !agentError && (
            <p className="muted">
              The brokerage agent reads the source page, related coverage and extracted
              rating calls, then rewrites the report for you.
            </p>
          )}
          {agentLoading && <p className="muted">The agent is reading the report and its sources…</p>}
          {agentBrief?.available && (
            <>
              <div className="agent-brief-meta">
                <span className={`chip ${sentimentTone(agentBrief.sentiment || 'Neutral')}`}>
                  {agentBrief.sentiment || 'Neutral'}
                </span>
                {agentBrief.rating && <span className="ticker-tag neutral">{agentBrief.rating}</span>}
                {(agentBrief.tickers || []).map((ticker) => (
                  <span className="ticker-tag neutral" key={ticker}>{ticker}</span>
                ))}
              </div>
              <p className="agent-brief-summary">{agentBrief.summary}</p>
              {agentBrief.relevance && (
                <p className="agent-brief-relevance">
                  <strong>Why it matters:</strong> {agentBrief.relevance}
                </p>
              )}
              {(agentBrief.key_points || []).length > 0 && (
                <ul className="agent-brief-points">
                  {agentBrief.key_points!.map((point, index) => <li key={index}>{point}</li>)}
                </ul>
              )}
              {agentBrief.source_note && (
                <p className="muted">{agentBrief.source_note}</p>
              )}
              <p className="muted">
                Model: {agentBrief.model_used || '—'}
                {agentBrief.fallback_used ? ' · Gemini 4 Hydrogen was unavailable, fallback used' : ''}
                {agentBrief.created_at ? ` · ${formatDate(agentBrief.created_at)}` : ''}
              </p>
            </>
          )}
        </section>

        <section className="reason-block">
          <h3>Public summary</h3>
          <p>{report.summary || 'No public summary was available for this note.'}</p>
        </section>

        <section className="report-content">
          <h3>Relevant content from the report</h3>
          {loading && <p className="muted">Reading the public source page…</p>}
          {!loading && content?.error && (
            <p className="notice">{content.error}</p>
          )}
          {!loading && !content?.error && paragraphs.length > 0 && (
            <>
              {paragraphs.map((paragraph, index) => (
                <p key={index}>{paragraph}</p>
              ))}
              {content?.truncated && (
                <p className="muted">Showing the first part of a longer page.</p>
              )}
              {content?.fetched_at && (
                <p className="muted">Extracted {formatDate(content.fetched_at)}.</p>
              )}
            </>
          )}
          {!loading && !content?.error && paragraphs.length === 0 && (
            <p className="muted">No readable text was found on the source page.</p>
          )}
        </section>

        <div className="notice">
          Full sell-side research is licensed. This view shows the public headline,
          summary and readable public page text only; verify against the original report.
        </div>
        <div className="modal-footer">
          <span className="muted">{report.broker}</span>
          <div className="report-links">
            <a className="btn btn-small" href={report.url} target="_blank" rel="noreferrer">Open source ↗</a>
            {report.website && <a className="btn btn-small" href={report.website} target="_blank" rel="noreferrer">Official site ↗</a>}
          </div>
        </div>
      </div>
    </div>
  )
}
