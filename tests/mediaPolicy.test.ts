import assert from 'node:assert/strict'
import { test } from 'node:test'
import { allowLocalMedia } from '../scripts/serpens.mjs'

test('allows generated local image and video URLs without changing script or frame rules', () => {
  const page = `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'self'; img-src 'self' data:; frame-src 'none'">`
  assert.equal(allowLocalMedia(page), `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'self'; img-src 'self' data: blob:; frame-src 'none'; media-src blob:">`)
  assert.throws(() => allowLocalMedia('<head></head>'))
})
