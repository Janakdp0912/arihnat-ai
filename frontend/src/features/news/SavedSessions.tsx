import { useCallback, useEffect, useState } from 'react'
import type { LiveSessionDetail, LiveSessionSnapshot } from '../../shared/types'
import { api, formatDate } from '../../shared/api'

interface Props {
  market: string
  onOpenNews: (id: number) => void
}

export default function SavedSessions({ market, onOpenNews }: Props) {
  const [open, setOpen] = useState(false)
  const [list, setList] = useState<LiveSessionSnapshot[]>([])
  const [loading, setLoading] = useState(false)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [detail, setDetail] = useState<LiveSessionDetail | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      setList(await api.liveSessions(market, 30))
    } catch (error) {
      setMessage((error as Error).message)
    } finally {
      setLoading(false)
    }
  }, [market])

  useEffect(() => {
    setDetail(null)
    setMessage('')
    void load()
  }, [load])

  async function saveNow() {
    setBusy(true)
    setMessage('')
    try {
      const result = await api.saveLiveSession(market)
      if (!result.saved) {
        setMessage(result.message || 'No live-session stories to save yet.')
      } else {
        setMessage(result.created ? 'Session saved.' : 'This session was already saved.')
        await load()
        if (result.id) setDetail(await api.liveSessionDetail(result.id))
      }
    } catch (error) {
      setMessage((error as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function openSnapshot(id: number) {
    setMessage('')
    try {
      setDetail(await api.liveSessionDetail(id))
    } catch (error) {
      setMessage((error as Error).message)
    }
  }

  return (
    <section className="saved-sessions">
      <div className="saved-sessions-bar">
        <button className="btn btn-small" onClick={() => setOpen((value) => !value)}>
          🔖 Saved sessions <span className="saved-count">{list.length}</span>
        </button>
        <button className="btn btn-small" onClick={saveNow} disabled={busy}>
          {busy ? 'Saving…' : '＋ Save this session'}
        </button>
      </div>
      {message && <p className="saved-message">{message}</p>}
      {open && (
        <div className="saved-sessions-body">
          {loading ? (
            <p className="muted">Loading saved sessions…</p>
          ) : list.length === 0 ? (
            <p className="muted">No saved sessions yet. They are saved automatically at market close.</p>
          ) : (
            <div className="saved-sessions-list">
              {list.map((snapshot) => (
                <button
                  key={snapshot.id}
                  className={`saved-session-item ${detail?.id === snapshot.id ? 'active' : ''}`}
                  onClick={() => openSnapshot(snapshot.id)}
                >
                  <strong>{snapshot.label}</strong>
                  <span>{snapshot.count} stories · {formatDate(snapshot.closed_at, snapshot.market)}</span>
                </button>
              ))}
            </div>
          )}
          {detail && (
            <div className="saved-session-detail">
              <div className="saved-session-detail-head">
                <h4>{detail.label}</h4>
                <span className="muted">{detail.count} stories</span>
              </div>
              <div className="saved-session-stories">
                {detail.items.map((item) => (
                  <button key={item.id} className="saved-story" onClick={() => onOpenNews(item.id)}>
                    <span className="news-source">{item.source_name}</span>
                    <span className="saved-story-title">{item.title}</span>
                    <span className="muted">{formatDate(item.published_at, item.market)}</span>
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  )
}
