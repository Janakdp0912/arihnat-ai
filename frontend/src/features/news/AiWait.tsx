import { useEffect, useState } from 'react'

const SLOW_AFTER = 25 // seconds

interface Props {
  title: string
  detail: string
}

/** Shown while the AI is working, so the reader knows an answer is on its way. */
export default function AiWait({ title, detail }: Props) {
  const [seconds, setSeconds] = useState(0)
  useEffect(() => {
    const timer = window.setInterval(() => setSeconds((n) => n + 1), 1000)
    return () => window.clearInterval(timer)
  }, [])
  const slow = seconds >= SLOW_AFTER

  return (
    <div className="ai-wait">
      <div className="ai-wait-head">
        <span className="ai-wait-spinner" aria-hidden="true" />
        <div role="status">
          <strong>{title}</strong>
          <span>
            {slow
              ? 'This is taking longer than usual. You can close the story and open it again shortly.'
              : detail}
          </span>
        </div>
        <span className="ai-wait-time" aria-hidden="true">{seconds}s</span>
      </div>
      <div className="ai-wait-lines" aria-hidden="true"><i /><i /><i /></div>
    </div>
  )
}
