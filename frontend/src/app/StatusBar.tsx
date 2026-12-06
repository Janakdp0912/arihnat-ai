import type { Status } from '../shared/types'

interface Props {
  market: string
  marketOpen: boolean
  status: Status | null
}

export default function StatusBar({ market, marketOpen, status }: Props) {
  return (
    <div className="statusbar">
      <span className={`dot ${marketOpen ? 'dot-good' : 'dot-warn'}`} />
      <span>
        {market === 'US'
          ? (status?.us_market_label || '◷ Market status')
          : market === 'INDIA'
            ? (status?.india_market_label || '◷ Market status')
            : `${status?.india_market_label || 'India'} · ${status?.us_market_label || 'US'}`}
      </span>
      <span className="sep">·</span>
      <span>{status?.news_items ?? 0} news</span>
      <span className="sep">·</span>
      <span>{status?.brokerage_reports ?? 0} brokerage notes</span>
    </div>
  )
}
