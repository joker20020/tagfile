import { test } from 'node:test'
import assert from 'node:assert/strict'
import { combination, conflict, defaults, readBindings, valid } from '../src/services/shortcuts.ts'

test('defaults are unique, supported and conflict detection excludes the current command', () => {
  const keys = Object.values(defaults)
  assert.equal(new Set(keys).size, keys.length)
  assert.ok(keys.every(valid))
  assert.equal(conflict(defaults, 'copy', 'Ctrl+C'), undefined)
  assert.equal(conflict(defaults, 'copy', 'Ctrl+X'), 'cut')
  assert.equal(conflict({ ...defaults, copy: '' }, 'cut', ''), undefined)
  for (const key of ['Shift+F10', 'Alt+F4', 'Ctrl+Alt+Delete', 'Shift', 'A', 'Ctrl+Tab']) assert.ok(!valid(key))
})

test('normalize keys and preserve custom and cleared choices', () => {
  const key = { ctrlKey: true, altKey: false, shiftKey: true, metaKey: false, isComposing: false, key: 'u' }
  assert.equal(combination(key), 'Ctrl+Shift+U')
  assert.equal(combination({ ...key, isComposing: true }), '')
  const saved = { rename: 'Ctrl+Shift+U', search: '', recycle: 'A' }
  assert.deepEqual(readBindings({ getItem: () => JSON.stringify(saved) }), { ...defaults, rename: 'Ctrl+Shift+U', search: '' })
  for (const data of ['{', '{"rename":"Ctrl+X"}', 'null']) assert.deepEqual(readBindings({ getItem: () => data }), defaults)
})
