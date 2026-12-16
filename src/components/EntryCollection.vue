<script setup lang="ts">
import { t as tr } from '@/i18n'
import { ref, computed, watch } from 'vue'
import { useElementSize, useResizeObserver } from '@vueuse/core'
import { columns, columnLabel, columnWidths } from '@/services/columns'
import { layoutColumns, maxColumnWidth, type Header, type Widths } from '@/lib/fileColumns'
import { useVirtualizer } from '@tanstack/vue-virtual'
import type { Entry } from '@/types/entry'

const props = defineProps<{ entries: Entry[]; grid: boolean; compact: boolean }>()
const scroll = ref<HTMLElement>()
const { width: paneWidth } = useElementSize(scroll)
const titles = ref<HTMLSpanElement[]>([])
const minimums = ref<Widths>({})
useResizeObserver(
  titles,
  (entries) => {
    for (const { target, borderBoxSize } of entries) {
      const id = target.parentElement?.dataset.column as Header
      const width = borderBoxSize[0]?.inlineSize
      if (id && width) minimums.value[id] = Math.ceil(width)
    }
  },
  { box: 'border-box' },
)

const drag = ref<{ id: Header; pointer: number; x: number; initial: number; width: number }>()
const headers = computed(() => {
  const ids: Header[] = ['name', ...columns.value]
  // Exclude header padding, the checkbox and the gaps between tracks.
  const available = paneWidth.value - 20 - 20 - ids.length * 6
  const widths = drag.value ? { ...columnWidths.value, [drag.value.id]: drag.value.width } : columnWidths.value
  return layoutColumns(ids, available, minimums.value, widths)
})
const tracks = computed(() => ['20px', ...headers.value.map(({ width }) => width + 'px')].join(' '))
type Heading = (typeof headers.value)[number]

function startResize(event: PointerEvent, column: Heading) {
  if (event.button !== 0 || !event.isPrimary || drag.value) return
  const handle = event.currentTarget as HTMLElement
  handle.focus({ preventScroll: true })
  handle.setPointerCapture(event.pointerId)
  drag.value = {
    id: column.id,
    pointer: event.pointerId,
    x: event.clientX,
    initial: column.width,
    width: column.width,
  }
}

function moveResize(event: PointerEvent, column: Heading) {
  const state = drag.value
  if (!state || event.pointerId !== state.pointer) return
  const next = Math.round(state.initial + event.clientX - state.x)
  state.width = Math.max(column.min, Math.min(maxColumnWidth, next))
}

function finishResize(event: PointerEvent) {
  const state = drag.value
  if (!state || event.pointerId !== state.pointer) return
  if (event.type === 'pointerup' && state.initial !== state.width) {
    columnWidths.value = { ...columnWidths.value, [state.id]: state.width }
  }
  drag.value = undefined
}

function resetColumn(id: Header) {
  const next = { ...columnWidths.value }
  delete next[id]
  columnWidths.value = next
}

function resizeByKey(event: KeyboardEvent, column: Heading) {
  if (event.key === 'Escape') drag.value = undefined
  else if (event.key === 'Enter') resetColumn(column.id)
  else if (['ArrowLeft', 'ArrowRight', 'Home'].includes(event.key)) {
    const step = event.shiftKey ? 1 : 8
    const next = event.key === 'Home' ? column.min : column.width + (event.key === 'ArrowLeft' ? -step : step)
    columnWidths.value = {
      ...columnWidths.value,
      [column.id]: Math.max(column.min, Math.min(maxColumnWidth, next)),
    }
  } else return
  event.preventDefault()
  event.stopPropagation()
}
watch(
  () => props.grid,
  () => {
    drag.value = undefined
  },
)
const height = computed(() => (props.compact ? 31 : 40))
const virtual = useVirtualizer(
  computed(() => ({
    count: props.entries.length,
    getScrollElement: () => scroll.value ?? null,
    estimateSize: () => height.value,
    enabled: !props.grid && props.entries.length > 40,
    overscan: 6,
  })),
)
watch(height, () => virtual.value.measure())
watch(
  () => props.entries[0]?.id,
  () => {
    if (scroll.value) scroll.value.scrollTop = 0
  },
)
</script>
<template>
  <div ref="scroll" class="entries" :class="grid ? 'pane-grid' : 'pane-list'">
    <div :class="{ 'column-track': !grid }" :style="grid ? undefined : { '--tracks': tracks }">
      <div v-if="!grid" class="column-labels">
        <span></span>
        <div v-for="column in headers" :key="column.id" class="column-heading" :data-column="column.id">
          <span ref="titles" class="column-title">{{ columnLabel(column.id) }}</span>
          <div
            role="separator"
            tabindex="0"
            aria-orientation="vertical"
            class="column-handle"
            :data-resize="column.id"
            :data-active="drag?.id === column.id"
            :aria-label="tr('resizeColumn', { name: columnLabel(column.id) })"
            :aria-valuemin="column.min"
            :aria-valuenow="column.width"
            :aria-valuemax="maxColumnWidth"
            :title="tr('columnResizeHint')"
            @pointerdown.prevent="startResize($event, column)"
            @pointermove="moveResize($event, column)"
            @pointerup="finishResize"
            @pointercancel="finishResize"
            @lostpointercapture="finishResize"
            @dblclick.stop="resetColumn(column.id)"
            @keydown="resizeByKey($event, column)"
          />
        </div>
      </div>
      <div v-if="!grid && entries.length > 40" class="relative" :style="{ height: virtual.getTotalSize() + 'px' }">
        <div
          v-for="item in virtual.getVirtualItems()"
          :key="item.index"
          class="absolute inset-x-0 top-0"
          :style="{ transform: 'translateY(' + item.start + 'px)' }"
        >
          <slot :row="entries[item.index]" />
        </div>
      </div>
      <template v-else>
        <template v-for="row in entries" :key="(row.workspaceId || '') + row.id"><slot :row="row" /></template>
      </template>
    </div>
  </div>
</template>
