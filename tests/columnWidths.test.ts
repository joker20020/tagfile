import assert from 'node:assert/strict'
import { test } from 'node:test'
import { layoutColumns, parseWidths, type Header } from '../src/lib/fileColumns.ts'

test('persisted column widths accept known ids and discard invalid sizes', () => {
  assert.deepEqual(parseWidths({ name: 140, 'field:项目': 90, unknown: 10, type: 0, size: '12px', tags: 1e10 }), {
    name: 140,
    'field:项目': 90,
  })
  assert.deepEqual(parseWidths(null), {})
})

test('moving a divider leaves earlier columns stable and shares spare width to the right', () => {
  const ids: Header[] = ['name', 'tags', 'size', 'description']
  const auto = layoutColumns(ids, 800, {}, {})
  const wider = layoutColumns(ids, 800, {}, { size: 120 })
  assert.deepEqual(wider.slice(0, 2), auto.slice(0, 2))
  assert.equal(wider[2].width, 120)
  assert.equal(
    wider.reduce((s, c) => s + c.width, 0),
    800,
  )
  assert.equal(wider[3].width, auto[3].width - 44)
})

test('minimum widths follow translated labels without overwriting stored preferences', () => {
  const ids: Header[] = ['name', 'modifiedAt', 'field:空间']
  const saved = { name: 80, modifiedAt: 60, 'field:空间': 50 }
  const fitted = (date: number) =>
    layoutColumns(ids, 120, { modifiedAt: date, 'field:空间': 190 }, saved).map((c) => c.width)
  assert.deepEqual(fitted(90), [80, 90, 190])
  assert.deepEqual(fitted(50), [80, 60, 190])
})
