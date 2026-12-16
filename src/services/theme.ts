import { computed, onUnmounted, ref, watchEffect } from 'vue'
import type { ThemePreference } from '../types/preferences'
import { parseAppearance, tokens, type Appearance } from '@/lib/palette'

const key = 'tagfile-theme'
const appearanceKey = 'tagfile.appearance.v1'

export function useTheme() {
  const system = window.matchMedia('(prefers-color-scheme: dark)')
  const systemDark = ref(system.matches)
  const themePreference = ref<ThemePreference>('system')
  const appearance = ref(parseAppearance(null))
  const dark = computed(
    () => themePreference.value === 'dark' || (themePreference.value === 'system' && systemDark.value),
  )

  function readTheme() {
    try {
      const saved = localStorage.getItem(key)
      themePreference.value = saved === 'light' || saved === 'dark' ? saved : 'system'
      appearance.value = parseAppearance(JSON.parse(localStorage.getItem(appearanceKey) || 'null'))
    } catch {
      /* Storage may be unavailable. Keep this window's preferences. */
    }
  }
  function setTheme(preference: ThemePreference) {
    themePreference.value = preference
    try {
      localStorage.setItem(key, preference)
    } catch {
      /* Session only. */
    }
  }
  function setAppearance(value: Appearance) {
    appearance.value = parseAppearance(value)
    try {
      localStorage.setItem(appearanceKey, JSON.stringify(appearance.value))
    } catch {
      /* Session only. */
    }
  }
  function onStorage(event: StorageEvent) {
    if (!event.key || event.key === key || event.key === appearanceKey) readTheme()
  }
  function onSystemChange() {
    systemDark.value = system.matches
  }

  readTheme()
  watchEffect(() => {
    const root = document.documentElement
    root.classList.toggle('dark', dark.value)
    root.classList.toggle('compact', appearance.value.compact)
    root.dataset.palette = appearance.value.preset
    for (const [key, value] of Object.entries(tokens(appearance.value, dark.value))) {
      root.style.setProperty('--' + key, value)
    }
  })
  system.addEventListener('change', onSystemChange)
  window.addEventListener('storage', onStorage)
  onUnmounted(() => {
    system.removeEventListener('change', onSystemChange)
    window.removeEventListener('storage', onStorage)
  })
  return { themePreference, dark, setTheme, readTheme, appearance, setAppearance }
}
