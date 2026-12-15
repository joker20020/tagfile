export const defaults = {
  folder: 'Ctrl+O', search: 'Ctrl+F', settings: 'Ctrl+,', devices: 'Ctrl+Shift+S',
  refresh: 'F5', parent: 'Alt+ArrowUp', dual: 'Ctrl+Shift+D', switchPane: 'F6', catalog: 'Ctrl+Shift+T',
  create: 'Ctrl+Shift+N', selectAll: 'Ctrl+A', copy: 'Ctrl+C', cut: 'Ctrl+X', paste: 'Ctrl+V',
  rename: 'F2', recycle: 'Delete', details: 'Alt+Enter', analyze: 'Ctrl+Shift+K',
}
export type Shortcut = keyof typeof defaults
export type Bindings = Record<Shortcut, string>
export const commands = Object.keys(defaults) as Shortcut[]
export const labels: Bindings = {
  folder: '打开工作空间文件夹', search: '搜索文件', settings: '设置', devices: '设备同步',
  refresh: '刷新当前栏', parent: '返回上级目录', dual: '切换单双栏', switchPane: '切换左右栏', catalog: '标签库',
  create: '新建文件夹', selectAll: '全选本页', copy: '复制', cut: '剪切', paste: '粘贴', rename: '重命名',
  recycle: '移到回收区', details: '查看详情', analyze: 'AI 分析',
}
export const storageKey = 'tagfile.shortcuts.v1'

type Key = Pick<KeyboardEvent, 'key' | 'shiftKey' | 'ctrlKey' | 'altKey' | 'metaKey' | 'isComposing'>
export function combination(event: Key): string {
  if (event.isComposing || event.metaKey || ['Control', 'Shift', 'Alt', 'Meta', 'Dead', 'Process'].includes(event.key)) return ''
  const key = event.key.length === 1 ? event.key.toUpperCase() : event.key
  return [event.ctrlKey && 'Ctrl', event.altKey && 'Alt', event.shiftKey && 'Shift', key].filter(Boolean).join('+')
}

export function valid(value: string) {
  if (!value) return true
  if (['Alt+F4', 'Ctrl+F4', 'Alt+Tab', 'Shift+F10', 'Ctrl+Alt+Delete', 'Ctrl+Shift+Escape'].includes(value)) return false
  return /^(?:Ctrl\+)?(?:Alt\+)?(?:Shift\+)?(?:F(?:[1-9]|1[0-2])|Delete)$/.test(value) ||
    /^(?:Ctrl\+(?:Alt\+)?|Alt\+)(?:Shift\+)?(?:[A-Z0-9,]|Enter|Arrow(?:Up|Down|Left|Right))$/.test(value)
}

export function conflict(values: Bindings, command: Shortcut, value: string) {
  return value ? commands.find(other => other !== command && values[other] === value) : undefined
}

export function readBindings(storage: Pick<Storage, 'getItem'>): Bindings {
  try {
    const saved = JSON.parse(storage.getItem(storageKey) || '{}')
    const result = { ...defaults }
    for (const id of commands) {
      if (typeof saved[id] === 'string' && valid(saved[id])) result[id] = saved[id]
    }
    if (!commands.some(id => conflict(result, id, result[id]))) return result
  } catch { /* A damaged or unavailable profile uses the defaults. */ }
  return { ...defaults }
}
