import assert from 'node:assert/strict'
import { test } from 'node:test'
import { parseAppearance, contrast, tokens, presets } from '../src/lib/palette.ts'

test('invalid saved appearance never leaks arbitrary CSS values', () => {
  const expected = parseAppearance(null)
  assert.deepEqual(
    parseAppearance({
      preset: '__proto__',
      radius: -2,
      compact: 'true',
      custom: { accent: 'url("file:///tmp")', tint: '#abc' },
    }),
    expected,
  )
  assert.deepEqual(parseAppearance({ preset: ['paper'], radius: 98 }), expected)
  assert.equal(parseAppearance({ preset: 'paper', radius: 0 }).radius, 0)
})

test('light, dark and custom accent text maintain contrast on selected rows and buttons', () => {
  const themes = [
    ...Object.keys(presets).map((preset) => ({ preset })),
    ...['#000000', '#ffffff', '#777777', '#f6ff00', '#0031ff', '#ff0011'].flatMap((accent) =>
      ['#ffffff', '#000000', '#ff0088'].map((tint) => ({ preset: 'custom', custom: { accent, tint } })),
    ),
  ]
  for (const theme of themes) {
    const saved = parseAppearance(theme)
    for (const dark of [true, false]) {
      const colors = tokens(saved, dark)
      for (const bg of [colors.accent, colors.background, colors.sidebar, colors['primary-foreground']]) {
        assert.ok(contrast(colors.primary, bg) >= 4.5, JSON.stringify({ theme, dark, bg, primary: colors.primary }))
      }
    }
    assert.deepEqual(parseAppearance(JSON.parse(JSON.stringify(saved))), saved)
  }
})
