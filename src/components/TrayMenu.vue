<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { Monitor, SwitchButton } from '@element-plus/icons-vue'
import { dismissMenu, exitApp, restoreMainWindow } from '@serpens-app/api/tray'
import { getCurrentWindow } from '@serpens-app/api/window'
import { useTheme } from '../services/theme'
import logo from '../../src-serpens/icons/tagfile.png'

const { readTheme } = useTheme()
const menu = ref<HTMLElement>()
const error = ref(false)
let stopClose: (() => Promise<void>) | undefined

async function run(action: () => Promise<void>) {
  try { await action() } catch { error.value = true }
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
  error.value = false
  menu.value?.querySelector('button')?.focus()
}
onMounted(async () => {
  window.addEventListener('focus', focusMenu)
  window.addEventListener('keydown', onKey)
  // Keep the dedicated popup alive when Alt+F4 is pressed over it.
  stopClose = await getCurrentWindow().onCloseRequested(async event => {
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
  <section ref="menu" class="tray-menu" aria-label="Tagfile 托盘菜单" @contextmenu.prevent>
    <div class="tray-brand"><img :src="logo" alt=""><strong>{{ error ? '操作失败，请重试' : 'Tagfile' }}</strong></div>
    <el-button text :icon="Monitor" @click="run(restoreMainWindow)">打开主窗口</el-button>
    <el-divider />
    <el-button text :icon="SwitchButton" @click="run(exitApp)">退出 Tagfile</el-button>
  </section>
</template>

<style scoped>
.tray-menu {
  display: flex; flex-direction: column; height: 100%; padding: 6px; box-sizing: border-box;
  background: var(--el-bg-color-overlay); border: 1px solid var(--el-border-color); user-select: none;
}
.tray-brand { display: flex; align-items: center; gap: 8px; padding: 0 10px; height: 32px; font-size: 13px; }
.tray-brand img { width: 18px; height: 18px; }
.el-button { flex: 1; justify-content: flex-start; font-size: 13px; }
.el-button :deep(.el-icon) { font-size: 16px; margin-right: 4px; }
.el-divider { margin: 4px 0; }
</style>
