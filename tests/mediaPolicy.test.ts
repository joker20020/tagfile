import assert from 'node:assert/strict'
import { test } from 'node:test'
import { withBridge } from '@serpens-app/cli/src/assets.mjs'
import { allowLocalMedia } from '../scripts/serpens.mjs'

test('allows generated local image and media URLs without changing script or frame rules', () => {
  const page = `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'self'; img-src 'self' data:; frame-src 'none'">`
  assert.equal(allowLocalMedia(page), `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'self'; img-src 'self' data: blob:; frame-src 'none'; media-src blob:">`)
  assert.throws(() => allowLocalMedia('<head></head>'))
})

test('extends the Serpens 0.4 policy only for local audio and video blobs', () => {
  const page = withBridge('<head></head>', {
    mode: 'isolation', sdkOrigin: 'https://sdk.serpens.invalid', isolationOrigin: 'https://isolation.serpens.invalid',
  })
  assert.equal(allowLocalMedia(page), page.replace("form-action 'none'", "form-action 'none'; media-src blob:"))
})
