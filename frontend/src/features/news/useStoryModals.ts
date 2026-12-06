import { useEffect, useState } from 'react'
import { api } from '../../shared/api'
import type { NewsStory, NewsSummary, ViewedNews } from '../../shared/types'
import type { Notify } from '../../app/useBanner'

interface Options {
  market: string
  notify: Notify
  onViewed: (list: ViewedNews[]) => void
  // Feed ids below zero are brokerage reports, which open their own modal.
  onOpenReport: (reportId: number) => void
}

// The full-story modal and the short Summary modal opened from any feed card.
export function useStoryModals({ market, notify, onViewed, onOpenReport }: Options) {
  const [detailId, setDetailId] = useState<number | null>(null)
  const [detail, setDetail] = useState<NewsStory | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [detailError, setDetailError] = useState('')
  const [summaryId, setSummaryId] = useState<number | null>(null)
  const [newsSummary, setNewsSummary] = useState<NewsSummary | null>(null)
  const [summaryLoading, setSummaryLoading] = useState(false)

  useEffect(() => {
    if (detailId === null) return
    let active = true
    setDetailLoading(true)
    setDetail(null)
    setDetailError('')
    api.newsStory(detailId)
      .then((value) => { if (active) setDetail(value) })
      .catch((error) => { if (active) setDetailError((error as Error).message) })
      .finally(() => { if (active) setDetailLoading(false) })
    return () => { active = false }
  }, [detailId])

  // While the publisher's article is being read (first open), refresh the
  // story a few times so the summary rewritten from the full text appears.
  const [polls, setPolls] = useState(0)
  useEffect(() => { setPolls(0) }, [detailId])
  useEffect(() => {
    if (detailId === null || !detail || polls >= 3) return
    if (detail.article_status !== 'reading' && !detail.ai_pending) return
    const id = detailId
    const timer = window.setTimeout(() => {
      api.newsStory(id)
        .then((value) => { setDetail((current) => (current && current.news.id === id ? value : current)) })
        .catch(() => { /* keep showing what we have */ })
        .finally(() => setPolls((n) => n + 1))
    }, 12000)
    return () => window.clearTimeout(timer)
  }, [detailId, detail, polls])

  // Opening a story records it in History automatically.
  useEffect(() => {
    if (detailId === null) return
    let active = true
    api.markViewed(detailId)
      .then(() => api.viewedNews(market))
      .then((list) => { if (active) onViewed(list) })
      .catch(() => { /* viewing history must not block reading the story */ })
    return () => { active = false }
    // onViewed is a stable state setter.
  }, [detailId, market])

  // The per-card Summary action: a short, stock-focused read from stored signals.
  useEffect(() => {
    if (summaryId === null) return
    let active = true
    setSummaryLoading(true)
    setNewsSummary(null)
    api.newsSummary(summaryId)
      .then((value) => { if (active) setNewsSummary(value) })
      .catch((error) => {
        if (!active) return
        notify((error as Error).message, 'error')
        setSummaryId(null)
      })
      .finally(() => { if (active) setSummaryLoading(false) })
    return () => { active = false }
  }, [summaryId, notify])

  function openStory(id: number) {
    if (id < 0) onOpenReport(-id)
    else setDetailId(id)
  }

  function openSummary(id: number) {
    if (id < 0) {
      onOpenReport(-id)
      return
    }
    setSummaryId(id)
    // Reading the summary counts as opening the story.
    api.markViewed(id)
      .then(() => api.viewedNews(market))
      .then(onViewed)
      .catch(() => { /* viewing history is optional */ })
  }

  return {
    detailId, detail, detailLoading, detailError,
    summaryId, newsSummary, summaryLoading,
    openStory, openSummary,
    closeStory: () => setDetailId(null),
    closeSummary: () => setSummaryId(null),
    summaryToStory: (id: number) => { setSummaryId(null); setDetailId(id) },
  }
}
