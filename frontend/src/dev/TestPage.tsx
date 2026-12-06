import { useState } from 'react'

interface ArticleBrief {
  headline: string
  ticker: string
  company: string
  sentiment: 'Bullish' | 'Bearish' | 'Neutral'
  summary: string
  source: string
  url: string
  duplicate_headlines: string[]
}

interface SmartNewsResult {
  articles: ArticleBrief[]
  duplicates_removed: number
  notes: string
  model: string
  articles_analysed: number
  elapsed_seconds: number
  saved_to?: string
}

function tone(sentiment: string): string {
  if (sentiment === 'Bullish') return 'good'
  if (sentiment === 'Bearish') return 'bad'
  return 'neutral'
}

export default function TestPage() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<SmartNewsResult | null>(null)

  async function run() {
    setBusy(true)
    setError('')
    setResult(null)
    try {
      const response = await fetch('/api/smart-news?limit=3')
      const body = await response.json().catch(() => ({}))
      if (!response.ok) {
        throw new Error(body.detail || body.message || `Request failed (${response.status})`)
      }
      setResult(body as SmartNewsResult)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <div>
            <h1>News agent test</h1>
            <p>deepagents + Gemini · 3 articles</p>
          </div>
        </div>
        <div className="topbar-right">
          <a className="btn btn-ghost" href="/">← Back to desk</a>
          <button className="btn btn-primary" onClick={run} disabled={busy}>
            {busy ? 'Analysing…' : 'Analyse 3 articles'}
          </button>
        </div>
      </header>

      {error && <div className="banner banner-error">{error}</div>}

      {!result && !busy && !error && (
        <section className="panel">
          <h2>Test the news agent</h2>
          <p className="muted">
            Click the button to run <code>/api/smart-news</code> over the three newest
            stored articles. The agent removes duplicates, extracts a ticker, scores
            sentiment and writes a two-sentence summary.
          </p>
          <p className="muted">
            If it reports a missing key, paste your Gemini key into{' '}
            <code>.env.local</code> and restart the backend.
          </p>
        </section>
      )}

      {busy && <div className="panel loading">The agent is reading the articles…</div>}

      {result && (
        <>
          <section className="panel">
            <div className="panel-head">
              <div>
                <h2>Agent result</h2>
                <p className="muted">
                  {result.articles_analysed} analysed · {result.duplicates_removed} duplicates removed ·
                  {' '}{result.elapsed_seconds}s · {result.model}
                </p>
              </div>
            </div>
            {result.notes && <p className="muted">{result.notes}</p>}
          </section>

          <div className="news-list">
            {result.articles.map((article, index) => (
              <article className="news-card test-card" key={`${article.headline}-${index}`}>
                <span className="news-rank">{String(index + 1).padStart(2, '0')}</span>
                <span className="news-body">
                  <span className="news-meta">
                    <span className="news-source">{article.source || 'Unknown source'}</span>
                    <span className={`ticker-tag ${tone(article.sentiment)}`}>
                      {article.sentiment}
                    </span>
                    <span className="ticker-tag neutral">{article.ticker || 'UNKNOWN'}</span>
                  </span>
                  <span className="news-title">{article.headline}</span>
                  <span className="news-brief">{article.summary}</span>
                  {article.duplicate_headlines.length > 0 && (
                    <span className="no-stock-note">
                      Merged duplicates: {article.duplicate_headlines.join(' · ')}
                    </span>
                  )}
                  {article.url && (
                    <a
                      className="report-link"
                      href={article.url}
                      target="_blank"
                      rel="noreferrer"
                      onClick={(event) => event.stopPropagation()}
                    >
                      Open source ↗
                    </a>
                  )}
                </span>
              </article>
            ))}
          </div>
        </>
      )}
    </div>
  )
}
