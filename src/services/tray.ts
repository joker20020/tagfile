import { ref } from 'vue'
import { getCurrentWindow } from '@serpens-app/api/window'
import { bridge } from './bridge'
import { notify } from './notify'

export const trayEnabled = ref<boolean>()
export const trayBusy = ref(false)
export const trayError = ref('')
let unsubscribe: (() => Promise<void>) | undefined

async function interceptClose() {
  const current = getCurrentWindow()
  return current.onCloseRequested(async event => {
    try {
      await event.preventDefault()
      // A taskbar close may target an already minimized window. Restore its
      // placement before hiding it so the tray can bring it back in one click.
      if (await current.isMinimized()) await current.unminimize()
      // Serpens registers the tray icon before hiding the main window.
      await current.minimize()
    } catch {
      notify('error', '无法收起到托盘，请重试。')
    }
  })
}

export async function updateTrayPreference(enabled?: boolean) {
  if (trayBusy.value) return
  trayBusy.value = true
  trayError.value = ''
  try {
    const { enabled: saved } = enabled === undefined
      ? await bridge.invoke<{ enabled: boolean }>('settings.tray.get', { scope: 'device' })
      : await bridge.invoke<{ enabled: boolean }>('settings.tray.set', { scope: 'device', enabled })
    if (saved && !unsubscribe) unsubscribe = await interceptClose()
    if (!saved) await removeTrayListener()
    trayEnabled.value = saved
  } catch {
    trayEnabled.value = undefined
    trayError.value = '无法应用托盘设置，请重试。'
    notify('error', trayError.value)
  } finally {
    trayBusy.value = false
  }
}

export async function removeTrayListener() {
  await unsubscribe?.()
  unsubscribe = undefined
}
