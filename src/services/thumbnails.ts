import { invoke } from '@serpens-app/api/core'

const cache = new Map<string, string>()
const queue: Array<() => void> = []
let active = 0

export async function thumbnail(workspaceId: string, entryId: string, revision: number, signal: AbortSignal) {
  const key = [workspaceId, entryId, revision].join('/')
  if (cache.has(key)) return cache.get(key)!
  if (active >= 2) await new Promise<void>((resolve) => queue.push(resolve))
  active++
  try {
    if (signal.aborted) return ''
    const src = await invoke<string>('files.thumbnail', { scope: 'active', workspaceId, entryId }, { signal })
    if (src && !signal.aborted) {
      if (cache.size >= 120) cache.delete(cache.keys().next().value!)
      cache.set(key, src)
    }
    return src
  } catch {
    return ''
  } finally {
    active--
    queue.shift()?.()
  }
}
