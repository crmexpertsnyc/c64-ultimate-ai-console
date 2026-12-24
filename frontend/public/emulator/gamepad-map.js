// Makes every joystick look like a standard gamepad. Loaded by the console page AND the emulator page (play.html).
// Browsers only arrange Xbox/PlayStation-style pads the standard way. Joystick adapters and simple USB pads come
// through "raw" (mapping ""): the D-pad is often one "hat" axis (axis 9), or the first two axes, and the buttons
// are in the maker's order. For those, this turns hat + stick into D-pad buttons 12-15 and makes the four main buttons
// FIRE (0) or B (1), which is fire on the C64 too: a C64 joystick has one fire button, so any of them should fire.
(function () {
  const STICK = 0.5
  // Hat switch on Windows: -1 = up, then clockwise in steps of 2/7; anything outside -1..1 (3.29) = centred.
  const HAT = [[12], [12, 15], [15], [15, 13], [13], [13, 14], [14], [14, 12]]

  function standardPad(pad) {
    if (!pad || pad.mapping) return pad
    const raw = (i) => !!(pad.buttons[i] && pad.buttons[i].pressed)
    const on = new Set()
    if (raw(0) || raw(2) || raw(3)) on.add(0)
    if (raw(1)) on.add(1)
    for (let i = 4; i <= 11; i++) if (raw(i)) on.add(i)
    const hat = pad.axes[9]
    if (typeof hat === 'number' && pad.axes.length === 10) {
      // (exactly 0 is what an axis reads before its first report: no hat position has that value)
      if (hat !== 0 && hat >= -1.01 && hat <= 1.01) for (const b of HAT[Math.round((hat + 1) * 3.5)]) on.add(b)
    } else if (pad.buttons.length >= 16) {
      for (let i = 12; i <= 15; i++) if (raw(i)) on.add(i)
    }
    const [x = 0, y = 0] = pad.axes
    if (y < -STICK) on.add(12)
    if (y > STICK) on.add(13)
    if (x < -STICK) on.add(14)
    if (x > STICK) on.add(15)
    return {
      id: pad.id, index: pad.index, connected: pad.connected, timestamp: pad.timestamp, mapping: 'standard', remapped: true,
      axes: [0, 0, 0, 0],
      buttons: Array.from({ length: 16 }, (_, i) => ({ pressed: on.has(i), touched: on.has(i), value: on.has(i) ? 1 : 0 })),
    }
  }

  globalThis.c64StandardPad = standardPad
  if (typeof navigator !== 'undefined' && navigator.getGamepads) {
    const native = navigator.getGamepads.bind(navigator)
    navigator.getGamepads = () => Array.from(native(), standardPad)
    navigator.rawGamepads = native
  }
})()
