export type Theme = 'light' | 'dark'

interface Props {
  theme: Theme
  onThemeChange: (theme: Theme) => void
  market: string
  onMarketChange: (market: string) => void
}

export default function Header({ theme, onThemeChange, market, onMarketChange }: Props) {
  return (
    <header className="topbar">
      <div className="brand">
        <img
          className="brand-logo"
          src="/branding/arihant-logo-hd.png"
          width="1950"
          height="520"
          alt="Arihant Capital — Generating Wealth"
        />
        <div>
          <h1>Arihant Desk</h1>
          <p>AI stock news &amp; brokerage signals</p>
        </div>
      </div>
      <div className="topbar-right">
        <div className="theme-switch" aria-label="Theme">
          <button
            className={theme === 'light' ? 'active' : ''}
            onClick={() => onThemeChange('light')}
            title="Light theme"
            aria-label="Light theme"
          >
            <span aria-hidden="true">☀</span>
          </button>
          <button
            className={theme === 'dark' ? 'active' : ''}
            onClick={() => onThemeChange('dark')}
            title="Dark theme"
            aria-label="Dark theme"
          >
            <span aria-hidden="true">☾</span>
          </button>
        </div>
        <label className="market-select">
          <span>Market</span>
          <select value={market} onChange={(e) => onMarketChange(e.target.value)}>
            <option value="ALL">All markets</option>
            <option value="INDIA">India · NSE/BSE</option>
            <option value="US">US · NYSE/NASDAQ</option>
          </select>
        </label>
      </div>
    </header>
  )
}
