interface Props {
  leaving: boolean
  onEnter: () => void
}

export default function WelcomeScreen({ leaving, onEnter }: Props) {
  return (
    <div className={`welcome-screen ${leaving ? 'welcome-leaving' : ''}`}>
      <div className="welcome-glow welcome-glow-one" aria-hidden="true" />
      <div className="welcome-glow welcome-glow-two" aria-hidden="true" />
      <div className="welcome-portal" aria-hidden="true">
        <div className="welcome-orbit welcome-orbit-one" />
        <div className="welcome-orbit welcome-orbit-two" />
        <div className="welcome-core" />
        <span className="welcome-orbit-label welcome-label-news">News</span>
        <span className="welcome-orbit-label welcome-label-signals">Signals</span>
        <span className="welcome-orbit-label welcome-label-research">Research</span>
        <span className="welcome-orbit-label welcome-label-markets">Markets</span>
      </div>
      <div className="welcome-content">
        <span className="welcome-kicker">Your market, in focus</span>
        <img className="welcome-logo" src="/branding/arihant-logo-hd.png" width="1950" height="520" alt="Arihant Capital" />
        <h1>Arihant Desk</h1>
        <p>News, signals, and the stories behind the market.</p>
        <button
          className="welcome-tap"
          type="button"
          onClick={onEnter}
          aria-label="Tap to enter Arihant Desk"
          disabled={leaving}
        >
          TAP
        </button>
        <span className="welcome-hint">Tap to enter</span>
      </div>
      <div className="welcome-footer">MARKET INTELLIGENCE · INDIA &amp; US</div>
      <div className="welcome-flash" aria-hidden="true" />
    </div>
  )
}
