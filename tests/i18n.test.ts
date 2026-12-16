import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createI18n } from 'vue-i18n'
import zh from '../src/i18n/zh-CN.ts'
import en from '../src/i18n/en-US.ts'
import { defaultColumns, fileSize, orderedColumns, parseColumns, timestamp } from '../src/lib/fileColumns.ts'

test('both languages compile with the same keys and interpolation parameters', () => {
  const params = (value: string) => (value.match(/\{\w+\}/g) ?? []).sort()
  assert.deepEqual(Object.keys(zh).sort(), Object.keys(en).sort())
  for (const key of Object.keys(zh) as (keyof typeof zh)[]) {
    assert.deepEqual(params(zh[key]), params(en[key]), key)
    assert.doesNotMatch(en[key], /\p{Script=Han}/u, key)
  }
  for (const messages of [zh, en]) {
    const { t } = createI18n({ legacy: false, locale: 'test', messages: { test: messages } }).global
    for (const [key, value] of Object.entries(messages)) {
      const args = Object.fromEntries(params(value).map((p) => [p.slice(1, -1), '42']))
      assert.equal(t(key, args), value.replace(/\{\w+\}/g, '42'), key)
    }
  }
})

test('column preferences keep name-only mode, ignore invalid data and retain user field names', () => {
  assert.deepEqual(parseColumns(null), defaultColumns)
  assert.deepEqual(parseColumns([null, 'unknown', 'field:']), defaultColumns)
  assert.deepEqual(parseColumns([]), [])
  assert.deepEqual(orderedColumns(parseColumns(['field:大小', 0, 'size', 'modifiedAt', 'size'])), [
    'modifiedAt',
    'size',
    'field:大小',
  ])
})

test('list formatting distinguishes missing attributes from zero and uses the selected locale', () => {
  assert.equal(fileSize(undefined, 'zh-CN'), '—')
  assert.equal(fileSize(0, 'zh-CN'), '0 B')
  assert.equal(fileSize(1536, 'en-US'), '1.5 KiB')
  const date = new Intl.DateTimeFormat('en-US', { timeZone: 'UTC' })
  assert.equal(timestamp(null, date), '—')
  assert.equal(timestamp(0, date), '1/1/1970')
})
