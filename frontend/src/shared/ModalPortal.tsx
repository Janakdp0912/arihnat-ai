import { createPortal } from 'react-dom'
import type { ReactNode } from 'react'

// Render a modal at the top of the app instead of inside the panel that opened
// it. Glass panels use backdrop-filter, which turns `position: fixed` into
// "fixed to the panel": the overlay then covers only the panel and scrolling
// breaks. Mounted in .app so the app's own styles still apply.
export default function ModalPortal({ children }: { children: ReactNode }) {
  const root = document.querySelector('.app') ?? document.body
  return createPortal(children, root)
}
