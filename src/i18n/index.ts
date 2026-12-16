import { ref, watch } from 'vue'
import { createI18n } from 'vue-i18n'
import zh from './zh-CN'
import en from './en-US'

export type Language = 'system' | 'zh-CN' | 'en-US'
const key = 'tagfile.language.v1'
function readLanguage(): Language {
  try {
    const saved = localStorage.getItem(key)
    if (saved === 'system' || saved === 'en-US') return saved
  } catch {
    /* Storage may be unavailable. */
  }
  return 'zh-CN'
}
function resolve(language: Language) {
  return language === 'system' ? (/^zh\b/i.test(navigator.language) ? 'zh-CN' : 'en-US') : language
}

export const language = ref<Language>(readLanguage())
export const i18n = createI18n({
  legacy: false,
  locale: resolve(language.value),
  fallbackLocale: 'zh-CN',
  messages: { 'zh-CN': zh, 'en-US': en },
})
export const { locale, t } = i18n.global
function apply() {
  locale.value = resolve(language.value)
  document.documentElement.lang = locale.value
}
export function refreshLanguage() {
  language.value = readLanguage()
}
export function setLanguage(value: string) {
  if (value !== 'system' && value !== 'zh-CN' && value !== 'en-US') return
  language.value = value
  try {
    localStorage.setItem(key, value)
  } catch {
    /* Session only. */
  }
}
watch(language, apply, { immediate: true, flush: 'sync' })
window.addEventListener('languagechange', apply)
window.addEventListener('storage', (event) => {
  if (!event.key || event.key === key) refreshLanguage()
})
