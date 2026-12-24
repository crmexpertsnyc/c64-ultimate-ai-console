// Copies the EmulatorJS player and its VICE C64 core from node_modules into public/emulator so the
// console serves them itself (works offline, over Tailscale, and without any third-party CDN).
import { cpSync, existsSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = join(dirname(fileURLToPath(import.meta.url)), '..')
const player = join(root, 'node_modules/@emulatorjs/emulatorjs/data')
const core = join(root, 'node_modules/@emulatorjs/core-vice_x64sc')
const out = join(root, 'public/emulator/data')

if (!existsSync(player) || !existsSync(core)) {
  console.warn('[copy-emulator] EmulatorJS is not installed; skipping (run npm install)')
  process.exit(0)
}
rmSync(out, { recursive: true, force: true, maxRetries: 10, retryDelay: 300 }) // Windows: files may be briefly locked
cpSync(player, out, { recursive: true })
mkdirSync(join(out, 'cores/reports'), { recursive: true })
// Only the single-threaded builds: threads need cross-origin isolation headers the console does not send.
for (const f of readdirSync(core)) {
  if (f.endsWith('-wasm.data') && !f.includes('-thread')) cpSync(join(core, f), join(out, 'cores', f))
}
cpSync(join(core, 'reports'), join(out, 'cores/reports'), { recursive: true })

// Fixes for EmulatorJS 4.2.3, applied to the copy. Each names what breaks without it.
function fix(file, what, edits) {
  const path = join(out, 'src', file)
  let src = readFileSync(path, 'utf8')
  if (!edits.every(([from]) => src.includes(from))) {
    console.warn(`[copy-emulator] ${what} fix not applied: EmulatorJS changed, check it by hand`)
    return
  }
  for (const [from, to] of edits) src = src.replace(from, () => to)
  writeFileSync(path, src)
}

// Multi-disk games (.m3u) build the Disks menu before the settings store exists, so starting them fails with
// "Cannot set properties of undefined (setting 'disk')".
fix('emulator.js', 'disk-menu', [
  ['setupDisksMenu() {', 'setupDisksMenu() { this.allSettings ||= {}; this.settings ||= {}; // c64-console fix'],
])
// e.gamepadIndex is the browser's number for the pad, not its place in the list: a pad numbered 1 or 2 with no pad 0
// threw an error, and that stopped all gamepad input for the rest of the game.
const padKey = 'this.gamepad.gamepads[e.gamepadIndex].id + "_" + this.gamepad.gamepads[e.gamepadIndex].index'
fix('emulator.js', 'gamepad-number', [
  [`this.gamepadSelection[i] = ${padKey};`, 'this.gamepadSelection[i] = this.gamepadKey(e.gamepadIndex);'],
  [`this.gamepadSelection.indexOf(${padKey});`, 'this.gamepadSelection.indexOf(this.gamepadKey(e.gamepadIndex));'],
  ['    gamepadEvent(e) {', `    gamepadKey(index) { // c64-console fix
        const pad = this.gamepad.gamepads.find((p) => p && p.index === index);
        return pad ? pad.id + "_" + pad.index : "";
    }
    gamepadEvent(e) {`],
])
fix('gamepad.js', 'gamepad-loop', [
  ['        this.updateGamepadState();\n', '        try { this.updateGamepadState(); } catch (err) { console.warn("gamepad:", err); } // c64-console fix\n'],
])
console.log('[copy-emulator] EmulatorJS + VICE core copied to public/emulator/data')
