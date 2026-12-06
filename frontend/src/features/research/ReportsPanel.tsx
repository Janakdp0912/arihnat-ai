import { useCallback, useEffect, useState } from 'react'
import { api, formatDate } from '../../shared/api'
import { usePersistentState } from '../../shared/usePersistentState'
import { useSessionState } from '../../shared/useSessionState'
import type {
  RatingChange, RatingChanges, ResearchCall, ResearchCompanyRow, ResearchLatest, ResearchStatus,
} from '../../shared/types'
import ResearchCompanyModal from './ResearchCompanyModal'
import ResearchReportModal from './ResearchReportModal'
import { AnalystZone, MarketZone, OutlookChip, SourceBadge, inr, pct, shortDate, tone } from './format'

type View = 'latest' | 'changes' | 'companies'
const PAGE = 24

interface Filters {
  q: string
  broker: string
  outlook: string
  rating: string
  kind: string
  days: number
}

const EMPTY: Filters = { q: '', broker: '', outlook: '', rating: '', kind: '', days: 30 }

// Brokerage research reports: found and read daily by the research agent.
export default function ReportsPanel() {
  const [view, setView] = usePersistentState<View>('ari-reports-view', 'latest', ['latest', 'changes', 'companies'])
  const [status, setStatus] = useState<ResearchStatus | null>(null)
  const [runNote, setRunNote] = useState('')
  const [reportId, setReportId] = useSessionState<number | null>('ari-reports-open-report', null)
  const [companySymbol, setCompanySymbol] = useSessionState<string | null>('ari-reports-open-company', null)

  const loadStatus = useCallback(() => {
    api.researchStatus().then(setStatus).catch(() => { /* status strip is optional */ })
  }, [])

  useEffect(() => { loadStatus() }, [loadStatus])

  // While a run is in progress, refresh the status every 3 seconds (stage and counts).
  useEffect(() => {
    if (!status?.running) return
    const timer = window.setInterval(loadStatus, 3000)
    return () => window.clearInterval(timer)
  }, [status?.running, loadStatus])

  async function runNow(search: 'auto' | 'always' = 'auto') {
    try {
      const result = await api.researchRun(search)
      setRunNote(result.note)
      loadStatus()
    } catch (error) {
      setRunNote((error as Error).message)
    }
  }

  const lastRun = status?.runs[0]
  // Data reloads when a run finishes.
  // New reports and calls also appear while the run is still going.
  const dataKey = `${status?.last_success_at ?? ''}:${status?.counts.calls ?? 0}:${status?.counts.pdf_reports ?? 0}`

  return (
    <section className="panel reports-panel">
      <div className="panel-head">
        <div>
          <h2>Brokerage research reports</h2>
          <p className="muted">
            Indian brokers’ research, found and read daily. Each call shows the market price, the analyst’s
            view and the AI’s read separately.
          </p>
        </div>
        <div className="segmented" role="group" aria-label="Reports view">
          <button type="button" className={view === 'latest' ? 'active' : ''} onClick={() => setView('latest')}>
            Latest reports
          </button>
          <button type="button" className={view === 'changes' ? 'active' : ''} onClick={() => setView('changes')}>
            New buys &amp; downgrades
          </button>
          <button type="button" className={view === 'companies' ? 'active' : ''} onClick={() => setView('companies')}>
            Company analysis
          </button>
        </div>
      </div>

      <div className="rr-status">
        <span>
          {status?.running ? (
            <strong className="rr-running">
              {status.progress?.stage || 'Agent running'}
              {status.progress && status.progress.total > 0 ? ` ${status.progress.done}/${status.progress.total}` : ''}…
            </strong>
          ) : 'Last successful run: '}
          {!status?.running && (status?.last_success_at ? formatDate(status.last_success_at) : 'never')}
        </span>
        {status && <span className="muted">{status.schedule}</span>}
        {status && (
          <span className="muted">
            {status.counts.pdf_reports} PDF reports read · {status.counts.calls} calls
            {status.counts.waiting > 0 ? ` · ${status.counts.waiting} waiting` : ''}
          </span>
        )}
        {lastRun && lastRun.status !== 'running' && lastRun.status !== 'ok' && (
          <span className={lastRun.status === 'failed' ? 'bad-text' : 'muted'}>
            Last run {lastRun.status}{lastRun.errors[0] ? `: ${lastRun.errors[0]}` : ''}
          </span>
        )}
        <button
          type="button"
          className="btn btn-small"
          onClick={() => void runNow('auto')}
          disabled={status?.running}
          title="Import new reports and read the ones waiting. Searches the broker sites only if that has not happened in the last 3 hours."
        >
          {status?.running ? 'Running…' : 'Run now'}
        </button>
        <button
          type="button"
          className="btn btn-ghost btn-small"
          onClick={() => void runNow('always')}
          disabled={status?.running}
          title="Search every broker site again (slower, uses web-search credits)"
        >
          Full search
        </button>
        {runNote && <span className="muted">{runNote}</span>}
        {status && <SourcesHealth status={status} />}
      </div>

      {view === 'latest'
        ? <LatestReports dataKey={dataKey} onOpen={setReportId} onOpenCompany={setCompanySymbol} />
        : view === 'changes'
        ? <RatingChangesView dataKey={dataKey} onOpen={setReportId} onOpenCompany={setCompanySymbol} />
        : <CompanyAnalysis dataKey={dataKey} onOpen={setCompanySymbol} />}

      {reportId !== null && (
        <ResearchReportModal
          reportId={reportId}
          onClose={() => setReportId(null)}
          onOpenCompany={(symbol) => { setReportId(null); setCompanySymbol(symbol) }}
        />
      )}
      {companySymbol !== null && (
        <ResearchCompanyModal
          symbol={companySymbol}
          onClose={() => setCompanySymbol(null)}
          onOpenReport={(id) => { setCompanySymbol(null); setReportId(id) }}
        />
      )}
    </section>
  )
}

function SourcesHealth({ status }: { status: ResearchStatus }) {
  const failing = status.sources.filter((s) => s.last_error)
  return (
    <details className="rr-sources">
      <summary>
        Sources ({status.sources.length}){failing.length ? ` · ${failing.length} with errors` : ''}
      </summary>
      <table>
        <thead><tr><th>Broker</th><th>Website</th><th>Reports found</th><th>Last found</th><th>Status</th></tr></thead>
        <tbody>
          {status.sources.map((s) => (
            <tr key={s.key}>
              <td>{s.name}</td>
              <td className="muted">{s.domain}</td>
              <td>{s.reports_found}</td>
              <td className="muted">{s.last_found_at ? shortDate(s.last_found_at) : '—'}</td>
              <td className={s.last_error ? 'bad-text' : 'muted'}>{s.last_error || (s.enabled ? 'OK' : 'Off')}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted">
        Only public PDFs on these sites are read, and only where the site’s robots.txt allows it.
        Calls by global banks (whose research is not public) come from news coverage.
      </p>
    </details>
  )
}

function LatestReports({ dataKey, onOpen, onOpenCompany }: {
  dataKey: string
  onOpen: (reportId: number) => void
  onOpenCompany: (symbol: string) => void
}) {
  const [filters, setFilters] = useSessionState<Filters>('ari-reports-filters', EMPTY)
  const [query, setQuery] = useSessionState('ari-reports-query', '')
  const [data, setData] = useState<ResearchLatest | null>(null)
  const [items, setItems] = useState<ResearchCall[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  // Typing in search waits a moment before filtering.
  useEffect(() => {
    const timer = window.setTimeout(() => setFilters((f) => ({ ...f, q: query.trim() })), 350)
    return () => window.clearTimeout(timer)
  }, [query])

  const load = useCallback(async (offset: number) => {
    setLoading(true)
    setError('')
    try {
      const result = await api.researchLatest({ ...filters, limit: PAGE, offset })
      setData(result)
      setItems((prev) => (offset === 0 ? result.items : [...prev, ...result.items]))
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setLoading(false)
    }
  }, [filters])

  useEffect(() => { void load(0) }, [load, dataKey])

  function set<K extends keyof Filters>(key: K, value: Filters[K]) {
    setFilters((f) => ({ ...f, [key]: value }))
  }

  return (
    <>
      <div className="rr-filters">
        <input
          className="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Company or ticker"
          aria-label="Filter by company"
        />
        <select value={filters.broker} onChange={(e) => set('broker', e.target.value)} aria-label="Broker">
          <option value="">All brokers</option>
          {data?.brokers.map((b) => <option key={b} value={b}>{b}</option>)}
        </select>
        <select value={filters.rating} onChange={(e) => set('rating', e.target.value)} aria-label="Broker rating">
          <option value="">Any rating</option>
          <option value="buy">Buy-type</option>
          <option value="hold">Hold-type</option>
          <option value="sell">Sell-type</option>
        </select>
        <select value={filters.outlook} onChange={(e) => set('outlook', e.target.value)} aria-label="AI outlook">
          <option value="">Any AI read</option>
          <option value="up">Bullish / UP</option>
          <option value="down">Bearish / DOWN</option>
          <option value="same">Neutral / SAME</option>
        </select>
        <select value={filters.kind} onChange={(e) => set('kind', e.target.value)} aria-label="Source">
          <option value="">PDFs and news</option>
          <option value="pdf">PDF reports only</option>
          <option value="news">Reported in news only</option>
        </select>
        <select value={filters.days} onChange={(e) => set('days', Number(e.target.value))} aria-label="Date range">
          <option value={7}>Last 7 days</option>
          <option value={30}>Last 30 days</option>
          <option value={90}>Last 90 days</option>
        </select>
        {data && <span className="muted">{data.total} calls</span>}
      </div>

      {error && <div className="notice" role="alert">{error}</div>}
      {!loading && items.length === 0 && !error && (
        <div className="empty">No reports match. Try a longer date range, or press Run now to look for new reports.</div>
      )}

      <div className="rr-cards">
        {items.map((call) => (
          <article key={call.id} className="rr-card">
            <button type="button" className="rr-card-open" onClick={() => onOpen(call.report_id)}>
              <div className="rr-card-head">
                <div>
                  <h3>{call.company}</h3>
                  <span className="muted">
                    {call.symbol === 'UNKNOWN' ? 'Ticker not confirmed' : `${call.exchange}:${call.symbol}`}
                  </span>
                </div>
                <SourceBadge call={call} />
              </div>
              <div className="rr-card-meta">
                <strong>{call.broker}</strong>
                <span className="muted">{shortDate(call.published_at)}</span>
                {call.call_type === 'technical' && <span className="rr-badge">Short-term trade</span>}
              </div>
              <div className="rr-zones">
                <MarketZone market={call.market} />
                <AnalystZone call={call} />
              </div>
              <OutlookChip outlook={call.outlook} />
              {call.summary.length > 0 && (
                <ol className="rr-summary">{call.summary.map((line) => <li key={line}>{line}</li>)}</ol>
              )}
            </button>
            <div className="rr-card-foot">
              {call.has_pdf && (
                <a href={`/api/research/reports/${call.report_id}/pdf`} target="_blank" rel="noreferrer">PDF ↗</a>
              )}
              {call.symbol !== 'UNKNOWN' && (
                <button type="button" className="rr-link" onClick={() => onOpenCompany(call.symbol)}>
                  All broker views →
                </button>
              )}
            </div>
          </article>
        ))}
      </div>

      {data && items.length < data.total && (
        <div className="rr-more">
          <button type="button" className="btn btn-small" onClick={() => void load(items.length)} disabled={loading}>
            {loading ? 'Loading…' : `Load more (${data.total - items.length} left)`}
          </button>
        </div>
      )}
      {data && <p className="browse-preference-note">{data.disclaimer}</p>}
    </>
  )
}

function CompanyAnalysis({ dataKey, onOpen }: { dataKey: string; onOpen: (symbol: string) => void }) {
  const [query, setQuery] = useSessionState('ari-companies-query', '')
  const [minReports, setMinReports] = useSessionState('ari-companies-min', 1)
  const [rows, setRows] = useState<ResearchCompanyRow[] | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true
    const timer = window.setTimeout(() => {
      api.researchCompanies(query.trim(), minReports)
        .then((result) => { if (active) { setRows(result.items); setError('') } })
        .catch((err) => { if (active) setError((err as Error).message) })
    }, 300)
    return () => { active = false; window.clearTimeout(timer) }
  }, [query, minReports, dataKey])

  return (
    <>
      <div className="rr-filters">
        <input
          className="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Company or ticker"
          aria-label="Filter companies"
        />
        <select value={minReports} onChange={(e) => setMinReports(Number(e.target.value))} aria-label="Minimum brokers">
          <option value={1}>Any coverage</option>
          <option value={2}>2+ brokers</option>
          <option value={3}>3+ brokers</option>
        </select>
        {rows && <span className="muted">{rows.length} companies · last 90 days</span>}
      </div>
      {error && <div className="notice" role="alert">{error}</div>}
      {rows === null ? (
        <div className="empty">Loading companies…</div>
      ) : rows.length === 0 ? (
        <div className="empty">No companies yet. Reports appear here after the agent reads them.</div>
      ) : (
        <div className="rr-table-wrap">
          <table className="rr-table">
            <thead>
              <tr>
                <th>Company</th>
                <th>Brokers</th>
                <th title="Broker ratings (research calls)">Buy / Hold / Sell</th>
                <th title="Delayed market price">Market price</th>
                <th title="Average of research targets">Avg target</th>
                <th title="Average target vs market price, calculated by Arihant Desk">Upside</th>
                <th>AI read</th>
                <th>Latest</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.symbol} onClick={() => onOpen(row.symbol)} tabIndex={0}
                  onKeyDown={(e) => { if (e.key === 'Enter') onOpen(row.symbol) }}>
                  <td>
                    <strong>{row.company}</strong>
                    <span className="muted"> {row.exchange}:{row.symbol}</span>
                  </td>
                  <td title={row.brokers.join(', ')}>{row.reports}</td>
                  <td><RatingSplit row={row} /></td>
                  <td>
                    {inr(row.market.price)}{' '}
                    <span className={tone(row.market.change_percent)}>{pct(row.market.change_percent)}</span>
                  </td>
                  <td>
                    {inr(row.avg_target)}
                    {row.targets > 1 && <span className="muted"> ({inr(row.low_target)}–{inr(row.high_target)})</span>}
                  </td>
                  <td className={tone(row.market.upside_percent)}>{pct(row.market.upside_percent)}</td>
                  <td>
                    {row.view_outlook
                      ? <OutlookChip outlook={row.view_outlook} label="Overall" />
                      : <OutlookChip outlook={majority(row)} />}
                  </td>
                  <td className="muted">{shortDate(row.latest_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}

function RatingSplit({ row }: { row: ResearchCompanyRow }) {
  const { buy, hold, sell } = row.counts
  const total = buy + hold + sell
  if (!total) return <span className="muted">No ratings</span>
  return (
    <div className="rr-splitbar" title={`${buy} buy · ${hold} hold · ${sell} sell`}>
      {buy > 0 && <span className="rr-seg-buy" style={{ flex: buy }}>{buy}</span>}
      {hold > 0 && <span className="rr-seg-hold" style={{ flex: hold }}>{hold}</span>}
      {sell > 0 && <span className="rr-seg-sell" style={{ flex: sell }}>{sell}</span>}
    </div>
  )
}

/** With one broker there is no consolidated view; show that call's AI read. */
function majority(row: ResearchCompanyRow) {
  const entries = Object.entries(row.ai_outlooks) as [keyof typeof row.ai_outlooks, number][]
  const best = entries.sort((a, b) => b[1] - a[1])[0]
  return best && best[1] > 0 ? best[0] : null
}

// Stocks brokers newly rate Buy, and the ones they cut to Sell.
function RatingChangesView({ dataKey, onOpen, onOpenCompany }: {
  dataKey: string
  onOpen: (reportId: number) => void
  onOpenCompany: (symbol: string) => void
}) {
  const [days, setDays] = useSessionState('ari-changes-days', 7)
  const [data, setData] = useState<RatingChanges | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let live = true
    setError('')
    api.researchRatingChanges(days)
      .then((value) => { if (live) setData(value) })
      .catch((err) => { if (live) setError((err as Error).message) })
    return () => { live = false }
  }, [days, dataKey])

  if (error) return <div className="notice" role="alert">Could not load rating changes: {error}</div>
  if (!data) return <div className="empty">Loading rating changes…</div>

  return (
    <div className="rr-changes">
      <div className="rr-filters">
        <select value={days} onChange={(e) => setDays(Number(e.target.value))} aria-label="Period">
          <option value={1}>Today</option>
          <option value={7}>Last 7 days</option>
          <option value={30}>Last 30 days</option>
        </select>
        <span className="muted">{data.method}</span>
      </div>
      <div className="rr-change-columns">
        <ChangeList title="New buys" tone="good-text" empty="No broker upgraded or initiated a stock at Buy in this period."
          rows={data.new_buys} onOpen={onOpen} onOpenCompany={onOpenCompany} />
        <ChangeList title="Downgrades to sell" tone="bad-text" empty="No broker cut a stock to Sell in this period."
          rows={data.downgrades_to_sell} onOpen={onOpen} onOpenCompany={onOpenCompany} />
      </div>
      {data.other_changes.length > 0 && (
        <details className="rr-sources">
          <summary>Other rating changes ({data.other_changes.length}), e.g. Buy to Hold</summary>
          <ChangeList title="" tone="" empty="" rows={data.other_changes} onOpen={onOpen} onOpenCompany={onOpenCompany} />
        </details>
      )}
    </div>
  )
}

function ChangeList({ title, tone: toneClass, empty, rows, onOpen, onOpenCompany }: {
  title: string
  tone: string
  empty: string
  rows: RatingChange[]
  onOpen: (reportId: number) => void
  onOpenCompany: (symbol: string) => void
}) {
  return (
    <section>
      {title && <h3 className={`morning-col-title ${toneClass}`}>{title} ({rows.length})</h3>}
      {rows.length === 0 && empty ? <p className="muted">{empty}</p> : (
        <ul className="rr-change-list">
          {rows.map((r) => (
            <li key={r.call_id} className="morning-card">
              <div className="morning-card-head">
                <div>
                  <button type="button" className="link-button morning-symbol" onClick={() => onOpenCompany(r.symbol)}>
                    {r.exchange}:{r.symbol}
                  </button>
                  <span className="morning-company">{r.company_name}</span>
                </div>
                <span className="muted">{shortDate(r.date)}</span>
              </div>
              <p><strong>{r.broker}</strong> {r.change}</p>
              <div className="morning-metrics">
                {r.target_price !== null && <span>Target {inr(r.target_price)}</span>}
                {r.price_in_report !== null && <span>Price in report {inr(r.price_in_report)}</span>}
                <span title={r.action_source === 'report' ? 'Stated in the report' : 'Compared with this broker’s previous call'}>
                  {r.action_source === 'report' ? 'Stated in report' : 'vs previous call'}
                </span>
                {r.kind === 'news' && <span>Reported in news</span>}
              </div>
              {r.action_quote && <blockquote className="muted">“{r.action_quote}”</blockquote>}
              {r.reason && <p className="muted">{r.reason}</p>}
              <button type="button" className="btn btn-small btn-ghost" onClick={() => onOpen(r.report_id)}>
                Open report
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
