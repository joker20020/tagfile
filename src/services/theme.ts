import { computed, onUnmounted, ref, watchEffect } from 'vue'
import type { ThemePreference } from '../types/preferences'

const key = 'tagfile-theme'

export function useTheme() {
  const system = window.matchMedia('(prefers-color-scheme: dark)')
  const systemDark = ref(system.matches)
  const themePreference = ref<ThemePreference>('system')
  const dark = computed(() => themePreference.value === 'dark' ||
    (themePreference.value === 'system' && systemDark.value))

  function readTheme() {
    try {
      const saved = localStorage.getItem(key)
      themePreference.value = saved === 'light' || saved === 'dark' ? saved : 'system'
    } catch { /* Retain this window's preference. */ }
  }
  function setTheme(preference: ThemePreference) {
    themePreference.value = preference
    try { localStorage.setItem(key, preference) } catch { /* Session only. */ }
  }
  function onStorage(event: StorageEvent) {
    if (event.key === key || event.key === null) readTheme()
  }
  function onSystemChange() { systemDark.value = system.matches }

  readTheme()
  watchEffect(() => { document.documentElement.classList.toggle('dark', dark.value) })
  system.addEventListener('change', onSystemChange)
  window.addEventListener('storage', onStorage)
  onUnmounted(() => {
    system.removeEventListener('change', onSystemChange)
    window.removeEventListener('storage', onStorage)
  })
  return { themePreference, dark, setTheme, readTheme }
}
