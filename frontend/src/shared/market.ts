export const MARKET_LABEL: Record<string, string> = {
  ALL: 'All markets',
  INDIA: 'India',
  US: 'US',
}

export function marketLabel(market: string): string {
  return MARKET_LABEL[market] || market
}
