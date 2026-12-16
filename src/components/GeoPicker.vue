<script setup lang="ts">
import { t as tr } from '@/i18n'
import Choice from '@/components/desktop/Choice.vue'
import Notice from '@/components/desktop/Notice.vue'
import { SelectItem } from '@/components/ui/select'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { computed, ref, useId } from 'vue'
import { Check, Square as FullScreen, Minus, Plus } from '@lucide/vue'
import {
  clampView,
  formatGeoSelection,
  isInView,
  maxZoom,
  panView,
  parseCoordinates,
  pointInView,
  project,
  unproject,
  worldView,
  zoomView,
} from '../utils/geoMap'
import type { GeoFormat, MapPoint, MapView } from '../utils/geoMap'
import { landPath, populatedPlaces } from '../assets/geoMapData'

const props = defineProps<{ disabled?: boolean }>()
const emit = defineEmits<{ select: [value: string] }>()
const instructionsId = useId()
const latitude = ref('')
const longitude = ref('')
const format = ref<GeoFormat>('PlusCode')
const view = ref<MapView>({ ...worldView })
const coordinates = computed(() => parseCoordinates(latitude.value, longitude.value))
const marker = computed(() => coordinates.value && project(coordinates.value))
const invalidCoordinates = computed(() => Boolean(latitude.value && longitude.value && !coordinates.value))
const zoom = computed(() => worldView.width / view.value.width)
const viewBox = computed(() => `${view.value.x} ${view.value.y} ${view.value.width} ${view.value.height}`)
const labelSize = computed(() => view.value.width / 22)
const grid = computed(() => {
  const interval = zoom.value >= 16 ? 5 : zoom.value >= 4 ? 15 : 30
  const lines = (length: number) => Array.from({ length: length / interval - 1 }, (_, i) => (i + 1) * interval)
  return { meridians: lines(worldView.width), parallels: lines(worldView.height) }
})
const visiblePlaces = computed(() => {
  if (zoom.value < 4) return []
  const maxRank = zoom.value === maxZoom ? 8 : Math.log2(zoom.value) - 2
  return populatedPlaces.filter(([, x, y, rank]) => rank <= maxRank && isInView(view.value, { x, y }))
})

interface MapDrag {
  pointer: number
  x: number
  y: number
  view: MapView
  moved: boolean
}
const drag = ref<MapDrag | null>(null)

function center(): MapPoint {
  return { x: view.value.x + view.value.width / 2, y: view.value.y + view.value.height / 2 }
}

function zoomBy(factor: number) {
  const point = marker.value
  view.value = zoomView(view.value, factor, point && isInView(view.value, point) ? point : center())
}

function showSelection() {
  const point = marker.value
  if (point && !isInView(view.value, point)) {
    view.value = clampView({
      ...view.value,
      x: point.x - view.value.width / 2,
      y: point.y - view.value.height / 2,
    })
  }
}

function choosePoint(point: MapPoint) {
  const selected = unproject(point)
  latitude.value = String(Number(selected.latitude.toFixed(6)))
  longitude.value = String(Number(selected.longitude.toFixed(6)))
  showSelection()
}

function startPointer(event: PointerEvent) {
  if (props.disabled || !event.isPrimary || event.button !== 0) return
  const target = event.currentTarget as HTMLElement
  target.focus({ preventScroll: true })
  target.setPointerCapture(event.pointerId)
  drag.value = { pointer: event.pointerId, x: event.clientX, y: event.clientY, view: view.value, moved: false }
}

function movePointer(event: PointerEvent) {
  const state = drag.value
  if (props.disabled || !state || event.pointerId !== state.pointer) return
  const dx = event.clientX - state.x
  const dy = event.clientY - state.y
  if (!state.moved && Math.hypot(dx, dy) < 4) return
  state.moved = true
  const bounds = (event.currentTarget as HTMLElement).getBoundingClientRect()
  view.value = panView(
    state.view,
    (-dx * state.view.width) / bounds.width,
    (-dy * state.view.height) / bounds.height,
  )
}

function endPointer(event: PointerEvent) {
  if (drag.value?.pointer === event.pointerId) drag.value = null
}

function choosePointer(event: PointerEvent) {
  const state = drag.value
  if (!state || event.pointerId !== state.pointer) return
  movePointer(event)
  endPointer(event)
  if (props.disabled || state.moved) return
  const bounds = (event.currentTarget as HTMLElement).getBoundingClientRect()
  choosePoint(pointInView(view.value, bounds, event.clientX, event.clientY))
}

function useMapKey(event: KeyboardEvent) {
  if (props.disabled || event.ctrlKey || event.altKey || event.metaKey) return
  const step = view.value.width / (event.shiftKey ? 20 : 100)
  const point = marker.value ?? center()
  switch (event.key) {
    case 'ArrowLeft':
      choosePoint({ ...point, x: Math.max(0, point.x - step) })
      break
    case 'ArrowRight':
      choosePoint({ ...point, x: Math.min(worldView.width, point.x + step) })
      break
    case 'ArrowUp':
      choosePoint({ ...point, y: Math.max(0, point.y - step) })
      break
    case 'ArrowDown':
      choosePoint({ ...point, y: Math.min(worldView.height, point.y + step) })
      break
    case '+':
    case '=':
      zoomBy(2)
      break
    case '-':
      zoomBy(0.5)
      break
    case 'Enter':
    case ' ':
      choosePoint(point)
      break
    default:
      return
  }
  event.preventDefault()
}

function applySelection() {
  if (!props.disabled && coordinates.value) emit('select', formatGeoSelection(coordinates.value, format.value))
}
</script>

<template>
  <div class="geo-picker">
    <span :id="instructionsId" class="text-muted-foreground text-xs geo-instructions">
      {{ tr('clickTheMapDragToPan') }}
    </span>
    <div class="geo-canvas">
      <div
        class="geo-map"
        role="region"
        :aria-label="tr('geotagMap')"
        :aria-describedby="instructionsId"
        :tabindex="disabled ? -1 : 0"
        :aria-disabled="disabled || undefined"
        :class="{ dragging: drag?.moved }"
        @pointerdown="startPointer"
        @pointermove="movePointer"
        @pointerup="choosePointer"
        @pointercancel="endPointer"
        @lostpointercapture="endPointer"
        @keydown="useMapKey"
      >
        <svg :viewBox="viewBox" preserveAspectRatio="none" aria-hidden="true">
          <path :d="landPath" class="geo-land" fill-rule="evenodd" />
          <g class="geo-grid">
            <line
              v-for="x in grid.meridians"
              :key="`x${x}`"
              :x1="x"
              :x2="x"
              :y2="worldView.height"
              :class="{ axis: x === 180 }"
            />
            <line
              v-for="y in grid.parallels"
              :key="`y${y}`"
              :y1="y"
              :y2="y"
              :x2="worldView.width"
              :class="{ axis: y === 90 }"
            />
          </g>
          <g v-for="[name, x, y] in visiblePlaces" :key="`${name}-${x}-${y}`" class="geo-city">
            <circle :cx="x" :cy="y" :r="labelSize * 0.14" />
            <text :x="x + labelSize * 0.28" :y="y - labelSize * 0.25" :font-size="labelSize">{{ name }}</text>
          </g>
          <g v-if="marker" class="geo-marker" :transform="`translate(${marker.x} ${marker.y})`">
            <circle :r="view.width / 37" class="geo-marker-halo" />
            <circle :r="view.width / 55" />
            <circle :r="view.width / 120" class="geo-marker-center" />
          </g>
        </svg>
      </div>
      <div class="geo-map-toolbar">
        <div class="flex items-center flex-wrap gap-2" :aria-label="tr('mapZoom')" role="group">
          <Button
            type="button"
            size="icon-sm"
            variant="outline"
            :aria-label="tr('zoomOut')"
            :disabled="disabled || zoom <= 1"
            @click="zoomBy(0.5)"
          >
            <Minus />
          </Button>
          <span class="text-muted-foreground geo-zoom-level" :aria-label="tr('zoomLevel')">
            {{ Number(zoom.toFixed(2)) }}×
          </span>
          <Button
            type="button"
            size="icon-sm"
            variant="outline"
            :aria-label="tr('zoomIn')"
            :disabled="disabled || zoom >= maxZoom"
            @click="zoomBy(2)"
          >
            <Plus />
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            :disabled="disabled || zoom <= 1"
            @click="view = { ...worldView }"
          >
            <FullScreen />
            {{ tr('fitMap') }}
          </Button>
        </div>
        <span class="text-muted-foreground text-xs">{{ tr('mapByNaturalEarth') }}</span>
      </div>
    </div>

    <form class="geo-coordinate-form" @submit.prevent="applySelection">
      <fieldset :disabled="disabled" class="contents">
        <div class="geo-coordinates">
          <div class="field">
            <span class="field-label">{{ tr('latitude') }}</span>
            <div class="field-control">
              <Input
                :aria-label="tr('latitude')"
                v-model="latitude"
                inputmode="decimal"
                :placeholder="tr('latitudeRange')"
                @change="showSelection"
                @keydown.enter.prevent="showSelection"
              />
            </div>
          </div>
          <div class="field">
            <span class="field-label">{{ tr('longitude') }}</span>
            <div class="field-control">
              <Input
                :aria-label="tr('longitude')"
                v-model="longitude"
                inputmode="decimal"
                :placeholder="tr('longitudeRange')"
                @change="showSelection"
                @keydown.enter.prevent="showSelection"
              />
            </div>
          </div>
        </div>
        <Notice v-if="invalidCoordinates" :title="tr('enterValidCoordinates')" tone="warning" />
        <div class="geo-submit">
          <div class="field">
            <span class="field-label">{{ tr('tagFormat') }}</span>
            <div class="field-control">
              <Choice v-model="format" :aria-label="tr('tagFormat')">
                <SelectItem value="PlusCode">Plus Code</SelectItem>
                <SelectItem value="MGRS">MGRS</SelectItem>
              </Choice>
            </div>
          </div>
          <Button type="submit" size="sm" variant="default" :disabled="!coordinates">
            <Check />
            {{ tr('applyToSelection') }}
          </Button>
        </div>
      </fieldset>
    </form>
    <span class="geo-announcement" role="status" aria-atomic="true">
      {{
        coordinates
          ? tr('latitudeLongitude', { latitude: coordinates.latitude, longitude: coordinates.longitude })
          : ''
      }}
    </span>
  </div>
</template>

<style scoped>
.geo-picker {
  display: grid;
  min-width: 0;
  width: 100%;
  gap: 9px;
}
.geo-instructions {
  justify-self: start;
}
.geo-canvas {
  min-width: 0;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  background: var(--muted);
}
.geo-map {
  position: relative;
  width: 100%;
  aspect-ratio: 2 / 1;
  overflow: hidden;
  border-radius: var(--radius) var(--radius) 0 0;
  background: #e4efef;
  cursor: crosshair;
  touch-action: none;
}
.geo-map:focus-visible {
  outline: 2px solid var(--primary);
  outline-offset: -3px;
}
.geo-map.dragging {
  cursor: grabbing;
}
.geo-map[aria-disabled='true'] {
  cursor: default;
}
.geo-map svg {
  display: block;
  width: 100%;
  height: 100%;
  pointer-events: none;
}
.geo-land {
  fill: #bcd6bf;
  stroke: #628f7b;
  stroke-width: 0.68;
  vector-effect: non-scaling-stroke;
}
.geo-grid line {
  stroke: #6b8c91;
  stroke-width: 0.5;
  opacity: 0.45;
  vector-effect: non-scaling-stroke;
}
.geo-grid .axis {
  stroke-width: 0.8;
}
.geo-city {
  fill: #264846;
}
.geo-city text {
  stroke: #f4f9f4;
  stroke-width: 1.5;
  vector-effect: non-scaling-stroke;
  stroke-linejoin: round;
  paint-order: stroke;
}
.geo-marker circle {
  fill: var(--primary);
  stroke: #fff;
  stroke-width: 1.5;
  vector-effect: non-scaling-stroke;
}
.geo-marker .geo-marker-halo {
  stroke: none;
  opacity: 0.26;
}
.geo-marker .geo-marker-center {
  fill: #fff;
  stroke: none;
}
.geo-map-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
  justify-content: space-between;
  padding: 6px 8px;
  border-top: 1px solid var(--border);
}
.geo-zoom-level {
  min-width: 28px;
  text-align: center;
  font-variant-numeric: tabular-nums;
}
.geo-coordinate-form {
  display: grid;
  gap: 8px;
  min-width: 0;
}
.geo-coordinates {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}
.geo-submit {
  display: flex;
  align-items: end;
  justify-content: space-between;
  gap: 7px;
  flex-wrap: wrap;
}
.geo-submit :deep([data-slot='select-trigger']) {
  min-width: 116px;
}
.geo-coordinate-form :deep(.field) {
  margin: 0;
  min-width: 0;
}
.geo-announcement {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip-path: inset(50%);
}
</style>
