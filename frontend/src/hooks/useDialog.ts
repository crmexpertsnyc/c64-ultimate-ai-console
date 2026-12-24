import { useEffect, useRef } from 'react'
import { nextFocus } from '../services/focus'

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])'

/** Keeps the keyboard inside an open dialog and gives the focus back when it closes. Put the ref on the dialog. */
export function useDialog<T extends HTMLElement = HTMLDivElement>(open: boolean, onClose?: () => void) {
  const ref = useRef<T>(null)
  const close = useRef(onClose)
  close.current = onClose
  useEffect(() => {
    const box = ref.current
    if (!open || !box) return
    const before = document.activeElement as HTMLElement | null
    const inside = () => [...box.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((e) => e.offsetParent !== null || e === document.activeElement)
    if (!box.contains(before)) {
      if (!box.hasAttribute('tabindex')) box.tabIndex = -1
      box.focus({ preventScroll: true })
    }
    const onKey = (e: KeyboardEvent) => {
      // only the dialog on top answers: a dialog opened from this one is later in the page
      const top = [...document.querySelectorAll('[data-dialog]')].pop()
      if (top && top !== box) return
      if (e.key === 'Escape' && close.current) { e.stopPropagation(); close.current(); return }
      if (e.key !== 'Tab') return
      const all = inside()
      const to = nextFocus(all.length, all.indexOf(document.activeElement as HTMLElement), e.shiftKey)
      if (to === null) return
      e.preventDefault()
      if (to < 0) box.focus()
      else all[to].focus()
    }
    box.setAttribute('data-dialog', '')
    window.addEventListener('keydown', onKey, true)
    return () => {
      window.removeEventListener('keydown', onKey, true)
      if (before?.isConnected) before.focus({ preventScroll: true })
    }
  }, [open])
  return ref
}
