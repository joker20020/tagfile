import { invoke } from '@serpens-app/api/core'

const longOperation = { timeoutMs: 180_000 }

export function workspaceCommand<T = unknown>(
  workspaceId: string, command: string, args: Record<string, unknown> = {},
) {
  return invoke<T>(command, { ...args, scope: 'active', workspaceId }, longOperation)
}

const routes = {
  ai: { device: 'ai.settings', workspace: 'ai.workspace' },
  sync: { device: 'sync.device', workspace: 'sync.workspace' },
} as const

export function integrationAction<T>(
  service: keyof typeof routes, action: string, values: Record<string, unknown>, workspaceId?: string,
) {
  const route = routes[service]
  if (workspaceId !== undefined) return workspaceCommand<T>(workspaceId, route.workspace, { action, values })
  return invoke<T>(route.device, { scope: 'active', action, values }, longOperation)
}
