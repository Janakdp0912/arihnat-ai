const KEY = 'ari-desk-client'

function randomId(): string {
  if (typeof crypto.randomUUID === 'function') return crypto.randomUUID()
  const bytes = new Uint8Array(16)
  crypto.getRandomValues(bytes)
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')
}

/** A random id for this browser. There is no login: it keys the Preferred News list. */
export function clientId(): string {
  try {
    let id = localStorage.getItem(KEY)
    if (!id || !/^[A-Za-z0-9_-]{8,64}$/.test(id)) {
      id = randomId()
      localStorage.setItem(KEY, id)
    }
    return id
  } catch {
    return 'no-storage-browser'
  }
}
