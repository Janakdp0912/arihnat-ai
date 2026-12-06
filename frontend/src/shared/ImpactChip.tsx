import type { Impact } from './types'

interface Props {
  impact: Impact | undefined
  /** True while the AI has not read the story yet. */
  pending?: boolean
  compact?: boolean
}

const TITLE = 'The AI’s rating of how large a price reaction this news could cause. '
  + 'A judgement from the story, not a forecast or a probability.'

// The AI-rated likely price impact (high / medium / low). There are no
// percentages: nothing here is a calibrated probability.
export default function ImpactChip({ impact, pending, compact }: Props) {
  if (pending) {
    return (
      <span className="chip impact-chip impact-pending" title="The AI has not read this story yet">
        AI reading…
      </span>
    )
  }
  if (!impact) return null
  return (
    <span className={`chip impact-chip impact-${impact}`} title={TITLE}>
      {compact ? impact : `${impact} impact`}
    </span>
  )
}
