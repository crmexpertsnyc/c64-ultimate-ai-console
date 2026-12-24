/**
 * This computer's keyboard as a C64 keyboard, by what the keys print: " is SHIFT+2 on the C64, : needs no SHIFT.
 * Ctrl is the Commodore key (so Ctrl+C is C=+C, "copy" in GEOS) and Tab is CTRL, as in the VICE emulator.
 *
 * Only the newest key is held. Fast typists press the next key before letting go of the last one, and a C64
 * misses letters when two are down together.
 */
export interface KeyLike {
  key: string
  code: string
  repeat?: boolean
  shiftKey: boolean
  ctrlKey: boolean
  altKey: boolean
  metaKey: boolean
  getModifierState?: (name: string) => boolean
}

const NAMED: Record<string, string> = {
  Enter: 'return', Backspace: 'inst_del', Delete: 'inst_del', Home: 'clr_home', Escape: 'run_stop', End: 'run_stop',
  ' ': 'space', '+': 'plus', '`': 'arrow_left', '\\': 'pound', F1: 'f1', F3: 'f3', F5: 'f5', F7: 'f7',
}
// These bring their own SHIFT where the C64 needs one.
const FIXED: Record<string, string> = {
  ArrowUp: 'cursor_up', ArrowDown: 'cursor_down', ArrowLeft: 'cursor_left', ArrowRight: 'cursor_right',
  F2: 'f2', F4: 'f4', F6: 'f6', F8: 'f8', Insert: 'insert',
}
const TYPED = /^[0-9!"#$%&'()\-.,:;=/@*£^_<>?[\]]$/

export class C64Keys {
  private active: { code: string; combo: string } | null = null
  private ctrl = false        // Tab
  private last = ''

  /** Handles a key event. `state` is what to hold now (null = no change), `used` = keep it from the browser. */
  event(e: KeyLike, down: boolean): { state: string | null; used: boolean } {
    const altGr = !!e.getModifierState?.('AltGraph')
    const shift = e.shiftKey, commodore = e.ctrlKey && !altGr
    if (e.metaKey || e.key === 'Meta') return { state: this.clear(), used: false }
    if (e.code === 'Tab') {
      this.ctrl = down
      return this.result(shift, commodore, true)
    }
    if (['Shift', 'Control', 'Alt', 'AltGraph'].includes(e.key)) return this.result(shift, commodore, true)
    if (!down) {
      if (this.active?.code === e.code) this.active = null
      return this.result(shift, commodore, true)
    }
    const mods = [commodore && 'commodore', this.ctrl && 'ctrl'].filter(Boolean) as string[]
    let combo: string
    if (e.altKey && !altGr) return { state: null, used: false }
    if (FIXED[e.key]) combo = [...mods, FIXED[e.key]].join('+')
    else if (/^[a-z]$/i.test(e.key)) combo = [...mods, shift && 'left_shift', e.key.toLowerCase()].filter(Boolean).join('+')
    else if (NAMED[e.key]) combo = [...mods, shift && e.key.length > 1 && 'left_shift', NAMED[e.key]].filter(Boolean).join('+')
    else if (TYPED.test(e.key)) combo = [...mods, e.key].join('+')
    else return { state: null, used: false }
    if (!e.repeat) this.active = { code: e.code, combo }        // the C64 repeats keys by itself
    return this.result(shift, commodore, true)
  }

  /** Lets go of everything, e.g. when the window loses the keyboard. */
  clear(): string | null {
    this.active = null
    this.ctrl = false
    return this.change('')
  }

  private result(shift: boolean, commodore: boolean, used: boolean) {
    const mods = [commodore && 'commodore', this.ctrl && 'ctrl', shift && 'left_shift'].filter(Boolean).join('+')
    return { state: this.change(this.active?.combo ?? mods), used }
  }

  private change(state: string): string | null {
    if (state === this.last) return null
    this.last = state
    return state
  }
}
