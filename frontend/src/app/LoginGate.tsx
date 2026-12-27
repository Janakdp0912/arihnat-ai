import { useEffect, useState, type FormEvent, type ReactNode } from 'react'

// Asks for the desk password before the app loads, when the server has one set.
export default function LoginGate({ children }: { children: ReactNode }) {
  const [state, setState] = useState<'checking' | 'login' | 'ready'>('checking')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    fetch('/api/auth/session')
      .then((response) => response.json())
      .then((session: { ok: boolean }) => setState(session.ok ? 'ready' : 'login'))
      // Server unreachable: let the app show its own connection errors.
      .catch(() => setState('ready'))
  }, [])

  async function submit(event: FormEvent) {
    event.preventDefault()
    setError('')
    const response = await fetch('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ password }),
    }).catch(() => null)
    if (response?.ok) setState('ready')
    else setError((await response?.json().catch(() => null))?.detail || 'Could not reach the server.')
  }

  if (state === 'checking') return null
  if (state === 'ready') return <>{children}</>
  return (
    <main className="login-page">
      <form className="panel login-box" onSubmit={submit}>
        <h2>Arihant Desk</h2>
        <label htmlFor="desk-password">Password</label>
        <input
          id="desk-password" className="search" type="password" autoFocus autoComplete="current-password"
          value={password} onChange={(e) => setPassword(e.target.value)}
        />
        {error && <p className="wl-error" role="alert">{error}</p>}
        <button className="btn btn-primary" type="submit" disabled={!password}>Log in</button>
      </form>
    </main>
  )
}
