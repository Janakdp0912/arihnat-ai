import { useEffect, useRef, useState, type Dispatch, type SetStateAction } from 'react'
import { api } from '../../shared/api'
import { marketLabel } from '../../shared/market'
import type { FeedItem, NewsFocus, Status } from '../../shared/types'
import type { Notify } from '../../app/useBanner'
import { usePersistentState } from '../../shared/usePersistentState'
import { useSessionState } from '../../shared/useSessionState'

const FOCUS_KEY = 'ari-desk-news-focus'

function readFocus(): NewsFocus | null {
  try {
    const raw = localStorage.getItem(FOCUS_KEY)
    const parsed = raw ? (JSON.parse(raw) as NewsFocus) : null
    return parsed && Array.isArray(parsed.companies) ? parsed : null
  } catch {
    return null
  }
}

/** The focus as the backend expects it: companies, topics and publishers only. */
function focusParam(focus: NewsFocus | null): string {
  if (!focus) return ''
  return JSON.stringify({
    companies: focus.companies, topics: focus.topics, publishers: focus.publishers,
  })
}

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
// filters and the assistant's focus. App only wires it to the
// header and the panels.
export function useNewsFeed({ market, setMarket, status, setStatus, refreshToken, notify }: Options) {
  const [range, setRange] = usePersistentState<string>('ari-news-range', 'today', ['today', 'session', '1d', '3d', '7d'])
  const [limit, setLimit] = useState(30)
  // What the assistant narrowed the news to. While a focus is set every view
  // shows only matching stories.
  const [focus, setFocusState] = useState<NewsFocus | null>(() => readFocus())
  const [query, setQuery] = useSessionState('ari-news-query', '')
  const [keywords, setKeywords] = useSessionState<string[]>('ari-news-keywords', [])

  const [feed, setFeed] = useState<FeedItem[]>([])
  const [feedLoading, setFeedLoading] = useState(true)
  const [lastUpdated, setLastUpdated] = useState('')
  const [liveBusy, setLiveBusy] = useState(false)
  const [sessionOpen, setSessionOpen] = useState<{ india: boolean; us: boolean } | null>(null)

  // Each market (and each focus) keeps its own feed, so
  // refreshing one never replaces or reloads another.
  const feedCacheRef = useRef<Record<string, FeedItem[]>>({})
  const updatedCacheRef = useRef<Record<string, string>>({})
  const focusTag = focus?.label ?? ''
  const focusQuery = focusParam(focus)
  const keyOf = (forMarket: string) => `${forMarket}:${focusTag}`
  // The view currently on screen. A slow response for another market may update
  // that market's cache, but must never overwrite this view.
  const currentFeedKeyRef = useRef(keyOf(market))
  const keywordParam = keywords.join(',')
  // The count beside Generate news always applies to a stock-filtered feed.
  // Without a filter, Today and Live session are uncapped (0 = every stored story).
  const feedLimit = !focus && (range === 'today' || range === 'session') ? 0 : limit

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
        range, feedLimit, market, query, 'all', keywordParam, focusQuery,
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
    query, keywordParam, focusQuery, refreshToken,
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

  // The Live control beside the range buttons: only an open session can fetch
  // fresh headlines, so a closed market keeps the previous session's news.
  async function refreshLive() {
    if (!marketOpen) {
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
        range, feedLimit, market, query, 'all', keywordParam, focusQuery,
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

  // Set or clear the assistant's focus; the stream reconnects with it, so
  // every story on screen comes from the focused feed.
  function setFocus(next: NewsFocus | null) {
    setFocusState(next)
    if (next) localStorage.setItem(FOCUS_KEY, JSON.stringify(next))
    else localStorage.removeItem(FOCUS_KEY)
    setFeed([])
    setFeedLoading(true)
  }

  return {
    // filters
    range, limit, setLimit, query, setQuery, keywords, setKeywords,
    focus, focusQuery,
    // feed
    feed, feedLoading, lastUpdated, liveBusy,
    // market
    marketOpen,
    // actions
    changeRange, changeMarket, refreshLive, setFocus,
  }
}

export type NewsFeed = ReturnType<typeof useNewsFeed>
