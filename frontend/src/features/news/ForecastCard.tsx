import { useEffect, useState } from 'react'
import AiWait from './AiWait'
import { api } from '../../shared/api'
import type { Forecast, NewsTicker } from '../../shared/types'

const CALL = {
  up: { icon: '▲', title: 'Likely to rise', tone: 'up' },
  down: { icon: '▼', title: 'Likely to fall', tone: 'down' },
  unclear: { icon: '◆', title: 'No clear direction', tone: 'flat' },
}

const span = (n: number) => (n === 1 ? 'one trading day' : `${n} trading days`)
const when = (n: number) => (n === 1 ? 'in the next trading day' : `within ${n} trading days`)

// The chance is limited to 50-70, so the words stay modest.
const sureness = (chance: number) =>
  chance <= 54 ? 'Close to a coin toss' : chance <= 60 ? 'A slight lean' : 'A fair lean'

interface Props {
  newsId: number
  stock: NewsTicker
  /** Load at once (the story's first stock); others wait for a click, as each costs an AI call. */
  auto: boolean
}

export default function ForecastCard({ newsId, stock, auto }: Props) {
  const [wanted, setWanted] = useState(auto)
  const [value, setValue] = useState<Forecast | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    if (!wanted) return
    let active = true
    setError('')
    setValue(null)
    api.priceForecast(newsId, stock)
      .then((result) => { if (active) setValue(result) })
      .catch((e) => { if (active) setError((e as Error).message) })
    return () => { active = false }
  }, [wanted, newsId, stock.symbol, stock.exchange, attempt])

  if (!wanted) {
    return (
      <button type="button" className="btn btn-ghost btn-small" onClick={() => setWanted(true)}>
        Predict price impact
      </button>
    )
  }
  if (error || (value && value.status !== 'ok')) {
    return (
      <p className="muted forecast-note">
        {error || value?.note}{' '}
        {(error || value?.status === 'pending') && (
          <button type="button" className="btn btn-ghost btn-small" onClick={() => setAttempt((n) => n + 1)}>Try again</button>
        )}
      </p>
    )
  }
  if (!value) {
    return (
      <AiWait
        title="AI is analyzing this news…"
        detail="Please wait a few seconds. It is weighing the news, past prices and the market."
      />
    )
  }

  const call = CALL[value.direction]
  const { history, record } = value
  const directed = value.direction !== 'unclear'
  const sizes = [Math.abs(value.low ?? 0), Math.abs(value.high ?? 0)]
  const groups = [
    { title: 'Could push the price up', tone: 'up', items: value.factors.filter((f) => f.effect === 'up') },
    { title: 'Could push the price down', tone: 'down', items: value.factors.filter((f) => f.effect === 'down') },
    { title: 'What the AI looked at', tone: 'flat', items: value.factors.filter((f) => !f.effect) },
  ]
  // The side that supports the call is read first.
  if (value.direction === 'down') [groups[0], groups[1]] = [groups[1], groups[0]]

  return (
    <div className="forecast">
      <div className={`forecast-verdict ${call.tone}`}>
        <span className="forecast-icon" aria-hidden="true">{call.icon}</span>
        <div>
          <strong>{call.title}</strong>
          <span>
            {directed
              ? `by about ${Math.min(...sizes)}% to ${Math.max(...sizes)}%, ${when(value.horizon_days)}`
              : 'This news alone does not point either way'}
          </span>
        </div>
      </div>

      {!directed && (
        <p className="forecast-usual">
          <span>Usual movement of this stock</span>
          <strong>About {history.median_move}% up or down in {span(value.horizon_days)}</strong>
          <small>Taken from its past prices. It is how much the share normally moves, not a prediction from this news.</small>
        </p>
      )}

      <p className="forecast-why">{value.impact}</p>

      {directed && value.chance !== null && (
        <div className="forecast-sure">
          <div>
            <span>How sure is the AI?</span>
            <strong>{sureness(value.chance)} · {value.chance} in 100</strong>
          </div>
          <div className="forecast-meter" role="img" aria-label={`${value.chance} out of 100`}>
            <span className={call.tone} style={{ width: `${value.chance}%` }} />
            <i title="50 = a coin toss" />
          </div>
        </div>
      )}

      <div className="forecast-sides">
        {groups.filter((g) => g.items.length > 0).map((g) => (
          <section key={g.title} className={g.tone}>
            <h4>{g.title}</h4>
            <ul>{g.items.map((f) => <li key={f.text}>{f.text}</li>)}</ul>
          </section>
        ))}
      </div>

      {value.risk && <p className="forecast-risk"><strong>⚠ Could be wrong if:</strong> {value.risk}</p>}

      {value.outcome_pct !== null && (
        <p className="forecast-risk"><strong>What happened:</strong> the price moved {value.outcome_pct > 0 ? '+' : ''}{value.outcome_pct}%.</p>
      )}

      <details className="forecast-more">
        <summary>How we worked this out</summary>
        <p>
          Over {span(value.horizon_days)}, this stock closed higher {history.up_share}% of the time and
          typically moved {history.median_move}% either way ({history.samples} past periods).
          {directed && ' The percentage range comes from these past moves, not from the AI.'}
        </p>
        <p>Price when this was made: ₹{value.base_price.toLocaleString('en-IN')}.</p>
      </details>

      <p className="forecast-foot">
        An estimate, not advice.{' '}
        {record.scored > 0
          ? `So far ${record.right} of ${record.scored} past forecasts were right.`
          : 'Accuracy is not known yet.'}
      </p>
    </div>
  )
}
