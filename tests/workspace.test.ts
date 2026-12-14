import assert from 'node:assert/strict'
import { afterEach, test } from 'node:test'
import { clearMocks, mockIPC } from '@serpens-app/api/mocks'
import { integrationAction, workspaceCommand } from '../src/services/workspace.ts'

afterEach(clearMocks)

test('workspace commands use the selected pane and fixed capability scope', async () => {
  mockIPC((command, args) => ({ command, args }))
  const result = await workspaceCommand('right', 'entries.open', { entryId: 'a', scope: 'other', workspaceId: 'left' })
  assert.deepEqual(result, { command: 'entries.open', args: { entryId: 'a', scope: 'active', workspaceId: 'right' } })
})

test('device configuration and workspace actions retain separate routes', async () => {
  mockIPC((command, args, options) => [command, args, options?.timeoutMs])
  for (const service of ['ai', 'sync'] as const) {
    const args = { scope: 'active', action: 'state', values: {} }
    assert.deepEqual(await integrationAction(service, 'state', {}),
      [service === 'ai' ? 'ai.settings' : 'sync.device', args, 180_000])
    assert.deepEqual(await integrationAction(service, 'state', {}, 'docs'),
      [service + '.workspace', { ...args, workspaceId: 'docs' }, 180_000])
  }
})
