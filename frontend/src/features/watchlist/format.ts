import type { Mover } from '../../shared/types'

export function money(value: number | null): string {
  if (value === null || !Number.isFinite(value)) return '—'
  return value.toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })
}

export function volume(value: number | null): string {
  if (value === null || !Number.isFinite(value)) return '—'
  if (value >= 1_000_000_000) return `${(value / 1_000_000_000).toFixed(2)}B`
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(2)}M`
  if (value >= 1_000) return `${(value / 1_000).toFixed(1)}K`
  return String(Math.round(value))
}

export function quoteChip(value: number | null): string {
  if (value === null) return 'neutral'
  return value > 0 ? 'good' : value < 0 ? 'bad' : 'neutral'
}

// The quote provider's symbol for a ranked stock, used to pin it.
export function yahooSymbol(mover: Mover): string {
  if (mover.ticker.exchange === 'NSE') return `${mover.ticker.symbol}.NS`
  if (mover.ticker.exchange === 'BSE') return `${mover.ticker.symbol}.BO`
  return mover.ticker.symbol
}
