/** PC keys the on-screen joystick is using ("Arrow keys + Space" ticked), so typing on the C64 leaves them alone. */
let taken: (key: string) => boolean = () => false

export function setJoystickKeys(fn: ((key: string) => boolean) | null) {
  taken = fn ?? (() => false)
}

export const isJoystickKey = (key: string) => taken(key)
