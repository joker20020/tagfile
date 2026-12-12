import type { Bridge } from 'https://sdk.serpens.invalid/bridge.js'

declare global {
  interface Window {
    serpens: Pick<Bridge, 'invoke' | 'listen'>
  }
}

// The Serpens npm CLI loads desktop.js before the application bundle.
export const bridge = window.serpens
