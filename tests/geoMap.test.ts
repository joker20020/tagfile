import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  clampView, formatGeoSelection, isInView, panView, parseCoordinates, pointInView,
  project, unproject, worldView, zoomView,
} from '../src/utils/geoMap.ts'

test('projects WGS84 coordinates onto a north-up, 360 by 180 map', () => {
  assert.deepEqual(project({ latitude: 90, longitude: -180 }), { x: 0, y: 0 })
  assert.deepEqual(project({ latitude: -90, longitude: 180 }), { x: 360, y: 180 })
  const shanghai = { latitude: 31.2, longitude: 121.5 }
  const projected = project(shanghai)
  assert.equal(projected.x, 301.5)
  assert.ok(Math.abs(projected.y - 58.8) < 1e-10)
  assert.equal(unproject(projected).longitude, shanghai.longitude)
  assert.ok(Math.abs(unproject(projected).latitude - shanghai.latitude) < 1e-10)
})

test('converts clicks through the current viewport and rendered dimensions', () => {
  const bounds = { left: 20, top: 10, width: 200, height: 100 }
  assert.deepEqual(pointInView(worldView, bounds, 120, 60), { x: 180, y: 90 })
  const view = { x: 240, y: 30, width: 120, height: 60 }
  assert.deepEqual(pointInView(view, bounds, 120, 60), { x: 300, y: 60 })
  assert.deepEqual(pointInView(view, bounds, 240, -20), { x: 360, y: 30 })
})

test('zooms about a selected point and confines panning to the world', () => {
  const selected = { x: 240, y: 45 }
  const frame = zoomView(worldView, 2, selected)
  assert.deepEqual(frame, { x: 120, y: 22.5, width: 180, height: 90 })
  assert.deepEqual(zoomView(frame, 0.5, selected), worldView)
  assert.deepEqual(panView(frame, 1000, -1000), { x: 180, y: 0, width: 180, height: 90 })
  assert.deepEqual(clampView({ ...frame, x: -1, y: 500 }), { x: 0, y: 90, width: 180, height: 90 })
  assert.ok(isInView(frame, selected))
  assert.ok(!isInView(frame, { x: 20, y: 90 }))
  assert.deepEqual(zoomView(frame, 1000, selected).width, 360 / 64)
})

test('validates coordinate drafts and emits the selected catalog format', () => {
  const shanghai = parseCoordinates(' 31.2 ', '+121.5')
  assert.deepEqual(shanghai, { latitude: 31.2, longitude: 121.5 })
  assert.equal(formatGeoSelection(shanghai!, 'PlusCode'), '31.2,121.5,PlusCode')
  assert.equal(formatGeoSelection(shanghai!, 'MGRS'), '31.2,121.5,MGRS')
  assert.deepEqual(parseCoordinates('-90', '180'), { latitude: -90, longitude: 180 })
  for (const [lat, lon] of [['', '0'], ['90.01', '0'], ['0', '180.1'], ['NaN', '0'], ['0', '0x12']]) {
    assert.equal(parseCoordinates(lat, lon), null)
  }
})
