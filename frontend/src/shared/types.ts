export interface Ticker {
  symbol: string
  exchange: string
  company_name: string
  market: string
  sector: string | null
}

export interface Evidence {
  id: number
  title: string
  url: string
  source_name: string
  published_at: string | null
  event_type: string | null
  signal_reasoning: string | null
  is_demo: boolean
}

export interface Mover {
  rank: number
  ticker: Ticker
  direction: string
  confidence: string
  reasoning: string
  /** One-line event signal for the table; `reasoning` is the full text. */
  signal: string
  score: number
  /** AI-rated likely price impact: high | medium | low, or '' when not rated yet. */
  impact: Impact
  signal_count: number
  source_count: number
  source_kind: string
  run_at: string
  evidence: Evidence[]
}

export interface NewsTicker {
  symbol: string
  exchange: string
  company_name: string
  market: string
  event_type: string
  direction: string
  materiality: string
  confidence: string
  reasoning: string
  /** AI-rated likely price impact: high | medium | low, or '' when not rated yet. */
  impact: Impact
}

export interface Forecast {
  status: 'ok' | 'pending' | 'no_ai' | 'no_price' | 'missing'
  note: string
  sentiment: 'positive' | 'negative' | 'neutral'
  direction: 'up' | 'down' | 'unclear'
  horizon_days: number
  chance: number | null
  low: number | null
  high: number | null
  impact: string
  factors: { effect?: 'up' | 'down' | ''; text: string }[]
  risk: string
  history: { samples: number; up_share: number; median_move: number }
  base_price: number
  made_at: string
  outcome_pct: number | null
  record: { scored: number; right: number }
}

export interface NewsItem {
  id: number
  title: string
  url: string
  source_name: string
  published_at: string | null
  market: string
  brief: string
  is_demo: boolean
  seen?: boolean
  tickers: NewsTicker[]
}

export interface BrokerageReport {
  id: number
  broker: string
  market: string
  title: string
  url: string
  summary: string
  published_at: string | null
  priority: number
  website: string
}

export interface ReportContent {
  report_id: number
  title: string
  url: string
  broker: string
  market: string
  published_at: string | null
  priority: number
  summary: string
  content: string
  chars: number
  truncated: boolean
  fetched_at: string
  error: string
}

export interface BrokerageAgentSummary {
  available: boolean
  cached?: boolean
  report_id: number
  headline?: string
  broker?: string
  tickers?: string[]
  rating?: string
  sentiment?: string
  key_points?: string[]
  summary?: string
  relevance?: string
  source_note?: string
  model_used?: string
  model_requested?: string
  fallback_used?: boolean
  created_at?: string | null
  elapsed_seconds?: number
  error?: string
}

export type Impact = 'high' | 'medium' | 'low' | ''

export interface MorningReason {
  text: string
  kind: string
  url: string
}

export interface MorningItem {
  id: number
  symbol: string
  exchange: string
  company_name: string
  market: string
  direction: 'up' | 'down'
  impact: Impact
  brokerage_count: number
  news_count: number
  reasons: MorningReason[]
}

export interface MorningRun {
  available: boolean
  id?: number
  run_date: string
  market: string
  created_at?: string
  method?: string
  note?: string
  items: MorningItem[]
}

export interface LiveSessionSnapshot {
  id: number
  market: string
  session_key: string
  label: string
  opened_at: string
  closed_at: string
  count: number
  created_at: string
}

export interface LiveSessionDetail extends LiveSessionSnapshot {
  items: FeedItem[]
}

export interface LiveSessionCurrent {
  market: string
  open: boolean
  items: FeedItem[]
  message?: string
  saved?: LiveSessionSnapshot | null
}

export interface FeedItem {
  id: number
  kind: 'news' | 'report'
  title: string
  url: string
  source_name: string
  published_at: string | null
  market: string
  brief: string
  priority: number
  website: string
  is_demo: boolean
  seen?: boolean
  tickers: NewsTicker[]
  /** AI-rated likely price impact: high | medium | low, or '' when not rated yet. */
  impact: Impact
  /** True until the AI has read this story. */
  ai_pending?: boolean
}

export interface ViewedNews extends FeedItem {
  viewed_at: string
  view_count: number
}

/** The News tab article view: source, summary and the stocks it concerns. */
export interface NewsStory {
  news: NewsItem
  summary: string
  /** 3-5 facts that make the story clear (empty without the AI). */
  key_points?: string[]
  summary_source: 'ai' | 'article' | 'pending'
  stocks: NewsTicker[]
  ai_pending: boolean
  /** The publisher's own page, when found. */
  article_url?: string
  /** '' | reading | ok | snippet | blocked | not_found | failed */
  article_status?: string
}

export interface NewsSummary {
  news_id: number
  headline: string
  market: string
  symbol: string
  exchange: string
  company_name: string
  event_type: string
  direction: string
  summary: string
  key_points: string[]
  /** AI-rated likely price impact: high | medium | low, or '' when not rated yet. */
  impact: Impact
  source: string
}

export interface Summary {
  news_today: number
  news_7d: number
  news_items: number
  new_buys: number
  downgrades: number
  top_headlines: { id: number; title: string; source_name: string; published_at: string | null }[]
  top_calls: { id: number; broker: string; ticker_symbol: string; new_rating: string; action: string }[]
}

export interface WatchlistItem {
  id: number
  symbol: string
  ticker: string
  exchange: string
  company_name: string
  market: string
  currency: string
  created_at: string
}

export interface WatchlistQuote extends WatchlistItem {
  price: number | null
  previous_close: number | null
  change: number | null
  change_percent: number | null
  day_high: number | null
  day_low: number | null
  volume: number | null
  market_open: boolean | null
  market_label: string
  available: boolean
  note: string
  as_of: string | null
  source?: string
}

export interface WatchlistSearch {
  symbol: string
  ticker: string
  exchange: string
  company_name: string
  market: string
  currency: string
  quote_type: string
  saved: boolean
}

export interface Status {
  news_items: number
  news_signals: number
  rankings: number
  brokerage_reports: number
  brokerage_actions: number
  last_run_at: string | null
  last_run_status: string | null
  llm_enabled: boolean
  llm_model: string
  latest_ranking_kind: string | null
  india_market_open: boolean
  india_market_label: string
  us_market_open: boolean
  us_market_label: string
}

/** A company the news assistant matched to a listing. */
export interface FocusCompany {
  name: string
  symbol: string
  exchange: string
  market: string
  aliases: string[]
  verified: boolean
}

/** A stock chosen in the News tab's picker. */
export interface StockPick {
  name: string
  symbol: string
  exchange: string
  market: string
}

/** One stock in this browser's Preferred News list. */
export interface PreferredStock extends StockPick {
  id: number
  created_at: string
}

export interface PreferredState {
  stocks: PreferredStock[]
  max: number
}

/** What the News tab is narrowed to, set by chatting with the assistant or the stock picker. */
export interface NewsFocus {
  companies: FocusCompany[]
  topics: string[]
  publishers: string[]
  label: string
}

export interface AssistantStory {
  id: number
  n: number
  title: string
  source_name: string
  published_at: string | null
  sentiment: string
  impact: Impact
}

export interface AssistantReply {
  reply: string
  focus: NewsFocus | null
  notes: string[]
  matched: number
  stories: AssistantStory[]
}

export interface AssistantTurn {
  role: 'user' | 'assistant'
  text: string
}

export type OutlookCall = 'likely_up' | 'likely_down' | 'unclear'

export interface OutlookSource {
  n: number
  id: number
  title: string
  source_name: string
  url: string
  published_at: string | null
  sentiment: string
  impact: Impact
  cited: boolean
}

export interface StockOutlook {
  status: 'ok' | 'pending' | 'no_news' | 'no_stock' | 'no_ai'
  note: string
  company: string
  symbol: string
  exchange: string
  outlook: OutlookCall
  confidence: 'high' | 'medium' | 'low'
  summary: string
  reasons: { text: string; sources: number[] }[]
  risk: string
  sources: OutlookSource[]
  price_basis: string
  fresh_stories: number
  price_view: { text: string; watch: PriceLevel[] }
  levels: PriceLevel[]
  generated_at: string | null
  model: string
  cached: boolean
}

export interface PriceLevel {
  key: string
  label: string
  price: number
  why?: string
}

export type HistoryPeriod = '1d' | '1m' | '6m' | '1y' | '5y' | 'max'

export interface PriceHistory {
  available: boolean
  symbol: string
  exchange: string
  currency: string
  period: HistoryPeriod
  period_label: string
  interval: string
  series: { date: string; close: number; volume: number }[]
  first_close: number | null
  last_close: number | null
  change_pct: number | null
  high: number | null
  low: number | null
  as_of: string | null
  note: string
  previous_close?: number | null
  source?: string
  live?: boolean
}

export interface OpeningRange {
  available: boolean
  symbol: string
  exchange: string
  currency: string
  latest: {
    date: string; window: string; high: number; low: number; range: number; middle: number
    day_high: number; day_low: number; last_price: number
    position: 'above' | 'inside' | 'below'; partial: boolean
  } | null
  past: {
    sessions: number; triggered: number; target_first: number; stop_first: number
    neither: number; verdict: string
  } | null
  rule: string
  note: string
}

/** A stock picked in the Analysis tab (from the search results). */
export interface AnalysisStock {
  symbol: string
  exchange: string
  name: string
  market: string
  query: string
}

// ---- Reports tab (brokerage research) ----
export type ResearchOutlook = 'up' | 'down' | 'same'
export type ResearchRating = 'buy' | 'hold' | 'sell' | ''

export interface ResearchMarket {
  price: number | null
  change: number | null
  change_percent: number | null
  as_of: string | null
  upside_percent: number | null
}

export interface ResearchEvidence {
  field: 'rating' | 'target_price' | 'price_in_report'
  quote: string
  page: number
}

export interface ResearchCall {
  id: number
  report_id: number
  company: string
  symbol: string
  exchange: string
  broker: string
  kind: 'pdf' | 'news'
  published_at: string | null
  rating_raw: string
  rating: ResearchRating
  target_price: number | null
  prior_target: number | null
  price_in_report: number | null
  currency: string
  summary: string[]
  positives: string[]
  negatives: string[]
  outlook: ResearchOutlook
  call_type: 'research' | 'technical'
  evidence: ResearchEvidence[]
  duplicate_of: number | null
  report_title: string
  source_url: string
  has_pdf: boolean
  market: ResearchMarket
}

export interface ResearchLatest {
  total: number
  items: ResearchCall[]
  brokers: string[]
  disclaimer: string
}

export interface ResearchReportDetail {
  id: number
  kind: 'pdf' | 'news'
  broker: string
  title: string
  report_type: string
  published_at: string | null
  discovered_at: string | null
  source_url: string
  has_pdf: boolean
  page_count: number
  status: string
  status_note: string
  model: string
  calls: ResearchCall[]
  disclaimer: string
}

export interface ResearchStats {
  counts: { buy: number; hold: number; sell: number; unrated: number }
  technical_calls: number
  targets: number
  avg_target: number | null
  high_target: number | null
  low_target: number | null
}

export interface ResearchCompanyRow extends ResearchStats {
  symbol: string
  exchange: string
  company: string
  reports: number
  brokers: string[]
  latest_at: string | null
  ai_outlooks: Record<ResearchOutlook, number>
  view_outlook: ResearchOutlook | null
  view_consensus: string | null
  market: ResearchMarket
}

export interface ResearchPoint {
  text: string
  calls: number[]
}

export interface ResearchCompany extends ResearchStats {
  symbol: string
  exchange: string
  company: string
  market: ResearchMarket
  calls: ResearchCall[]
  history: ResearchCall[]
  view: {
    outlook: ResearchOutlook
    consensus: 'agree' | 'mixed' | 'conflict'
    summary: string
    positives: ResearchPoint[]
    negatives: ResearchPoint[]
    model: string
    generated_at: string | null
    up_to_date: boolean
  } | null
  disclaimer: string
}

export interface ResearchRunInfo {
  id: number
  trigger: string
  status: 'running' | 'ok' | 'partial' | 'failed'
  started_at: string | null
  finished_at: string | null
  stats: Record<string, unknown>
  errors: string[]
  cost_usd: number
}

export interface ResearchSourceInfo {
  key: string
  name: string
  domain: string
  enabled: boolean
  reports_found: number
  last_found_at: string | null
  last_checked_at: string | null
  last_error: string
}

export interface ResearchStatus {
  running: boolean
  /** What the running job is doing now (null when idle). */
  progress?: { stage: string; done: number; total: number } | null
  last_success_at: string | null
  schedule: string
  counts: { reports: number; pdf_reports: number; calls: number; waiting: number }
  runs: ResearchRunInfo[]
  sources: ResearchSourceInfo[]
}

export interface RatingChange {
  call_id: number
  report_id: number
  broker: string
  company_name: string
  symbol: string
  exchange: string
  rating_raw: string
  rating: string
  prior_rating_raw: string
  action: 'initiate' | 'upgrade' | 'downgrade' | 'maintain' | ''
  /** report = stated in the report (quote checked); history = vs the broker's previous call */
  action_source: 'report' | 'history' | ''
  action_quote: string
  change: string
  text: string
  target_price: number | null
  prior_target: number | null
  price_in_report: number | null
  currency: string
  reason: string
  kind: 'pdf' | 'news'
  source_url: string
  pdf_url: string
  date: string | null
}

export interface RatingChanges {
  new_buys: RatingChange[]
  downgrades_to_sell: RatingChange[]
  other_changes: RatingChange[]
  days: number
  as_of: string
  method: string
}

/** A stock the user follows for news alerts. */
export interface MonitoredStock {
  id: number
  name: string
  symbol: string
  exchange: string
  market: string
  created_at: string
}

export interface MonitorAlert {
  id: number
  news_id: number
  title: string
  source_name: string
  published_at: string | null
  created_at: string
  read: boolean
  stock: { id: number; name: string; symbol: string; exchange: string }
}

export interface MonitorState {
  stocks: MonitoredStock[]
  alerts: MonitorAlert[]
  unread: number
}
