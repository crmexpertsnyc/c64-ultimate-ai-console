/// <reference types="vite/client" />
/**
 * Which edition this web UI was built for. The normal build sets nothing. The Windows installer build
 * (packaging/windows/build.ps1) sets VITE_APP_NAME and VITE_BROWSER_PLAY=off: that edition ships without the
 * emulator, so everything that would open Browser Play is hidden instead of failing.
 */
const env = import.meta.env as Record<string, string | undefined>

export const APP_NAME = env.VITE_APP_NAME || 'C64 Ultimate AI Console'
export const CUSTOM_NAME = !!env.VITE_APP_NAME
export const BROWSER_PLAY = env.VITE_BROWSER_PLAY !== 'off'
