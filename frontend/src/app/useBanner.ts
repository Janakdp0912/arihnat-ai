import { useCallback, useState } from 'react'

export type BannerKind = 'info' | 'error'
export type Notify = (text: string, kind?: BannerKind) => void

// The single status banner under the header. Every feature reports through
// `notify` instead of owning its own message state.
export function useBanner() {
  const [message, setMessage] = useState('')
  const [kind, setKind] = useState<BannerKind>('info')
  const notify = useCallback<Notify>((text, nextKind = 'info') => {
    setMessage(text)
    setKind(nextKind)
  }, [])
  return { message, kind, notify }
}
