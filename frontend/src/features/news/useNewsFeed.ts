import { useEffect, useRef, useState, type Dispatch, type SetStateAction } from 'react'
import { api } from '../../shared/api'
import { marketLabel } from '../../shared/market'
import type { FeedItem, Status } from '../../shared/types'
import { clientId } from '../../shared/clientId'
import type { Notify } from '../../app/useBanner'
import { usePersistentState } from '../../shared/usePersistentState'
import { useSessionState } from '../../shared/useSessionState'

export type NewsView = 'generic' | 'tracked' | 'preferred'
export const NEWS_VIEWS: NewsView[] = ['generic', 'tracked', 'preferred']

interface Options {
  market: string
  setMarket: (market: string) => void
  status: Status | null
  setStatus: Dispatch<SetStateAction<Status | null>>
  refreshToken: number
  notify: Notify
}

function clockStamp(): string {
  return new Date().toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })
}

// Everything behind the News tab: the live SSE feed, per-market caches,
// filters and the Generic / Tracked / Preferred section. App only wires it to the
// header and the panels.
export function useNewsFeed({ market, setMarket, status, setStatus, refreshToken, notify }: Options) {
  const [range, setRange] = usePersistentState<string>('ari-news-range', 'today', ['today', 'session', '1d', '3d', '7d'])
  const [limit, setLimit] = useState(30)
  // Generic (all market news), Tracked (Watchlist stocks) or Preferred (this
  // browser's own list). ``listVersion`` bumps when a stock list changes so the
  // stream reconnects with the new stocks.
  const [view, setView] = usePersistentState<NewsView>('ari-news-view', 'generic', NEWS_VIEWS, 'local')
  const [listVersion, setListVersion] = useState(0)
  const genericRange = useRef(range)
  const client = clientId()
  const [query, setQuery] = useSessionState('ari-news-query', '')
  // Tracked and Preferred have no text search (their stock list is the filter),
  // so a word typed in Generic must not silently narrow them.
  const feedQuery = view === 'generic' ? query : ''
  const [keywords, setKeywords] = useSessionState<string[]>('ari-news-keywords', [])

  const [feed, setFeed] = useState<FeedItem[]>([])
  const [feedLoading, setFeedLoading] = useState(true)
  const [lastUpdated, setLastUpdated] = useState('')
  const [liveBusy, setLiveBusy] = useState(false)
  const [sessionOpen, setSessionOpen] = useState<{ india: boolean; us: boolean } | null>(null)

  // Each market and section keeps its own feed, so
  // refreshing one never replaces or reloads another.
  const feedCacheRef = useRef<Record<string, FeedItem[]>>({})
  const updatedCacheRef = useRef<Record<string, string>>({})
  const keyOf = (forMarket: string) => `${forMarket}:${view}`
  // The view currently on screen. A slow response for another market may update
  // that market's cache, but must never overwrite this view.
  const currentFeedKeyRef = useRef(keyOf(market))
  const keywordParam = keywords.join(',')
  // Tracked and Preferred show the chosen number of stories. Generic Today and
  // Live session are uncapped (0 = every stored story).
  const feedLimit = view === 'generic' && (range === 'today' || range === 'session') ? 0 : limit

  // Live news only runs while an exchange session is open. India and US pause
  // when their own session closes; All markets pauses only when both are shut.
  // When paused, the last session's news stays visible.
  const indiaOpen = sessionOpen ? sessionOpen.india : Boolean(status?.india_market_open)
  const usOpen = sessionOpen ? sessionOpen.us : Boolean(status?.us_market_open)
  const marketOpen = market === 'INDIA'
    ? indiaOpen
    : market === 'US'
      ? usOpen
      : (indiaOpen || usOpen)

  // One server-sent event connection replaces the old two-minute timer. The
  // backend watches the public feeds while the selected market is open and
  // pushes a new feed the moment a story is published or the AI finishes
  // labelling one. When the market closes it says so and stays connected, so
  // the feed resumes by itself at the open.
  useEffect(() => {
    let active = true
    const feedKey = keyOf(market)
    currentFeedKeyRef.current = feedKey
    // Paint this view's own cached feed instead of another view's stories.
    const cached = feedCacheRef.current[feedKey] || []
    setFeed(cached)
    setFeedLoading(cached.length === 0)
    setLastUpdated(updatedCacheRef.current[feedKey] || '')
    const source = new EventSource(
      api.streamUrl(
        range, feedLimit, market, feedQuery, 'all', keywordParam, view, client,
      ),
    )

    source.addEventListener('state', (event) => {
      if (!active) return
      const state = JSON.parse((event as MessageEvent).data) as {
        india_open: boolean
        us_open: boolean
        india_label?: string
        us_label?: string
      }
      setSessionOpen({ india: state.india_open, us: state.us_open })
      setStatus((prev) => prev ? {
        ...prev,
        india_market_open: state.india_open,
        us_market_open: state.us_open,
        india_market_label: state.india_label || prev.india_market_label,
        us_market_label: state.us_label || prev.us_market_label,
      } : prev)
    })

    source.addEventListener('feed', (event) => {
      if (!active) return
      const items = JSON.parse((event as MessageEvent).data) as FeedItem[]
      feedCacheRef.current[feedKey] = items
      setFeed(items)
      setFeedLoading(false)
      const stamp = clockStamp()
      updatedCacheRef.current[feedKey] = stamp
      setLastUpdated(stamp)
    })

    source.addEventListener('warning', (event) => {
      if (!active) return
      const payload = JSON.parse((event as MessageEvent).data) as { message: string }
      notify(`Live stream: ${payload.message}`, 'error')
    })

    source.onerror = () => {
      // EventSource reconnects on its own; stop the spinner while it retries.
      if (active) setFeedLoading(false)
    }

    return () => {
      active = false
      source.close()
    }
    // setStatus and notify are stable, so they are left out of the deps.
  }, [
    range, feedLimit, market,
    feedQuery, keywordParam, view, listVersion, refreshToken,
  ])

  function changeRange(next: string) {
    setRange(next)
  }

  function changeMarket(next: string) {
    // Show the target market's own cached feed immediately.
    const key = keyOf(next)
    currentFeedKeyRef.current = key
    setMarket(next)
    const cached = feedCacheRef.current[key] || []
    setFeed(cached)
    setLastUpdated(updatedCacheRef.current[key] || '')
    setFeedLoading(cached.length === 0)
  }

  // The Live control beside the range buttons: fetch every source now instead
  // of waiting for the server's next poll. Only Live session needs an open market.
  async function refreshLive() {
    if (!marketOpen && range === 'session') {
      const closed = market === 'ALL'
        ? 'All markets are closed.'
        : `${marketLabel(market)} market is closed.`
      notify(`${closed} Live news is paused until the next session opens.`, 'error')
      return
    }
    setLiveBusy(true)
    notify('')
    const requestKey = keyOf(market)
    try {
      const items = await api.liveFeed(
        range, feedLimit, market, feedQuery, 'all', keywordParam, view, client,
      )
      const stamp = clockStamp()
      // Always refresh this view's own cache...
      feedCacheRef.current[requestKey] = items
      updatedCacheRef.current[requestKey] = stamp
      // ...but only paint it if the user is still looking at that view.
      if (currentFeedKeyRef.current === requestKey) {
        setFeed(items)
        setLastUpdated(stamp)
      }
    } catch (error) {
      notify((error as Error).message, 'error')
    } finally {
      setLiveBusy(false)
    }
  }

  function changeView(next: NewsView) {
    if (next === view) return
    currentFeedKeyRef.current = keyOf(market)
    // Generic keeps its own window; stock sections, thin within a single day,
    // open on a week of news.
    if (view === 'generic') genericRange.current = range
    setView(next)
    if (next === 'generic') setRange(genericRange.current)
    else if (range === 'today' || range === 'session') setRange('7d')
  }

  // A stock was added to or removed from the Watchlist / Preferred list: drop
  // the cached copy of that section and reconnect with the new stocks.
  function listChanged() {
    delete feedCacheRef.current[keyOf(market)]
    setListVersion((v) => v + 1)
  }

  return {
    // filters
    range, limit, setLimit, query, setQuery, keywords, setKeywords,
    view, changeView, listChanged, client,
    // feed
    feed, feedLoading, lastUpdated, liveBusy,
    // market
    marketOpen,
    // actions
    changeRange, changeMarket, refreshLive,
  }
}

export type NewsFeed = ReturnType<typeof useNewsFeed>
