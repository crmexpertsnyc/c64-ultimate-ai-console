import { useCallback, useEffect, useRef, useState } from 'react'
import type { RefObject } from 'react'
import { Remainder, mouse } from '../services/mouseSocket'
import type { MouseButtonName } from '../services/mouseSocket'

const BUTTONS: Record<number, MouseButtonName> = { 0: 'left', 1: 'middle', 2: 'right' }

export const canCaptureMouse = typeof Element !== 'undefined' && 'requestPointerLock' in Element.prototype
  && matchMedia('(any-pointer: fine)').matches

/**
 * Hands this computer's mouse to the C64: while captured (pointer lock), moves, buttons and the wheel go to the
 * C64 until Esc is pressed. `scale` = C64 steps per screen pixel.
 */
export function useMouseCapture(ref: RefObject<HTMLElement | null>, scale: () => number) {
  const [captured, setCaptured] = useState(false)
  const scaleRef = useRef(scale)
  scaleRef.current = scale

  const capture = useCallback(async () => {
    try {
      await ref.current?.requestPointerLock()
      return true
    } catch {
      return false      // refused: browsers block it for a second after Esc
    }
  }, [ref])

  useEffect(() => {
    const onChange = () => setCaptured(!!ref.current && document.pointerLockElement === ref.current)
    document.addEventListener('pointerlockchange', onChange)
    return () => {
      document.removeEventListener('pointerlockchange', onChange)
    }
  }, [ref])

  useEffect(() => {
    if (!captured) return
    const x = new Remainder(), y = new Remainder(), wheel = new Remainder()
    const held = new Set<MouseButtonName>()
    const move = (e: MouseEvent) => {
      const s = scaleRef.current()
      mouse.move(x.take(e.movementX * s), y.take(e.movementY * s))
    }
    const down = (e: MouseEvent) => {
      const b = BUTTONS[e.button]
      if (!b) return
      e.preventDefault()
      held.add(b)
      mouse.button('press', b)
    }
    const up = (e: MouseEvent) => {
      const b = BUTTONS[e.button]
      if (b && held.delete(b)) mouse.button('release', b)
    }
    const turn = (e: WheelEvent) => {
      e.preventDefault()
      mouse.wheel(wheel.take(-e.deltaY / (e.deltaMode === WheelEvent.DOM_DELTA_PIXEL ? 100 : 3)))
    }
    const menu = (e: Event) => e.preventDefault()
    document.addEventListener('mousemove', move)
    document.addEventListener('mousedown', down)
    document.addEventListener('mouseup', up)
    document.addEventListener('wheel', turn, { passive: false })
    document.addEventListener('contextmenu', menu)
    return () => {
      document.removeEventListener('mousemove', move)
      document.removeEventListener('mousedown', down)
      document.removeEventListener('mouseup', up)
      document.removeEventListener('wheel', turn)
      document.removeEventListener('contextmenu', menu)
      held.forEach((b) => mouse.button('release', b))
    }
  }, [captured])

  return { captured, capture }
}
