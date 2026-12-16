import { t as tr } from '@/i18n'
import { ref } from 'vue'
import { getCurrentWindow } from '@serpens-app/api/window'
import { invoke } from '@serpens-app/api/core'
import { notify } from './notify'

export const trayEnabled = ref<boolean>()
export const trayBusy = ref(false)
export const trayError = ref('')
let unsubscribe: (() => Promise<void>) | undefined

async function interceptClose() {
  const current = getCurrentWindow()
  return current.onCloseRequested(async (event) => {
    try {
      await event.preventDefault()
      // A taskbar close may target an already minimized window. Restore its
      // placement before hiding it so the tray can bring it back in one click.
      if (await current.isMinimized()) await current.unminimize()
      // Keep the startup icon and hide the main window.
      await current.minimize()
    } catch {
      notify('error', tr('cannotHideToTrayTryAgain'))
    }
  })
}

export async function updateTrayPreference(enabled?: boolean) {
  if (trayBusy.value) return
  trayBusy.value = true
  trayError.value = ''
  try {
    const { enabled: saved } =
      enabled === undefined
        ? await invoke<{ enabled: boolean }>('settings.tray.get', { scope: 'device' })
        : await invoke<{ enabled: boolean }>('settings.tray.set', { scope: 'device', enabled })
    if (saved && !unsubscribe) unsubscribe = await interceptClose()
    if (!saved) await removeTrayListener()
    trayEnabled.value = saved
  } catch {
    trayEnabled.value = undefined
    trayError.value = tr('cannotApplyTraySettingsTryAgain')
    notify('error', trayError.value)
  } finally {
    trayBusy.value = false
  }
}

export async function removeTrayListener() {
  await unsubscribe?.()
  unsubscribe = undefined
}
