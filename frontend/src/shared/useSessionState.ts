import { useEffect, useState } from 'react'

/**
 * useState that is kept in sessionStorage (this browser tab only), so a panel
 * that is unmounted when you switch tabs, or the whole page on refresh, comes
 * back exactly as you left it. Values must be JSON-serialisable.
 */
export function useSessionState<T>(key: string, initial: T) {
  const [value, setValue] = useState<T>(() => {
    try {
      const raw = sessionStorage.getItem(key)
      return raw === null ? initial : (JSON.parse(raw) as T)
    } catch {
      return initial
    }
  })
  useEffect(() => {
    try {
      sessionStorage.setItem(key, JSON.stringify(value))
    } catch {
      // Storage can be unavailable (private mode); the in-memory value still works.
    }
  }, [key, value])
  return [value, setValue] as const
}
