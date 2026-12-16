import { useEffect } from 'react'
import type { RefObject } from 'react'

/** While `open`, calls `onClose` on a press or focus outside `ref`, or on Escape. */
export function useClickAway(ref: RefObject<HTMLElement | null>, open: boolean, onClose: () => void) {
  useEffect(() => {
    if (!open) return
    const outside = (target: EventTarget | null) => !(target instanceof Node) || !ref.current?.contains(target)
    const press = (e: PointerEvent) => { if (outside(e.target)) onClose() }
    const focus = (e: FocusEvent) => { if (outside(e.target)) onClose() }
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('pointerdown', press)
    document.addEventListener('focusin', focus)
    document.addEventListener('keydown', key)
    return () => {
      document.removeEventListener('pointerdown', press)
      document.removeEventListener('focusin', focus)
      document.removeEventListener('keydown', key)
    }
  }, [ref, open, onClose])
}
