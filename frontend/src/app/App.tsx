import { lazy, Suspense, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { marketLabel } from '../shared/market'
import { usePersistentState } from '../shared/usePersistentState'
import Header, { type Theme } from './Header'
import StatusBar from './StatusBar'
import TabNav from './TabNav'
import WelcomeScreen from './WelcomeScreen'
import { TABS, type Tab } from './tabs'
import { useBanner } from './useBanner'
import { useDeskData } from './useDeskData'
import type { NewsTicker } from '../shared/types'
import SummaryStrip from '../features/home/SummaryStrip'
import NewsFeedPanel from '../features/news/NewsFeedPanel'
import NewsDetailModal from '../features/news/NewsDetailModal'
import NewsSummaryModal from '../features/news/NewsSummaryModal'
import KeywordPicker from '../features/news/KeywordPicker'
import NewsAssistant from '../features/news/NewsAssistant'
import NewsSections from '../features/news/NewsSections'
import { useNewsFeed } from '../features/news/useNewsFeed'
import { useStoryModals } from '../features/news/useStoryModals'
import { selectAnalysisStock } from '../features/analysis/selection'
import { useMorning } from '../features/morning/useMorning'
import { useWatchlist } from '../features/watchlist/useWatchlist'
import ReportDetailModal from '../features/brokerage/ReportDetailModal'
import { useBrokerage } from '../features/brokerage/useBrokerage'
import AlertToasts from '../features/monitor/AlertToasts'
import { useMonitor } from '../features/monitor/useMonitor'
import { useHistory } from '../features/history/useHistory'

const MorningPanel = lazy(() => import('../features/morning/MorningPanel'))
const AnalysisPanel = lazy(() => import('../features/analysis/AnalysisPanel'))
const ReportsPanel = lazy(() => import('../features/research/ReportsPanel'))
const MoversPanel = lazy(() => import('../features/movers/MoversPanel'))
const WatchlistPanel = lazy(() => import('../features/watchlist/WatchlistPanel'))
const MonitorPanel = lazy(() => import('../features/monitor/MonitorPanel'))
const HistoryPanel = lazy(() => import('../features/history/HistoryPanel'))

const TAB_IDS = TABS.map((t) => t.id)

// Layout and wiring only. Each tab's state and data loading lives in its
// feature folder under src/features.
const SCROLL_KEY = 'ari-desk-scroll'

function readScrollMap(): Record<string, number> {
  try {
    const parsed = JSON.parse(sessionStorage.getItem(SCROLL_KEY) || '{}')
    return parsed && typeof parsed === 'object' ? parsed : {}
  } catch {
    return {}
  }
}

export default function App() {
  // A refresh restores where the user was: the welcome screen only shows once
  // per browser tab, and the open tab and market come back. Theme is kept
  // across visits.
  const [enteredFlag, setEnteredFlag] = usePersistentState('ari-desk-entered', 'no', ['no', 'yes'])
  const entered = enteredFlag === 'yes'
  const [welcomeVisible, setWelcomeVisible] = useState(!entered)
  const [theme, setTheme] = usePersistentState<Theme>('ari-desk-theme', 'light', ['light', 'dark'], 'local')
  const [tab, setTab] = usePersistentState<Tab>('ari-desk-tab', 'home', TAB_IDS)
  const [market, setMarket] = usePersistentState<string>('ari-desk-market', 'ALL', ['ALL', 'INDIA', 'US'])
  // Nothing bumps this since Generate was removed; hooks still take it as a reload trigger.
  const refreshToken = 0
  const [keywordPickerOpen, setKeywordPickerOpen] = useState(false)

  const banner = useBanner()
  const { notify } = banner
  const desk = useDeskData(refreshToken, notify)
  const news = useNewsFeed({
    market, setMarket, status: desk.status, setStatus: desk.setStatus, refreshToken, notify,
  })
  const morning = useMorning(tab === 'morning', market, refreshToken, notify)
  const watchlist = useWatchlist(tab === 'watchlist' || tab === 'movers')
  const brokerage = useBrokerage({ notify })
  const history = useHistory(market, refreshToken)
  const monitor = useMonitor(notify)
  const stories = useStoryModals({
    market, notify, onViewed: history.setViewed, onOpenReport: brokerage.openReport,
  })

  function analyse(stock: NewsTicker) {
    selectAnalysisStock({
      symbol: stock.symbol,
      exchange: stock.exchange,
      name: stock.company_name,
      market: stock.market,
      query: '',
    })
    stories.closeStory()
    setTab('analysis')
  }

  monitor.opener.current = (newsId) => {
    stories.openStory(newsId)
    monitor.markStoryRead(newsId)
  }

  useEffect(() => {
    document.documentElement.dataset.theme = theme
  }, [theme])

  // Remember each tab's scroll position, so coming back to a tab (or reloading
  // the page) lands where you were. Panels remount on a tab switch, so the
  // position is restored after the new tab has rendered.
  const scrollByTab = useRef<Record<string, number>>(readScrollMap())
  const activeTab = useRef(tab)
  useEffect(() => {
    const onScroll = () => {
      scrollByTab.current[activeTab.current] = window.scrollY
      try { sessionStorage.setItem(SCROLL_KEY, JSON.stringify(scrollByTab.current)) } catch { /* optional */ }
    }
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => window.removeEventListener('scroll', onScroll)
  }, [])
  useLayoutEffect(() => {
    activeTab.current = tab
    const y = scrollByTab.current[tab] ?? 0
    window.scrollTo(0, y)
    // Data-backed tabs fill in a moment later; try again once they are taller.
    const timer = window.setTimeout(() => {
      if (activeTab.current === tab && Math.abs(window.scrollY - y) > 4) window.scrollTo(0, y)
    }, 400)
    return () => window.clearTimeout(timer)
  }, [tab])

  function enter() {
    setEnteredFlag('yes')
    window.setTimeout(
      () => setWelcomeVisible(false),
      window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 1050,
    )
  }

  // The home rating-change cards open Brokerage on "New buys & downgrades",
  // for the 7 days the cards count, from the top of the page.
  function openRatingChanges() {
    try {
      sessionStorage.setItem('ari-reports-view', 'changes')
      sessionStorage.removeItem('ari-changes-days')
    } catch { /* storage blocked: the tab still opens */ }
    scrollByTab.current.brokerage = 0
    setTab('brokerage')
  }

  const counts: Partial<Record<Tab, number>> = {
    news: news.feed.length,
    morning: morning.run?.items.length ?? 0,
    movers: desk.movers.length,
    watchlist: watchlist.quotes.length,
    monitor: monitor.unread,
    history: history.viewed.length,
  }

  return (
    <>
      {welcomeVisible && <WelcomeScreen leaving={entered} onEnter={enter} />}
      <div className={`app ${!entered ? 'app-behind-welcome' : 'app-entered'}`} aria-hidden={!entered}>
        <Header
          theme={theme}
          onThemeChange={setTheme}
          market={market}
          onMarketChange={news.changeMarket}
        />

        <StatusBar
          market={market}
          marketOpen={news.marketOpen}
          status={desk.status}
        />

        {banner.message && <div className={`banner banner-${banner.kind}`}>{banner.message}</div>}

        <TabNav active={tab} counts={counts} onChange={setTab} />

        <main key={tab} className="view-transition">
          {/* Tabs other than Home and News are downloaded when first opened. */}
          <Suspense fallback={<div className="panel loading">Loading…</div>}>
          {tab === 'home' ? (
            desk.loading && !desk.summary
              ? <div className="panel loading">Preparing briefing…</div>
              : (
                <SummaryStrip
                  summary={desk.summary}
                  onOpenNews={stories.openStory}
                  onGoTo={setTab}
                  onOpenRatingChanges={openRatingChanges}
                />
              )
          ) : tab === 'news' ? (
            <>
              <NewsAssistant
                market={market}
                aiEnabled={Boolean(desk.status?.llm_enabled)}
                onOpenStory={stories.openStory}
              />
              <NewsFeedPanel
                toolbar={(
                  <NewsSections
                    view={news.view}
                    onViewChange={news.changeView}
                    client={news.client}
                    limit={news.limit}
                    onLimitChange={news.setLimit}
                    onListChange={news.listChanged}
                    onGoToWatchlist={() => setTab('watchlist')}
                    notify={notify}
                  />
                )}
                newestFirst={news.view !== 'generic'}
                hideSearch={news.view !== 'generic'}
                emptyText={
                  news.view === 'tracked'
                    ? 'No stories yet for your Watchlist stocks in this window. New coverage is fetched every few minutes; try a longer range.'
                    : news.view === 'preferred'
                      ? 'No stories yet for your preferred stocks in this window. Add stocks above, or try a longer range; new coverage arrives by itself.'
                      : undefined
                }
                items={news.feed}
                onAnalyse={analyse}
                range={news.range}
                loading={news.feedLoading}
                live
                marketOpen={news.marketOpen}
                marketLabel={marketLabel(market)}
                market={market}
                lastUpdated={news.lastUpdated}
                liveBusy={news.liveBusy}
                query={news.query}
                keywords={news.keywords}
                onQueryChange={news.setQuery}
                onOpenKeywords={() => setKeywordPickerOpen(true)}
                onRangeChange={news.changeRange}
                onOpen={stories.openStory}
                onSummary={stories.openSummary}
                onLiveRefresh={news.refreshLive}
              />
            </>
          ) : tab === 'analysis' ? (
            <AnalysisPanel />
          ) : tab === 'morning' ? (
            <MorningPanel
              run={morning.run}
              loading={morning.loading}
              busy={morning.busy}
              market={market}
              onBuild={morning.build}
            />
          ) : tab === 'movers' ? (
            <MoversPanel
              movers={desk.movers}
              market={market}
              sourceKind={desk.status?.latest_ranking_kind ?? null}
              watchlist={watchlist}
            />
          ) : tab === 'watchlist' ? (
            <WatchlistPanel watchlist={watchlist} />
          ) : tab === 'monitor' ? (
            <MonitorPanel
              monitor={monitor}
              onOpenStory={stories.openStory}
            />
          ) : tab === 'brokerage' ? (
            <ReportsPanel />
          ) : (
            <HistoryPanel
              viewed={history.viewed}
              onOpenNews={stories.openStory}
            />
          )}
          </Suspense>
        </main>

        <footer>
          For research and information only. Not investment advice. Sentiment, impact, rankings
          and price estimates are AI judgements, not guarantees. Verify brokerage calls against the original report.
        </footer>

        <AlertToasts
          toasts={monitor.toasts}
          onDismiss={monitor.dismiss}
          onRead={(alert) => { stories.openStory(alert.news_id); monitor.markStoryRead(alert.news_id) }}
        />

        {keywordPickerOpen && (
          <KeywordPicker
            selected={news.keywords}
            onApply={news.setKeywords}
            onClose={() => setKeywordPickerOpen(false)}
          />
        )}
        {stories.summaryId !== null && (
          <NewsSummaryModal
            summary={stories.newsSummary}
            loading={stories.summaryLoading}
            onClose={stories.closeSummary}
            onOpenFull={stories.summaryToStory}
          />
        )}
        {stories.detailId !== null && (
          <NewsDetailModal
            story={stories.detail}
            loading={stories.detailLoading}
            error={stories.detailError}
            onClose={stories.closeStory}
            onAnalyse={analyse}
          />
        )}
        {brokerage.reportId !== null && (
          <ReportDetailModal
            report={brokerage.reportDetail}
            onClose={brokerage.closeReport}
          />
        )}
      </div>
    </>
  )
}
