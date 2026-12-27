import type { Forecast,
  ResearchCompany, ResearchCompanyRow, ResearchLatest, ResearchReportDetail, ResearchStatus, RatingChanges,
  AnalysisStock, HistoryPeriod, MonitorState, OpeningRange, PriceHistory,
  AssistantReply, AssistantTurn, NewsFocus, PreferredState, StockPick,
  BrokerageAgentSummary, BrokerageReport, FeedItem,
  LiveSessionCurrent, LiveSessionDetail,
  LiveSessionSnapshot, MorningRun,
  Mover, NewsItem, NewsStory, NewsSummary, ReportContent, Status, StockOutlook, Summary, ViewedNews,
  WatchlistItem, WatchlistQuote, WatchlistSearch,
} from './types'

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
  })
  // The session ran out: reload so the login screen is shown.
  if (response.status === 401) window.location.reload()
  if (!response.ok) {
    let detail = await response.text()
    try {
      const parsed = JSON.parse(detail)
      // A validation error (422) sends a list of problems, not a sentence.
      detail = Array.isArray(parsed.detail)
        ? parsed.detail.map((problem: { msg?: string }) => problem.msg).join('; ')
        : parsed.detail || parsed.message || detail
    } catch { /* plain text response */ }
    throw new Error(detail.slice(0, 240))
  }
  return response.json() as Promise<T>
}

function params(values: Record<string, string | number | undefined>): string {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(values)) {
    if (value !== undefined && value !== '') query.set(key, String(value))
  }
  return query.toString()
}

export const api = {
  status: () => request<Status>('/api/status'),
  summary: () => request<Summary>('/api/summary'),
  news: (range: string, limit: number, market: string, q = '', eventType = 'all', keywords = '') =>
    request<NewsItem[]>(`/api/news?${params({ range, limit, market, q, event_type: eventType, keywords })}`),
  feed: (range: string, limit: number, market: string, q = '', eventType = 'all', keywords = '') =>
    request<FeedItem[]>(`/api/feed?${params({ range, limit, market, q, event_type: eventType, keywords })}`),
  liveFeed: (
    range: string, limit: number, market: string, q = '', eventType = 'all',
    keywords = '', view = 'generic', client = '',
  ) =>
    request<FeedItem[]>(
      `/api/feed/live?${params({
        range, limit, market, q, event_type: eventType, keywords, view, client,
      })}`,
      { method: 'POST' },
    ),
  /** SSE URL: the browser holds this open and receives pushed updates. */
  streamUrl: (
    range: string, limit: number, market: string, q = '', eventType = 'all',
    keywords = '', view = 'generic', client = '',
  ) =>
    `/api/feed/stream?${params({
      range, limit, market, q, event_type: eventType, keywords, view, client,
    })}`,
  /** One chat turn with the News assistant; returns its reply and the new focus. */
  ask: (message: string, history: AssistantTurn[], focus: NewsFocus | null, market: string) =>
    request<AssistantReply>('/api/news/ask', {
      method: 'POST',
      body: JSON.stringify({ message, history, focus, market }),
    }),
  newsStockSearch: (q: string) =>
    request<StockPick[]>(`/api/news/stocks/search?${params({ q })}`),
  preferred: (client: string) => request<PreferredState>(`/api/news/preferred?${params({ client })}`),
  preferredAdd: (client: string, stock: StockPick) =>
    request<PreferredState>('/api/news/preferred', {
      method: 'POST', body: JSON.stringify({ client, stock }),
    }),
  preferredRemove: (client: string, id: number) =>
    request<PreferredState>(`/api/news/preferred/${id}?${params({ client })}`, { method: 'DELETE' }),
  monitor: () => request<MonitorState>('/api/monitor'),
  monitorFollow: (stock: StockPick) =>
    request<MonitorState>('/api/monitor/stocks', { method: 'POST', body: JSON.stringify(stock) }),
  monitorUnfollow: (id: number) => request<MonitorState>(`/api/monitor/stocks/${id}`, { method: 'DELETE' }),
  monitorRead: (body: { ids?: number[]; news_id?: number }) =>
    request<{ changed: number; unread: number }>('/api/monitor/read', { method: 'POST', body: JSON.stringify(body) }),
  monitorRun: () => request<{ started: boolean }>('/api/monitor/run', { method: 'POST' }),
  newsSummary: (id: number) => request<NewsSummary>(`/api/news/${id}/summary`),
  newsStory: (id: number) => request<NewsStory>(`/api/news/${id}/story`),
  priceForecast: (id: number, stock: { symbol: string; exchange: string }) =>
    request<Forecast>(`/api/forecast/${id}?${params({ symbol: stock.symbol, exchange: stock.exchange })}`,
      { method: 'POST' }),
  markViewed: (id: number) =>
    request<{ ok: boolean; news_id: number }>(`/api/news/${id}/view`, { method: 'POST' }),
  viewedNews: (market?: string) =>
    request<ViewedNews[]>(`/api/history/viewed?${params({ market })}`),
  researchLatest: (filters: Record<string, string | number>) =>
    request<ResearchLatest>(`/api/research/reports?${params(filters)}`),
  researchReport: (id: number) => request<ResearchReportDetail>(`/api/research/reports/${id}`),
  researchCompanies: (q: string, minReports: number) =>
    request<{ items: ResearchCompanyRow[]; disclaimer: string }>(
      `/api/research/companies?${params({ q, min_reports: minReports })}`,
    ),
  researchCompany: (symbol: string) =>
    request<ResearchCompany>(`/api/research/companies/${encodeURIComponent(symbol)}`),
  researchStatus: () => request<ResearchStatus>('/api/research/status'),
  researchRatingChanges: (days = 7) => request<RatingChanges>(`/api/research/rating-changes?days=${days}`),
  researchRun: (search: 'auto' | 'always' = 'auto') =>
    request<{ started: boolean; note: string }>(`/api/research/run?${params({ search })}`, { method: 'POST' }),
  stockHistory: (stock: AnalysisStock, period: HistoryPeriod) =>
    request<PriceHistory>(`/api/stocks/history?${params({ symbol: stock.symbol, exchange: stock.exchange, period })}`),
  stockOpeningRange: (stock: AnalysisStock) =>
    request<OpeningRange>(`/api/stocks/opening-range?${params({ symbol: stock.symbol, exchange: stock.exchange })}`),
  stockOutlook: (stock: AnalysisStock, refresh = false) =>
    request<StockOutlook>('/api/stocks/outlook', {
      method: 'POST', body: JSON.stringify({ ...stock, refresh }),
    }),
  movers: () => request<Mover[]>('/api/movers?limit=50'),
  watchlist: () => request<WatchlistItem[]>('/api/watchlist'),
  watchlistSearch: (q: string) =>
    request<WatchlistSearch[]>(`/api/watchlist/search?${params({ q, limit: 10 })}`),
  addWatchlist: (item: {
    symbol: string; exchange: string; company_name: string; market: string; currency?: string
  }) => request<WatchlistItem>('/api/watchlist', {
    method: 'POST',
    body: JSON.stringify({ ...item, currency: item.currency || '' }),
  }),
  removeWatchlist: (id: number) =>
    request<{ ok: boolean; removed: number }>(`/api/watchlist/${id}`, { method: 'DELETE' }),
  watchlistQuotes: () => request<WatchlistQuote[]>('/api/watchlist/quotes'),
  reportDetail: (id: number) => request<BrokerageReport>(`/api/reports/${id}`),
  reportContent: (id: number) => request<ReportContent>(`/api/reports/${id}/content`),
  reportAgentSummaryCached: (id: number) =>
    request<BrokerageAgentSummary>(`/api/reports/${id}/agent-summary`),
  reportAgentSummary: (id: number, force = false) =>
    request<BrokerageAgentSummary>(
      `/api/reports/${id}/agent-summary?${params({ force: force ? 'true' : 'false' })}`,
      { method: 'POST' },
    ),
  liveSessionCurrent: (market = 'ALL') =>
    request<LiveSessionCurrent>(`/api/live-session/current?${params({ market })}`),
  saveLiveSession: (market = 'ALL', force = false) =>
    request<{ saved: boolean; created?: boolean; id?: number; count?: number; message?: string }>(
      `/api/live-session/snapshot?${params({ market, force: force ? 'true' : 'false' })}`,
      { method: 'POST' },
    ),
  liveSessions: (market = 'ALL', limit = 30) =>
    request<LiveSessionSnapshot[]>(`/api/live-sessions?${params({ market, limit })}`),
  liveSessionDetail: (id: number) =>
    request<LiveSessionDetail>(`/api/live-sessions/${id}`),
  morning: (market = 'ALL', date = '') =>
    request<MorningRun>(`/api/morning?${params({ market, date })}`),
  buildMorning: (market = 'ALL') =>
    request<MorningRun>(`/api/morning/build?${params({ market })}`, { method: 'POST' }),
}

const MARKET_TIMEZONE: Record<string, string> = {
  INDIA: 'Asia/Kolkata',
  US: 'America/New_York',
}

/** Short exchange timezone label shown next to a timestamp. */
export function timezoneLabel(market?: string | null): string {
  if (market === 'INDIA') return 'IST'
  if (market === 'US') return 'ET'
  return ''
}

/**
 * Format a timestamp in the exchange's local time. india -> IST, US -> ET.
 * For All markets pass each item's market so every story keeps its own clock.
 */
export function formatDate(value: string | null, market?: string | null): string {
  if (!value) return '—'
  // The API now sends explicit UTC ("...+00:00"). Older payloads and stored
  // strings may still lack a zone; treat those as UTC instead of local time,
  // otherwise IST/ET times appear 5h30m/4-5h behind.
  const trimmed = value.trim()
  const hasTime = trimmed.includes('T')
  const hasZone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(trimmed)
  const normalized = hasTime && !hasZone ? `${trimmed}Z` : trimmed
  const d = new Date(normalized)
  if (Number.isNaN(d.getTime())) return value
  const timeZone = market ? MARKET_TIMEZONE[market] : undefined
  return d.toLocaleString(undefined, {
    month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
    ...(timeZone ? { timeZone } : {}),
  })
}
