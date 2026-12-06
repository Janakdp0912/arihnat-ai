import { useEffect } from 'react'
import { formatDate } from '../../shared/api'
import type { MonitorAlert } from '../../shared/types'

const SHOW_MS = 25_000

interface Props {
  toasts: MonitorAlert[]
  onRead: (alert: MonitorAlert) => void
  onDismiss: (id: number) => void
}

function Toast({ alert, onRead, onDismiss }: { alert: MonitorAlert; onRead: Props['onRead']; onDismiss: Props['onDismiss'] }) {
  useEffect(() => {
    const timer = window.setTimeout(() => onDismiss(alert.id), SHOW_MS)
    return () => window.clearTimeout(timer)
  }, [alert.id, onDismiss])
  return (
    <div className="monitor-toast" role="alert">
      <div className="monitor-toast-head">
        <span className="monitor-toast-stock">
          <span className="monitor-dot" aria-hidden="true" />
          {alert.stock.name}
        </span>
        <button type="button" className="monitor-toast-x" aria-label="Dismiss" onClick={() => onDismiss(alert.id)}>×</button>
      </div>
      <p className="monitor-toast-title">{alert.title}</p>
      <div className="monitor-toast-foot">
        <span className="muted">
          {alert.source_name}{alert.published_at ? ` · ${formatDate(alert.published_at)}` : ''}
        </span>
        <button type="button" className="btn btn-primary btn-small" onClick={() => onRead(alert)}>Read news</button>
      </div>
    </div>
  )
}

// New-story pop-ups for the stocks the user follows, shown over any tab.
export default function AlertToasts({ toasts, onRead, onDismiss }: Props) {
  if (!toasts.length) return null
  return (
    <div className="monitor-toasts" aria-live="polite">
      {toasts.map((alert) => <Toast key={alert.id} alert={alert} onRead={onRead} onDismiss={onDismiss} />)}
    </div>
  )
}
