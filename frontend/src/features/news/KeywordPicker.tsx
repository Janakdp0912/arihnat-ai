import { useEffect, useState } from 'react'
import { KEYWORD_CATEGORIES } from './categories'

/** Special pick that means "no category filter — show every story". */
const ALL_NEWS = 'All news'

interface Props {
  selected: string[]
  onApply: (values: string[]) => void
  onClose: () => void
}

export default function KeywordPicker({ selected, onApply, onClose }: Props) {
  const [draft, setDraft] = useState<string[]>(selected)
  const [query, setQuery] = useState('')

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const needle = query.trim().toLowerCase()
  const categories = needle
    ? KEYWORD_CATEGORIES.filter((category) => category.toLowerCase().includes(needle))
    : KEYWORD_CATEGORIES

  const isAll = draft.includes(ALL_NEWS)

  function toggle(category: string) {
    setDraft((current) => {
      let next = current.includes(ALL_NEWS) ? current.filter((c) => c !== ALL_NEWS) : current
      if (category === ALL_NEWS) {
        return [ALL_NEWS]
      }
      return next.includes(category)
        ? next.filter((value) => value !== category)
        : [...next, category]
    })
  }

  // "All news" means no filter at all.
  const keywords = isAll ? [] : draft

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal keyword-modal" onClick={(event) => event.stopPropagation()}>
        <button className="modal-close" onClick={onClose} aria-label="Close">×</button>
        <div className="modal-head">
          <span className="eyebrow">CATEGORY FILTER</span>
          <h2>Choose categories</h2>
          <p className="muted">
            Stories match <strong>any</strong> selected category. Pick “All news” to see
            everything, or choose the types you care about (buyback, earnings, merger, policy,
            and more). Use Clear all to remove every selection.
          </p>
        </div>

        <input
          className="search keyword-search"
          placeholder={`Search ${KEYWORD_CATEGORIES.length} categories…`}
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          autoFocus
        />

        <div className="keyword-grid">
          <button
            type="button"
            key={ALL_NEWS}
            className={`keyword-toggle ${isAll ? 'on' : ''} keyword-all`}
            onClick={() => toggle(ALL_NEWS)}
            aria-pressed={isAll}
          >
            <span className="keyword-mark">{isAll ? '✓' : '+'}</span>
            {ALL_NEWS}
          </button>
          {categories.map((category) => {
            const active = draft.includes(category)
            return (
              <button
                type="button"
                key={category}
                className={`keyword-toggle ${active ? 'on' : ''}`}
                onClick={() => toggle(category)}
                aria-pressed={active}
              >
                <span className="keyword-mark">{active ? '✓' : '+'}</span>
                {category}
              </button>
            )
          })}
          {categories.length === 0 && (
            <p className="muted keyword-none">No category matches “{query}”.</p>
          )}
        </div>

        <div className="keyword-foot">
          <span className="muted">
            {keywords.length === 0
              ? 'No categories selected — showing all news.'
              : `${keywords.length} selected`}
          </span>
          <div className="keyword-actions">
            <button className="btn btn-ghost" onClick={() => setDraft([])}>Clear all</button>
            <button
              className="btn btn-primary"
              onClick={() => { onApply(keywords); onClose() }}
            >
              Apply{keywords.length ? ` (${keywords.length})` : ''}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
