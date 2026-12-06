export type Tab = 'home' | 'news' | 'analysis' | 'morning' | 'movers' | 'watchlist' | 'monitor' | 'brokerage' | 'history'

export interface TabDef {
  id: Tab
  label: string
  title: string
}

// Tab order, left to right.
export const TABS: TabDef[] = [
  { id: 'home', label: 'Home', title: 'Today’s briefing: headlines, stats and top brokerage calls' },
  { id: 'news', label: 'News', title: 'Live stock news, stock picker and filters' },
  { id: 'analysis', label: 'Analysis', title: 'Search a stock: price history and an AI outlook from the latest news' },
  { id: 'morning', label: 'Morning', title: 'Stocks likely to move today, from brokerage research calls and news' },
  { id: 'movers', label: 'Movers', title: 'Stocks ranked by likelihood of a news-driven move' },
  { id: 'watchlist', label: 'Watchlist', title: 'Your pinned companies with live quotes' },
  { id: 'monitor', label: 'Monitor', title: 'Follow stocks and get a pop-up when news appears about them' },
  { id: 'brokerage', label: 'Brokerage', title: 'Indian brokers’ research reports, read daily by AI: ratings, targets and company-wise views' },
  { id: 'history', label: 'History', title: 'Generated batches and stories you opened' },
]
