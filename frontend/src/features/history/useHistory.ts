import { useEffect, useState } from 'react'
import { api } from '../../shared/api'
import type { ViewedNews } from '../../shared/types'

// Recently opened stories for the selected market.
export function useHistory(market: string, refreshToken: number) {
  const [viewed, setViewed] = useState<ViewedNews[]>([])

  useEffect(() => {
    let active = true
    api.viewedNews(market)
      .then((list) => { if (active) setViewed(list) })
      .catch(() => { /* viewed history is optional */ })
    return () => { active = false }
  }, [refreshToken, market])

  return { viewed, setViewed }
}
