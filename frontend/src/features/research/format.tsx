import type { ResearchCall, ResearchMarket, ResearchOutlook, ResearchRating } from '../../shared/types'

export function inr(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—'
  return `₹${value.toLocaleString('en-IN', { maximumFractionDigits: 2 })}`
}

export function pct(value: number | null | undefined, signed = true): string {
  if (value === null || value === undefined) return '—'
  return `${signed && value > 0 ? '+' : ''}${value.toFixed(2)}%`
}

export function tone(value: number | null | undefined): string {
  if (value === null || value === undefined) return ''
  return value >= 0 ? 'good-text' : 'bad-text'
}

export function shortDate(value: string | null): string {
  if (!value) return '—'
  return new Date(value).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })
}

const OUTLOOK_LABEL: Record<ResearchOutlook, string> = { up: 'UP', down: 'DOWN', same: 'SAME' }
const OUTLOOK_WORD: Record<ResearchOutlook, string> = { up: 'Bullish', down: 'Bearish', same: 'Neutral' }

/** The AI's interpretation: always labelled as such. */
export function OutlookChip({ outlook, label = 'AI read' }: { outlook: ResearchOutlook | null; label?: string }) {
  if (!outlook) return <span className="rr-chip rr-chip-none">{label}: —</span>
  return (
    <span className={`rr-chip rr-outlook-${outlook}`} title="The AI's interpretation, not a prediction">
      {label}: {OUTLOOK_WORD[outlook]} / {OUTLOOK_LABEL[outlook]}
    </span>
  )
}

const RATING_CLASS: Record<string, string> = { buy: 'rr-rating-buy', hold: 'rr-rating-hold', sell: 'rr-rating-sell' }

/** The broker's own rating, in the broker's words. */
export function RatingTag({ rating, raw }: { rating: ResearchRating; raw: string }) {
  if (!raw) return <span className="rr-rating rr-rating-none">No rating stated</span>
  return <span className={`rr-rating ${RATING_CLASS[rating] ?? 'rr-rating-none'}`}>{raw}</span>
}

export function SourceBadge({ call }: { call: Pick<ResearchCall, 'kind' | 'has_pdf'> }) {
  return call.kind === 'pdf'
    ? <span className="rr-badge rr-badge-pdf">PDF report</span>
    : <span className="rr-badge rr-badge-news" title="The broker's report is not public; this call comes from news coverage">Reported in news</span>
}

/** Market price zone: delayed Yahoo data, clearly separate from opinions. */
export function MarketZone({ market }: { market: ResearchMarket }) {
  return (
    <div className="rr-zone rr-zone-market">
      <span className="rr-zone-label">Market price</span>
      <strong>{inr(market.price)}</strong>
      <span className={tone(market.change_percent)}>
        {market.change !== null ? `${market.change > 0 ? '+' : ''}${market.change.toFixed(2)} ` : ''}
        ({pct(market.change_percent)})
      </span>
    </div>
  )
}

/** Analyst zone: the broker's rating, target and the upside we computed. */
export function AnalystZone({ call }: { call: ResearchCall }) {
  return (
    <div className="rr-zone rr-zone-analyst">
      <span className="rr-zone-label">{call.call_type === 'technical' ? 'Broker trade call' : 'Analyst view'}</span>
      <RatingTag rating={call.rating} raw={call.rating_raw} />
      <span>
        Target {inr(call.target_price)}
        {call.prior_target ? <span className="muted"> (was {inr(call.prior_target)})</span> : null}
      </span>
      {call.market.upside_percent !== null && (
        <span className={tone(call.market.upside_percent)} title="Target vs current market price, calculated by Arihant Desk">
          {pct(call.market.upside_percent)} to target
        </span>
      )}
    </div>
  )
}
