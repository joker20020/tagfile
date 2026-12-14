<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { Close, CopyDocument, FullScreen, Minus } from '@element-plus/icons-vue'
import { isSerpens } from '@serpens-app/api/core'
import { getCurrentWindow, type ResizeDirection } from '@serpens-app/api/window'
import { bridge } from '../services/bridge'
import { notify } from '../services/notify'
import { removeTrayListener, trayEnabled, updateTrayPreference } from '../services/tray'
import logo from '../../src-serpens/icons/tagfile.png'

defineProps<{ workspace?: string }>()
const desktop = isSerpens()
const current = getCurrentWindow()
const maximized = ref(false)
const edges: ResizeDirection[] = ['North', 'East', 'South', 'West', 'NorthWest', 'NorthEast', 'SouthWest', 'SouthEast']

async function control(action: () => Promise<void>) {
  try { await action() } catch { notify('error', '窗口操作失败，请重试。') }
}

async function syncSize() {
  maximized.value = await current.isMaximized()
}
let resizeTimer: number | undefined
function onResize() {
  window.clearTimeout(resizeTimer)
  resizeTimer = window.setTimeout(() => void control(syncSize), 100)
}
function toggle() {
  void control(async () => {
    await current.toggleMaximize()
    await syncSize()
  })
}
function minimize() {
  void control(async () => {
    if (!await bridge.invoke<boolean>('desktop.minimize', { scope: 'main' })) throw new Error('Minimize failed')
  })
}

let origin: { x: number; y: number } | undefined
function drag(event: MouseEvent) {
  if (!origin || !(event.buttons & 1)) return
  if (Math.hypot(event.screenX - origin.x, event.screenY - origin.y) < 3) return
  origin = undefined
  void control(() => current.startDragging())
}

onMounted(() => {
  if (!desktop) return
  void updateTrayPreference()
  void control(() => current.setResizable(true))
  onResize()
  window.addEventListener('resize', onResize)
})
onUnmounted(() => {
  window.clearTimeout(resizeTimer)
  window.removeEventListener('resize', onResize)
  void removeTrayListener()
})
</script>

<template>
  <template v-if="desktop">
    <header class="title-bar" :data-tray-enabled="trayEnabled" @contextmenu.prevent>
      <div class="drag-area" @mousedown.left.prevent="origin = { x: $event.screenX, y: $event.screenY }"
           @mousemove="drag" @mouseup="origin = undefined" @dblclick.left="toggle">
        <img :src="logo" alt="" draggable="false">
        <strong>Tagfile</strong>
        <el-text v-if="workspace" truncated type="info">{{ workspace }}</el-text>
      </div>
      <el-button text :icon="Minus" aria-label="最小化" title="最小化" @click="minimize" />
      <el-button text :icon="maximized ? CopyDocument : FullScreen" :aria-label="maximized ? '还原' : '最大化'"
                 :title="maximized ? '还原' : '最大化'" @click="toggle" />
      <el-button text class="close" :icon="Close" aria-label="关闭窗口" :title="trayEnabled ? '收起到托盘' : '关闭窗口'"
                 @click="control(() => current.close())" />
    </header>
    <template v-if="!maximized">
      <div v-for="edge in edges" :key="edge" class="resize-edge" :class="edge" aria-hidden="true"
           @mousedown.left.prevent="control(() => current.startResizeDragging(edge))" />
    </template>
  </template>
</template>

<style scoped>
.title-bar, .drag-area { display: flex; align-items: center; user-select: none; }
.title-bar {
  flex: none; height: 34px; background: var(--el-bg-color);
  border-bottom: 1px solid var(--el-border-color); font-size: 13px;
}
.drag-area { flex: 1; min-width: 0; height: 100%; gap: 8px; padding-inline: 14px; }
.drag-area img { width: 18px; height: 18px; }
.drag-area .el-text { padding-inline-start: 10px; border-inline-start: 1px solid var(--el-border-color); }
.title-bar .el-button { margin: 0; width: 46px; height: 100%; border-radius: 0; font-size: 15px; }
.title-bar .close:hover { background: var(--el-color-danger); color: white; }
.resize-edge { position: fixed; z-index: 1999; }
.North, .South { left: 6px; right: 6px; height: 3px; cursor: ns-resize; }
.East, .West { top: 6px; bottom: 6px; width: 3px; cursor: ew-resize; }
.NorthWest, .SouthEast, .NorthEast, .SouthWest { width: 6px; height: 6px; cursor: nwse-resize; }
.NorthEast, .SouthWest { cursor: nesw-resize; }
.North, .NorthEast, .NorthWest { top: 0; }
.South, .SouthEast, .SouthWest { bottom: 0; }
.West, .NorthWest, .SouthWest { left: 0; }
.East, .NorthEast, .SouthEast { right: 0; }
</style>
