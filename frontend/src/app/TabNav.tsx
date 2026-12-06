import { TABS, type Tab } from './tabs'

interface Props {
  active: Tab
  counts: Partial<Record<Tab, number>>
  onChange: (tab: Tab) => void
}

export default function TabNav({ active, counts, onChange }: Props) {
  return (
    <nav className="tabs" aria-label="Sections">
      {TABS.map((tab) => (
        <button
          key={tab.id}
          className={`tab ${active === tab.id ? 'tab-active' : ''}`}
          onClick={() => onChange(tab.id)}
          title={tab.title}
          aria-current={active === tab.id ? 'page' : undefined}
        >
          {tab.label}
          {counts[tab.id] !== undefined && <span className="tab-count">{counts[tab.id]}</span>}
        </button>
      ))}
    </nav>
  )
}
