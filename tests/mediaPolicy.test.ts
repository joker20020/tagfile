import assert from 'node:assert/strict'
import { test } from 'node:test'
import { withBridge } from '@serpens-app/cli/src/assets.mjs'

for (const mode of ['brownfield', 'isolation']) {
  test(`Serpens ${mode} allows local media without network or frame expansion`, () => {
    const page = withBridge('<head></head>', {
      mode, sdkOrigin: 'https://sdk.serpens.invalid', isolationOrigin: 'https://isolation.serpens.invalid',
    })
    const rules = page.match(/Content-Security-Policy" content="([^"]+)"/)![1].split('; ')
    assert.deepEqual(rules.filter(rule => rule.startsWith('media-src')), ['media-src blob:'])
    assert.ok(rules.includes("default-src 'none'"))
    assert.ok(rules.includes("script-src 'self' https://sdk.serpens.invalid"))
    assert.ok(rules.includes(mode === 'isolation' ? 'frame-src https://isolation.serpens.invalid' : "frame-src 'none'"))
  })
}
