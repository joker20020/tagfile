<script setup lang="ts">
import { t as tr } from '@/i18n'
import { Button } from '@/components/ui/button'
import { onMounted, onUnmounted, ref } from 'vue'
import { PanelLeft, X as Close, Copy as CopyDocument, Square as FullScreen, Minus } from '@lucide/vue'
import { isSerpens } from '@serpens-app/api/core'
import { getCurrentWindow, type ResizeDirection } from '@serpens-app/api/window'
import { invoke } from '@serpens-app/api/core'
import { notify } from '../services/notify'
import { removeTrayListener, trayEnabled, updateTrayPreference } from '../services/tray'
import logo from '../../src-serpens/icons/tagfile.png'

defineProps<{ collapsed: boolean }>()
defineEmits<{ toggle: [] }>()
const desktop = isSerpens()
const current = getCurrentWindow()
const maximized = ref(false)
const edges: ResizeDirection[] = [
  'North',
  'East',
  'South',
  'West',
  'NorthWest',
  'NorthEast',
  'SouthWest',
  'SouthEast',
]

async function control(action: () => Promise<void>) {
  try {
    await action()
  } catch {
    notify('error', tr('windowActionFailedTryAgain'))
  }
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
    if (!(await invoke<boolean>('desktop.minimize', { scope: 'main' }))) throw new Error('Minimize failed')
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
  <header class="title-bar" :class="{ 'sidebar-collapsed': collapsed }" :data-tray-enabled="trayEnabled" @contextmenu.prevent>
    <div
      class="drag-area"
      @mousedown.left.prevent="origin = { x: $event.screenX, y: $event.screenY }"
      @mousemove="drag"
      @mouseup="origin = undefined"
      @dblclick.left="toggle"
    >
      <img :src="logo" alt="" draggable="false" />
      <strong>Tagfile</strong>
    </div>
    <Button
      class="sidebar-toggle"
      size="icon-sm"
      variant="ghost"
      :aria-label="collapsed ? tr('expandNavigation') : tr('collapseNavigation')"
      :aria-expanded="!collapsed"
      aria-controls="main-navigation"
      @click="$emit('toggle')"
    >
      <PanelLeft />
    </Button>
    <slot />
    <Button
      type="button"
      size="icon-sm"
      variant="ghost"
      :aria-label="tr('minimize')"
      :title="tr('minimize')"
      @click="minimize"
    >
      <Minus />
    </Button>
    <Button
      type="button"
      size="icon-sm"
      variant="ghost"
      :aria-label="maximized ? tr('restore') : tr('maximize')"
      :title="maximized ? tr('restore') : tr('maximize')"
      @click="toggle"
    >
      <component :is="maximized ? CopyDocument : FullScreen" />
    </Button>
    <Button
      type="button"
      size="icon-sm"
      variant="ghost"
      class="close"
      :aria-label="tr('closeWindow')"
      :title="trayEnabled ? tr('hideToTray') : tr('closeWindow')"
      @click="control(() => current.close())"
    >
      <Close />
    </Button>
  </header>
  <template v-if="!maximized">
    <div
      v-for="edge in edges"
      :key="edge"
      class="resize-edge"
      :class="edge"
      aria-hidden="true"
      @mousedown.left.prevent="control(() => current.startResizeDragging(edge))"
    />
  </template>
</template>

<style scoped>
.title-bar,
.drag-area {
  display: flex;
  align-items: center;
  user-select: none;
}
.title-bar {
  flex: none;
  height: 36px;
  position: relative;
  background: var(--sidebar);
  border-bottom: 1px solid var(--border);
  font-size: 13px;
}
.drag-area {
  flex: 1;
  min-width: 0;
  height: 100%;
  gap: 7px;
  padding-inline: 12px;
}
.drag-area img {
  width: 16px;
  height: 16px;
}
.sidebar-toggle {
  --toggle-size: 28px;
  position: absolute;
  left: calc(var(--sidebar-width) - var(--toggle-size) - 16px);
  width: var(--toggle-size);
  height: var(--toggle-size);
  transition-property: background-color, color;
}
.sidebar-collapsed .sidebar-toggle {
  left: calc((var(--sidebar-rail-width) - var(--toggle-size)) / 2);
}
.sidebar-collapsed .drag-area {
  padding-left: var(--sidebar-rail-width);
}
.drag-area strong {
  font-size: 14px;
  font-weight: 600;
}
@media (max-width: 780px) {
  .sidebar-toggle {
    left: 42px;
  }
  .drag-area strong {
    display: none;
  }
}
.title-bar > button:not(.sidebar-toggle) {
  margin: 0;
  width: 46px;
  height: 100%;
  border-radius: 0;
}
.title-bar > button:not(.sidebar-toggle) svg {
  width: 14px;
  height: 14px;
}
.title-bar .close:hover {
  background: var(--destructive);
  color: white;
}
.resize-edge {
  position: fixed;
  z-index: 1999;
}
.North,
.South {
  left: 6px;
  right: 6px;
  height: 3px;
  cursor: ns-resize;
}
.East,
.West {
  top: 6px;
  bottom: 6px;
  width: 3px;
  cursor: ew-resize;
}
.NorthWest,
.SouthEast,
.NorthEast,
.SouthWest {
  width: 6px;
  height: 6px;
  cursor: nwse-resize;
}
.NorthEast,
.SouthWest {
  cursor: nesw-resize;
}
.North,
.NorthEast,
.NorthWest {
  top: 0;
}
.South,
.SouthEast,
.SouthWest {
  bottom: 0;
}
.West,
.NorthWest,
.SouthWest {
  left: 0;
}
.East,
.NorthEast,
.SouthEast {
  right: 0;
}
</style>
