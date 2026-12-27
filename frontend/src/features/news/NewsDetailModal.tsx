import { useEffect, useRef } from 'react'
import type { NewsStory, NewsTicker } from '../../shared/types'
import AiWait from './AiWait'
import ForecastCard from './ForecastCard'
import ImpactChip from '../../shared/ImpactChip'
import { formatDate } from '../../shared/api'

interface Props {
  story: NewsStory | null
  loading: boolean
  error: string
  onClose: () => void
  /** Open a stock from this story in the Analysis tab. */
  onAnalyse: (stock: NewsTicker) => void
}

const SENTIMENT: Record<string, { label: string; className: string }> = {
  up: { label: 'Bullish', className: 'good-text' },
  down: { label: 'Bearish', className: 'bad-text' },
}

const SUMMARY_SOURCE: Record<NewsStory['summary_source'], string> = {
  ai: 'AI summary',
  article: 'From the article',
  pending: 'AI pending',
}

// What the summary was written from, in plain words.
const ARTICLE_NOTE: Record<string, string> = {
  reading: 'Reading the source document… the summary will update in a moment.',
  filing: 'Written from the exchange filing document.',
  scanned: 'The filing is a scanned image that could not be read; written from the headline.',
  filing_fail: 'The filing document could not be read; written from the headline.',
  ok: 'Written from the full article.',
  snippet: "Written from the article's preview; the full page could not be read.",
  blocked: "The publisher's site does not allow automated reading; written from the preview.",
  not_found: "The publisher's copy could not be found; written from the headline.",
  failed: 'The article could not be read; written from the headline.',
}

// The article view in the News tab: where the story is from, what it says,
// which stocks it concerns and the forecast for each. Charts live in the Analysis tab.
export default function NewsDetailModal({ story, loading, error, onClose, onAnalyse }: Props) {
  const closeButton = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    const previousOverflow = document.body.style.overflow
    const previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
    document.body.style.overflow = 'hidden'
    closeButton.current?.focus()
    return () => {
      document.body.style.overflow = previousOverflow
      previousFocus?.focus()
    }
  }, [])

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const news = story?.news

  return (
    <div className="modal-backdrop news-modal-backdrop news-detail-backdrop" onClick={onClose}>
      <div className="modal story-modal" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true" aria-label="News article">
        <div className="news-detail-toolbar">
          <span>ARIHANT DESK / ARTICLE</span>
          <button ref={closeButton} type="button" className="news-detail-close" onClick={onClose} aria-label="Close article">
            <span>Close</span><span aria-hidden="true">×</span>
          </button>
        </div>
        {error ? (
          <div className="notice" role="alert">Could not load this story: {error}</div>
        ) : loading || !story || !news ? (
          <AiWait
            title="AI is reading this story…"
            detail="Please wait a few seconds. The summary and price view will appear here."
          />
        ) : (
          <>
            <div className="modal-head">
              <span className="eyebrow">STOCK NEWS · {news.market}</span>
              <h2>{news.title}</h2>
            </div>

            <section className="story-section">
              <h3>News source</h3>
              <div className="story-source">
                <div>
                  <strong>{news.source_name}</strong>
                  <span className="muted">Published {formatDate(news.published_at, news.market)}</span>
                  {news.is_demo && <span className="demo-tag">DEMO</span>}
                </div>
                <a className="btn btn-small" href={story.article_url || news.url} target="_blank" rel="noreferrer">
                  Read full article ↗
                </a>
              </div>
            </section>

            <section className="story-section">
              <div className="section-title">
                <h3>Summary</h3>
                <span className="source-badge">{SUMMARY_SOURCE[story.summary_source]}</span>
              </div>
              <p className="story-summary">{story.summary}</p>
              {story.key_points && story.key_points.length > 0 && (
                <ul className="story-points">
                  {story.key_points.map((point) => <li key={point}>{point}</li>)}
                </ul>
              )}
              {ARTICLE_NOTE[story.article_status ?? ''] && (
                <p className="muted story-article-note">{ARTICLE_NOTE[story.article_status ?? '']}</p>
              )}
            </section>

            <section className="story-section">
              <h3>Stocks in this story</h3>
              {story.stocks.length === 0 ? (
                <p className="muted">
                  {story.ai_pending
                    ? 'The AI has not read this story yet. Linked stocks appear once it has.'
                    : 'The AI found no listed company in this story.'}
                </p>
              ) : (
                <ul className="story-stocks">
                  {story.stocks.map((stock, index) => {
                    const sentiment = SENTIMENT[stock.direction] ?? { label: 'Neutral', className: '' }
                    return (
                      <li key={`${stock.exchange}:${stock.symbol}`}>
                        <div className="story-stock-head">
                          <div>
                            <strong>{stock.company_name}</strong>
                            <span className="muted"> {stock.exchange}:{stock.symbol}</span>
                          </div>
                          <div className="story-stock-tags">
                            <span className={`story-sentiment ${sentiment.className}`}>{sentiment.label}</span>
                            <ImpactChip impact={stock.impact} compact />
                            <button type="button" className="btn btn-ghost btn-small" onClick={() => onAnalyse(stock)}>
                              Analyse →
                            </button>
                          </div>
                        </div>
                        {stock.reasoning && <p className="story-stock-why">{stock.reasoning}</p>}
                        {/* Wait for the filing or article, so the forecast is made from the full text. */}
                        {story.article_status !== 'reading' && !story.ai_pending ? (
                          <ForecastCard key={`${news.id}:${stock.symbol}`} newsId={news.id} stock={stock} auto={index === 0} />
                        ) : index === 0 && (
                          <AiWait
                            title="AI is analyzing this news…"
                            detail="Please wait. It is reading the full document first."
                          />
                        )}
                      </li>
                    )
                  })}
                </ul>
              )}
              <p className="browse-preference-note">
                Stocks, sentiment and impact are the AI’s reading of this story. Not investment advice.
              </p>
            </section>
          </>
        )}
      </div>
    </div>
  )
}
