<script setup lang="ts">
import { t as tr, refreshLanguage } from '@/i18n'
import { Button } from '@/components/ui/button'
import { onMounted, onUnmounted, ref } from 'vue'
import { Monitor, Power as SwitchButton } from '@lucide/vue'
import { dismissMenu, exitApp, restoreMainWindow } from '@serpens-app/api/tray'
import { getCurrentWindow } from '@serpens-app/api/window'
import { useTheme } from '../services/theme'
import logo from '../../src-serpens/icons/tagfile.png'

const { readTheme } = useTheme()
const menu = ref<HTMLElement>()
const error = ref(false)
let stopClose: (() => Promise<void>) | undefined

async function run(action: () => Promise<void>) {
  try {
    await action()
  } catch {
    error.value = true
  }
}
function onKey(event: KeyboardEvent) {
  if (event.key === 'Escape') void run(dismissMenu)
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault()
    const items = Array.from(menu.value!.querySelectorAll('button'))
    const index = items.indexOf(document.activeElement as HTMLButtonElement)
    items[(index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length].focus()
  }
}
function focusMenu() {
  readTheme()
  refreshLanguage()
  error.value = false
  menu.value?.querySelector('button')?.focus()
}
onMounted(async () => {
  window.addEventListener('focus', focusMenu)
  window.addEventListener('keydown', onKey)
  // Keep the dedicated popup alive when Alt+F4 is pressed over it.
  stopClose = await getCurrentWindow().onCloseRequested(async (event) => {
    await event.preventDefault()
    await run(dismissMenu)
  })
})
onUnmounted(() => {
  void stopClose?.()
  window.removeEventListener('focus', focusMenu)
  window.removeEventListener('keydown', onKey)
})
</script>

<template>
  <section ref="menu" class="tray-menu" :aria-label="tr('tagfileTrayMenu')" @contextmenu.prevent>
    <div class="tray-brand">
      <img :src="logo" alt="" />
      <strong>{{ error ? tr('actionFailedTryAgain') : 'Tagfile' }}</strong>
    </div>
    <Button type="button" size="sm" variant="ghost" @click="run(restoreMainWindow)">
      <Monitor />
      {{ tr('showMainWindow') }}
    </Button>
    <hr />
    <Button type="button" size="sm" variant="ghost" @click="run(exitApp)">
      <SwitchButton />
      {{ tr('quitTagfile') }}
    </Button>
  </section>
</template>

<style scoped>
.tray-menu {
  display: flex;
  flex-direction: column;
  height: 100%;
  padding: 6px;
  box-sizing: border-box;
  background: var(--popover);
  border: 1px solid var(--border);
  user-select: none;
}
.tray-brand {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0 10px;
  height: 32px;
  font-size: 13px;
}
.tray-brand img {
  width: 18px;
  height: 18px;
}
button {
  flex: 1;
  justify-content: flex-start;
  font-size: 13px;
}
button :deep(.glyph) {
  font-size: 16px;
  margin-right: 4px;
}
hr {
  margin: 4px 0;
}
</style>
