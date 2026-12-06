import { useEffect, useState } from 'react'

// useState that survives a page refresh. sessionStorage lasts for this browser
// tab only; localStorage lasts across visits.
export function usePersistentState<T extends string>(
  key: string,
  fallback: T,
  allowed: readonly T[],
  storage: 'session' | 'local' = 'session',
) {
  const store = storage === 'local' ? localStorage : sessionStorage
  const [value, setValue] = useState<T>(() => {
    try {
      const saved = store.getItem(key) as T | null
      return saved && allowed.includes(saved) ? saved : fallback
    } catch {
      return fallback
    }
  })
  useEffect(() => {
    try {
      store.setItem(key, value)
    } catch {
      // Storage can be unavailable (private mode); the in-memory value still works.
    }
  }, [key, value, store])
  return [value, setValue] as const
}
