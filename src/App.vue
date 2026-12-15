<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, shallowRef, watch } from 'vue'
import { ArrowDown, ArrowLeft, Close, CollectionTag, Connection, CopyDocument, Delete, Document, Edit, Expand, Fold, Folder,
  FolderAdd, Grid, Link, List, MagicStick, Moon, MoreFilled, Refresh, Scissor, Search, Setting, Sunny, Tickets, View } from '@element-plus/icons-vue'
import { ElMessageBox, type DropdownInstance } from 'element-plus'
import { workspaceCommand } from './services/workspace'
import { listen } from '@serpens-app/api/event'
import { invoke } from '@serpens-app/api/core'
import { notify } from './services/notify'
import { combination, commands, readBindings, storageKey } from './services/shortcuts'
import CatalogPanel, { type Field } from './components/CatalogPanel.vue'
import JobsView from './views/JobsView.vue'
import AiPanel from './components/AiPanel.vue'
import SyncView from './views/SyncView.vue'
import ExternalLinkPanel from './components/ExternalLinkPanel.vue'
import FilePreview from './components/FilePreview.vue'
import SettingsView from './views/SettingsView.vue'
import WorkspacesView from './views/WorkspacesView.vue'
import { useTheme } from './services/theme'
import TitleBar from './components/TitleBar.vue'

interface Space { id: string; name: string; path: string; directory: string; available: boolean }
interface Entry {
  id: string; name: string; path: string; directory: boolean; revision: number; tags: string[]
  fields: Record<string, unknown>; kind: string; targetKind?: string | null; contentState?: string
  workspaceId?: string; workspaceName?: string; externalPath?: string
}
interface Page { entries: Entry[]; total: number; directoryId?: string }
interface LinkedLocation { entry: Entry; path: string; offline: boolean }
interface LinkedPage {
  entries: { path: string; name: string; directory: boolean }[]; total: number; offline: boolean
}
interface Pane {
  space: Space | null; link: LinkedLocation | null
  directory: string; directoryId: string; entries: Entry[]; query: string; appliedQuery: string
  page: number; total: number; marked: string[]; selected: Entry | null; revision: number
}
type Side = 'left' | 'right'
type ViewName = 'files' | 'workspaces' | 'devices' | 'ai' | 'jobs' | 'settings'
type FileAction = 'create' | 'rename' | 'move' | 'copy'
interface AnalysisTarget { entryIds: string[]; directoryId: string | null; label: string; external: boolean }
interface CopyDrag { token: string; source: Side; workspaceId: string; entries: Entry[] }
interface FileClipboard { action: 'copy' | 'move'; workspaceId: string; entries: Entry[] }

const fileMime = 'application/x-tagfile-file-copy'
const tagMime = 'application/x-tagfile-tag'
const labels = { left: '左栏', right: '右栏' }
const views = { files: '文件', workspaces: '工作空间', devices: '设备同步', ai: 'AI 助手', jobs: '后台任务', settings: '设置' }
const viewIcons = { files: Folder, workspaces: FolderAdd, devices: Connection, ai: MagicStick, jobs: Tickets, settings: Setting }
const fileActionLabels = { create: '新建文件夹', rename: '重命名', move: '移动到文件夹', copy: '复制' }

function newPane(space: Space | null = null, directory = space?.directory ?? ''): Pane {
  return { space, link: null, directory, directoryId: '', entries: [], query: '', appliedQuery: '', page: 1, total: 0,
    marked: [], selected: null, revision: 0 }
}

const panes = reactive({ left: newPane(), right: newPane() })
const focused = ref<Side>('left')
const dual = ref(true)
const visibleSides = computed<Side[]>(() => dual.value ? ['left', 'right'] : ['left'])
const currentPane = computed(() => panes[focused.value])
const spaces = ref<Space[]>([])
const active = computed(() => currentPane.value.space)
const hasWorkspace = computed(() => visibleSides.value.some(side => panes[side].space))
const view = ref<ViewName>('files')
const visited = ref(new Set<ViewName>())
const layout = ref('列表')
const across = ref(false)
const { themePreference, dark, setTheme } = useTheme()
const busy = ref(false)
const narrowLayout = window.matchMedia('(max-width: 700px)')
const narrow = ref(narrowLayout.matches)
const sidebarPreference = ref<boolean | null>(null)
const sidebarCollapsed = computed(() => sidebarPreference.value ?? narrow.value)
const clipboard = shallowRef<FileClipboard | null>(null)
const context = shallowRef<{ side: Side; entry?: Entry; x: number; y: number } | null>(null)
const contextMenu = ref<DropdownInstance>()
const contextAnchor = ref<HTMLElement>()
const contextEntries = computed(() => {
  const target = context.value
  return target?.entry ? chosen(target.side, target.entry).filter(item => inWorkspace(item, target.side)) : []
})
function canPasteTo(side: Side) {
  return !!clipboard.value?.entries.length && visibleSides.value.some(source => paneSpaceId(source) === clipboard.value?.workspaceId)
    && !panes[side].link && !!panes[side].space?.available
}
const canPaste = computed(() => !!context.value && canPasteTo(context.value.side))
const drag = shallowRef<CopyDrag | null>(null)
const dropSide = ref<Side | null>(null)
const detailsOpen = ref(false)
const detailSize = ref<number | string>('40%')
const detailSide = ref<Side>('left')
const detail = computed(() => panes[detailSide.value].selected)
const analysisOpen = ref(false)
const analysisTarget = shallowRef<AnalysisTarget | null>(null)
const analysisRevision = ref(0)
const tag = ref('')
const fields = ref<Field[]>([])
const fieldName = ref('')
const fieldValue = ref('')
const lastEdit = ref<{ entryId: string; operationId: string } | null>(null)
const catalogOpen = ref(false)
const trashOpen = ref(false)
const trash = ref<Entry[]>([])
const operationOpen = ref(false)
const fileAction = ref<FileAction>('create')
const destination = ref('')
const operationEntry = shallowRef<Entry | null>(null)
const operationPath = computed(() => {
  const value = destination.value.trim()
  const entry = operationEntry.value
  if (!entry || fileAction.value === 'create' || fileAction.value === 'copy') return value
  const parent = fileAction.value === 'rename' ? parts(entry.path).at(-2)?.path ?? '' : value.replace(/\\/g, '/').replace(/\/+$/, '')
  return [parent, fileAction.value === 'rename' ? value : entry.name].filter(Boolean).join('/')
})
const validDestination = computed(() => {
  if (fileAction.value === 'rename' && (!destination.value.trim() || /[\\/]/.test(destination.value))) return false
  return Boolean(operationPath.value) && operationPath.value !== operationEntry.value?.path
})
const usedTags = computed(() => [...new Set(currentPane.value.entries.flatMap(item => item.tags))])
const workspaceId = computed(() => active.value?.id ?? '')
let removeSubscription: (() => Promise<void>) | undefined
let reloadPending = false
let refreshing = false
let registryRefreshing = false
let availabilityTimer: number | undefined

function changeView(target: string) {
  if (!(target in views)) return
  view.value = target as ViewName
  visited.value.add(view.value)
  detailsOpen.value = false
  catalogOpen.value = false
  contextMenu.value?.handleClose()
  if (target === 'workspaces') void refreshWorkspaceStatus().catch(() => { /* Use the explicit refresh action. */ })
}

function paneSpaceId(side: Side) { return panes[side].space?.id ?? '' }

function focusPane(side: Side) {
  if (!busy.value) focused.value = side
}

function updateSidebar(event: MediaQueryListEvent) { narrow.value = event.matches }

function toggleSidebar() {
  sidebarPreference.value = !sidebarCollapsed.value
  try { localStorage.setItem('tagfile-sidebar-collapsed', String(sidebarPreference.value)) } catch { /* Session preference. */ }
}

const shortcuts = ref(readBindings({ getItem: key => localStorage.getItem(key) }))
watch(shortcuts, values => {
  try { localStorage.setItem(storageKey, JSON.stringify(values)) }
  catch { notify('warning', '无法保存快捷键，更改仅在本次运行中有效。') }
})

function onShortcut(event: KeyboardEvent) {
  if (event.defaultPrevented || event.isComposing || event.keyCode === 229) return
  const target = event.target
  if (target instanceof HTMLElement && (target.isContentEditable ||
    target.closest('input,textarea,select,[role="textbox"],[role="combobox"],.el-popper,.el-overlay,video,audio'))) return
  const value = combination(event)
  const command = value && commands.find(id => shortcuts.value[id] === value)
  if (!command) return
  if (Array.from(document.querySelectorAll<HTMLElement>('.el-overlay,.el-popper[aria-hidden="false"]'))
    .some(item => item.offsetHeight && !item.classList.contains('el-tooltip__popper') &&
      (item.classList.contains('el-overlay') || item.querySelector('[role="menu"],[role="listbox"]')))) return
  const global = ['settings', 'devices', 'folder', 'search'].includes(command)
  if (!global && view.value !== 'files') return
  if (['copy', 'cut', 'selectAll'].includes(command) && window.getSelection()?.toString()) return
  event.preventDefault()
  if (busy.value || event.repeat) return
  const side = focused.value
  const pane = panes[side]
  if (command === 'settings' || command === 'devices') return changeView(command)
  if (command === 'folder') return void chooseFolder()
  if (command === 'dual' && hasWorkspace.value) return toggleDual()
  if (command === 'switchPane' && dual.value) {
    const next = otherSide(side)
    focusPane(next)
    document.querySelector<HTMLElement>('[data-pane="' + next + '"]')?.focus()
    return
  }
  if (!pane.space?.available) return
  if (command === 'search') {
    if (view.value !== 'files') changeView('files')
    void nextTick(() => document.getElementById('file-search-' + side)?.focus())
    return
  }
  if (command === 'refresh') return void goToPage(side, pane.page)
  if (command === 'parent' && (pane.directory || pane.link)) return void goUp(side)
  if (pane.link) return
  if (command === 'catalog') { catalogOpen.value = true; return }
  if (command === 'create') return planFileAction('create')
  if (command === 'selectAll') {
    pane.marked = pane.entries.filter(item => inWorkspace(item, side)).map(item => item.id)
    return
  }
  if (command === 'paste') return void executeFileCommand(command, side, undefined, [])
  const items = chosen(side).filter(item => pane.entries.some(row => row.id === item.id) && inWorkspace(item, side))
  if (!items.length || (command !== 'details' && !items.every(item => copyable(item, side)))) return
  void executeFileCommand(command, side, items[0], items)
}

async function run(work: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  try { await work() }
  catch (failure) { notify('error', failure instanceof Error && failure.message
    ? failure.message : '操作未完成。请检查文件夹后重试。') }
  finally {
    busy.value = false
    flushReload()
  }
}

function requestReload() {
  reloadPending = true
  flushReload()
}

function flushReload() {
  if (!reloadPending || busy.value || refreshing) return
  reloadPending = false
  refreshing = true
  void reloadAll().catch(() => { /* Explicit refresh can report an unavailable location. */ }).finally(() => {
    refreshing = false
    flushReload()
  })
}

function operate<T = unknown>(command: string, args: Record<string, unknown> = {}) {
  const target = typeof args.workspaceId === 'string' ? args.workspaceId : workspaceId.value
  return workspaceCommand<T>(target, command, args)
}

async function load(side: Side) {
  const pane = panes[side]
  const space = pane.space
  if (!space?.available) return
  const revision = ++pane.revision
  const query = pane.query.trim()
  const offset = (pane.page - 1) * 100
  const link = pane.link
  if (link) {
    const page = await operate<LinkedPage>('links.browse', {
      workspaceId: space.id, entryId: link.entry.id, path: link.path, offset, limit: 100,
    })
    if (revision !== pane.revision || space.id !== paneSpaceId(side)) return
    link.offline = page.offline
    pane.entries = page.entries.map(item => ({
      id: link.entry.id + '/' + item.path, path: link.entry.path + '/' + item.path, externalPath: item.path,
      name: item.name, directory: item.directory, revision: 0, kind: 'external', tags: [], fields: {},
    }))
    pane.total = page.total
    if (pane.page > 1 && !pane.entries.length) {
      pane.page = Math.max(1, Math.ceil(page.total / 100))
      await load(side)
    }
    return
  }
  const result = across.value && query
    ? await invoke<Page>('entries.searchSpaces', {
        scope: 'active', workspaceIds: spaces.value.filter(item => item.available).map(item => item.id),
        query, offset, limit: 100,
      }, { timeoutMs: 30_000 })
    : await operate<Page>('entries.list', { workspaceId: space.id, directory: pane.directory, query, offset, limit: 100 })
  if (revision !== pane.revision || space.id !== paneSpaceId(side)) return
  pane.appliedQuery = query
  pane.entries = result.entries
  pane.total = result.total
  if (result.directoryId !== undefined) pane.directoryId = result.directoryId
  const refreshed = result.entries.find(item => item.id === pane.selected?.id)
  if (refreshed) pane.selected = refreshed
  else if (pane.selected && !query && pane.page === 1) pane.selected = null
  if (pane.page > 1 && !result.entries.length) {
    pane.page = Math.max(1, Math.ceil(result.total / 100))
    await load(side)
  }
}

async function reloadAll() {
  const loads = await Promise.allSettled(visibleSides.value.map(load))
  const failure = loads.find(result => result.status === 'rejected')
  if (failure?.status === 'rejected') throw failure.reason
}

function listSpaces() {
  return invoke<{ workspaces: Space[]; active: string | null; panes?: Partial<Record<Side, string>> }>(
    'workspace.list', { scope: 'active' })
}

async function getSpaces() {
  const result = await listSpaces()
  spaces.value = result.workspaces
  return result
}

async function refreshWorkspaceStatus(explicit = false) {
  if ((!explicit && (busy.value || document.hidden)) || registryRefreshing) return
  registryRefreshing = true
  try {
    const result = await listSpaces()
    if (!explicit && busy.value) return
    spaces.value = result.workspaces
    const reload: Side[] = []
    for (const side of ['left', 'right'] as const) {
      const pane = panes[side]
      const previous = pane.space
      if (!previous) continue
      const current = result.workspaces.find(space => space.id === previous.id)
      if (!current) {
        await mountPane(side, null)
        continue
      }
      pane.space = current
      if (previous.available === current.available && previous.path === current.path) continue
      pane.revision++
      pane.entries = []
      pane.marked = []
      pane.selected = null
      pane.total = 0
      if (side === detailSide.value) detailsOpen.value = false
      if (current.available && visibleSides.value.includes(side)) reload.push(side)
    }
    await Promise.all(reload.map(async side => {
      const pane = panes[side]
      const id = paneSpaceId(side)
      try { await load(side) }
      catch (failure) {
        if (paneSpaceId(side) !== id || !pane.space?.available) return
        if (!pane.directory && !pane.link) throw failure
        pane.directory = ''
        pane.link = null
        pane.page = 1
        await load(side)
      }
    }))
  } finally { registryRefreshing = false }
}

async function mountPane(side: Side, space: Space | null, directory?: string) {
  finishDrag()
  Object.assign(panes[side], { ...newPane(space, directory), revision: panes[side].revision + 1 })
  if (!space?.available) return
  try { await load(side) }
  catch (failure) {
    if (!panes[side].directory) throw failure
    panes[side].directory = ''
    await load(side)
  }
}

async function openPane(side: Side, id: string, directory?: string) {
  const space = await operate<Space>('workspace.openPane', { workspaceId: id, side })
  await mountPane(side, space, directory)
  try { localStorage.setItem('tagfile-workspace-' + side, id) } catch { /* Session preference. */ }
}

async function initializePanes() {
  const result = await getSpaces()
  for (const side of ['left', 'right'] as const) {
    let preferred = result.panes?.[side]
    try { preferred ??= localStorage.getItem('tagfile-workspace-' + side) ?? undefined } catch { /* Session preference. */ }
    const space = spaces.value.find(item => item.id === preferred)
      ?? spaces.value.find(item => item.id === result.active)
    if (space) await openPane(side, space.id, side === 'left' ? undefined : '')
  }
}

watch([workspaceId, () => active.value?.available], async ([id, available]) => {
  fields.value = []
  lastEdit.value = null
  if (!id || !available) return
  try {
    const catalog = await operate<{ fields: Field[] }>('catalog.read', { workspaceId: id, directory: '' })
    if (workspaceId.value === id && active.value?.available) fields.value = catalog.fields
  } catch { /* Explicit catalog refresh remains available. */ }
})

async function chooseFolder() {
  const side = focused.value
  await run(async () => {
    const space = await invoke<Space | null>('workspace.choosePane', { action: 'open', side }, { timeoutMs: 180_000 })
      .catch(error => {
        if (error instanceof Error && error.message === 'NOT_FOUND') return null
        throw error
      })
    if (!space) return
    await getSpaces()
    changeView('files')
    await mountPane(side, space)
    try { localStorage.setItem('tagfile-workspace-' + side, space.id) } catch { /* Session preference. */ }
    if (!panes[otherSide(side)].space) await openPane(otherSide(side), space.id, '')
  })
}

async function switchSpace(id: string, side = focused.value) {
  if (id === paneSpaceId(side)) return
  await run(async () => {
    focused.value = side
    await openPane(side, id)
  })
}

async function locateWorkspace(id: string) {
  await run(async () => {
    const result = await invoke<Space | null>('workspace.locate', { action: 'open', workspaceId: id }, { timeoutMs: 180_000 })
      .catch(error => {
        if (error instanceof Error && error.message === 'NOT_FOUND') return null
        throw error
      })
    if (result) {
      await refreshWorkspaceStatus(true)
      notify('success', '工作空间已重新连接。')
    }
  })
}

async function forgetWorkspace(id: string) {
  const space = spaces.value.find(item => item.id === id)
  if (!space) return
  try {
    await ElMessageBox.confirm(`将「${space.name}」从此设备的工作空间列表移除？原文件和空间数据会保留在文件夹中。`,
      '移除工作空间', { type: 'warning', confirmButtonText: '移除', cancelButtonText: '取消' })
  } catch { return }
  await run(async () => {
    await operate('workspace.forget', { workspaceId: id })
    await getSpaces()
    for (const side of ['left', 'right'] as const) {
      if (paneSpaceId(side) !== id) continue
      await mountPane(side, null)
      try { localStorage.removeItem('tagfile-workspace-' + side) } catch { /* Session preference. */ }
    }
    if (clipboard.value?.workspaceId === id) clipboard.value = null
    notify('success', '已从此设备移除工作空间。')
  })
}

async function navigate(side: Side, path: string) {
  await run(async () => {
    focused.value = side
    const pane = panes[side]
    pane.link = null
    pane.directory = path
    pane.directoryId = ''
    pane.selected = null
    pane.marked = []
    pane.query = ''
    pane.page = 1
    await load(side)
  })
}

async function goToPage(side: Side, page = 1) {
  await run(async () => {
    focused.value = side
    panes[side].page = page
    await load(side)
  })
}

async function searchTags(value: string) {
  currentPane.value.query = value
  await goToPage(focused.value)
}

function toggleDual() {
  dual.value = !dual.value
  if (!dual.value) {
    finishDrag()
    focused.value = 'left'
    if (detailSide.value === 'right') detailsOpen.value = false
  }
  try { localStorage.setItem('tagfile-dual', String(dual.value)) } catch { /* Session preference. */ }
  if (dual.value) void run(reloadAll)
}

function inWorkspace(entry: Entry, side = focused.value) {
  return !entry.workspaceId || entry.workspaceId === paneSpaceId(side)
}

async function selectEntry(side: Side, entry: Entry) {
  if (busy.value) return
  focused.value = side
  if (!inWorkspace(entry, side)) {
    await switchSpace(entry.workspaceId!, side)
    if (!inWorkspace(entry, side)) return
  }
  panes[side].selected = entry
  if (detailsOpen.value) inspect(side)
}

async function openEntry(side: Side, entry: Entry) {
  if (busy.value) return
  await selectEntry(side, entry)
  if (!inWorkspace(entry, side)) return
  const link = panes[side].link
  if (link && entry.externalPath !== undefined) {
    if (entry.directory) await navigateLinked(side, link.entry, entry.externalPath)
    else if (!link.offline) await run(async () => {
      await operate('links.openChild', { workspaceId: paneSpaceId(side), entryId: link.entry.id, path: entry.externalPath })
    })
    return
  }
  if (entry.directory) await navigate(side, entry.path)
  else if (entry.kind === 'link' && entry.targetKind === 'directory' && entry.contentState !== 'notDownloaded') {
    await navigateLinked(side, entry, '')
  }
  else if (entry.contentState !== 'notDownloaded') await run(async () => {
    await operate('entries.open', { workspaceId: paneSpaceId(side), entryId: entry.id })
  })
}

async function navigateLinked(side: Side, entry: Entry, path: string) {
  await run(async () => {
    const pane = panes[side]
    const previous = { ...pane }
    focused.value = side
    Object.assign(pane, {
      ...newPane(pane.space, parts(entry.path).at(-2)?.path ?? ''),
      link: { entry, path, offline: false }, revision: pane.revision,
    })
    try {
      await load(side)
    } catch (error) {
      Object.assign(pane, { ...previous, revision: pane.revision })
      throw error
    }
  })
}

function goUp(side: Side) {
  const pane = panes[side]
  if (pane.link?.path) {
    return navigateLinked(side, pane.link.entry, parts(pane.link.path).at(-2)?.path ?? '')
  }
  return navigate(side, pane.link ? pane.directory : parts(pane.directory).at(-2)?.path ?? '')
}

function inspect(side: Side) {
  const entry = panes[side].selected
  if (!entry || !inWorkspace(entry, side)) return
  detailSide.value = side
  focused.value = side
  detailsOpen.value = true
}

function markEntry(side: Side, entry: Entry, marked: boolean) {
  if (busy.value || entry.externalPath !== undefined || !inWorkspace(entry, side)) return
  focused.value = side
  const pane = panes[side]
  pane.marked = marked ? [...new Set([...pane.marked, entry.id])] : pane.marked.filter(id => id !== entry.id)
}

function chosen(side: Side, fallback?: Entry) {
  const pane = panes[side]
  return pane.marked.length && (!fallback || pane.marked.includes(fallback.id))
    ? pane.entries.filter(item => pane.marked.includes(item.id))
    : fallback ? [fallback] : pane.selected ? [pane.selected] : []
}

async function bulk(changes: Record<string, unknown>, target?: Entry) {
  const pane = focused.value
  const items = target ? [target] : chosen(pane)
  if (!items.length || items.some(item => item.externalPath !== undefined || !inWorkspace(item, pane))) return false
  let saved = false
  await run(async () => {
    const results = await operate<{ id: string; entry?: Entry; operationId: string; error?: string }[]>('entries.bulk', {
      items: items.map(item => ({ id: item.id, revision: item.revision })), changes, operationId: crypto.randomUUID(),
    })
    const updated = results.find(result => result.id === panes[pane].selected?.id)
    if (updated?.entry) {
      panes[pane].selected = updated.entry
      lastEdit.value = { entryId: updated.id, operationId: updated.operationId }
    }
    const failures = results.flatMap(result => result.error ? [result.error] : [])
    if (failures.length) notify('error', failures.join(' · '))
    saved = !failures.length
    await reloadAll()
  })
  return saved
}

async function addTag() {
  const values = tag.value.split(/[,，]/).map(value => value.trim()).filter(Boolean)
  if (!values.length) return
  if (await bulk({ tags: values })) tag.value = ''
}

async function saveField() {
  const name = fieldName.value.trim()
  if (!name) return
  const type = fields.value.find(field => field.name === name)?.type
  let value: unknown = fieldValue.value
  if (type === 'number') value = fieldValue.value.trim() ? Number(fieldValue.value) : null
  if (type === 'bool') value = ['true', '是', '1'].includes(fieldValue.value.trim().toLowerCase())
  if (type === 'multi') value = fieldValue.value.split(/[,，]/).map(item => item.trim()).filter(Boolean)
  await bulk({ field: name, value })
}

async function manage(action: string, path = '', entry = currentPane.value.selected) {
  await run(async () => {
    await operate('entries.action', { action, path, entryId: entry?.id ?? '', operationId: crypto.randomUUID() })
    if (action === 'copy') notify('success', '已提交复制任务，可在后台任务查看进度。')
    else {
      if (action === 'move' && entry?.directory) updateBrowsedDirectory(workspaceId.value, entry.path, path, true)
      currentPane.value.selected = null
      currentPane.value.marked = []
    }
    detailsOpen.value = operationOpen.value = false
    if (trashOpen.value) trash.value = await operate<Entry[]>('entries.trash')
    await reloadAll()
  })
}

function planFileAction(action: FileAction) {
  fileAction.value = action
  operationEntry.value = action === 'create' ? null : currentPane.value.selected
  const entry = operationEntry.value
  const parent = entry ? parts(entry.path).at(-2)?.path ?? '' : ''
  destination.value = action === 'create' ? (currentPane.value.directory ? currentPane.value.directory + '/' : '')
    : action === 'rename' ? entry?.name ?? '' : action === 'move' ? parent : entry?.path ?? ''
  operationOpen.value = true
}

function submitFileAction() {
  if (!validDestination.value) return
  void manage(fileAction.value === 'rename' ? 'move' : fileAction.value, operationPath.value, operationEntry.value)
}

async function addLink(kind: string, rebind = false) {
  const side = rebind ? detailSide.value : focused.value
  await run(async () => {
    await operate('links.choose', { workspaceId: paneSpaceId(side), kind, entryId: rebind ? detail.value?.id : '',
      directory: panes[side].directory,
      operationId: crypto.randomUUID() })
    await reloadAll()
  })
}

async function fileCommand(command: string) {
  if (command === 'trash') await run(async () => { trash.value = await operate<Entry[]>('entries.trash'); trashOpen.value = true })
  else if (command === 'scan') await run(async () => { await operate('entries.scan'); notify('success', '已提交扫描任务。') })
  else if (command === 'forget') await forgetWorkspace(workspaceId.value)
}

async function purgeEntry(entry: Entry) {
  const owner = workspaceId.value
  try {
    await ElMessageBox.confirm(`永久删除「${entry.name}」？删除后无法从回收区还原。`,
      '永久删除', { confirmButtonText: '永久删除', cancelButtonText: '取消', type: 'warning' })
  } catch { return }
  if (!trashOpen.value || workspaceId.value !== owner) return
  await run(async () => {
    try {
      await operate('entries.action', { action: 'purge', entryId: entry.id, path: '', operationId: crypto.randomUUID() })
      notify('success', '已永久删除。')
    } finally {
      trash.value = await operate<Entry[]>('entries.trash')
    }
  })
}

function otherSide(side: Side): Side { return side === 'left' ? 'right' : 'left' }

function copyable(entry: Entry, side = focused.value) {
  return entry.externalPath === undefined && inWorkspace(entry, side) && entry.contentState !== 'notDownloaded'
}

function canAnalyze(entry: Entry, side = focused.value) {
  return copyable(entry, side) && !(entry.kind === 'link' && entry.targetKind === 'directory')
}

function startAnalysis(side: Side, entry?: Entry) {
  const space = panes[side].space
  if (!space?.available || panes[side].link) return
  focused.value = side
  const selection = chosen(side, entry)
  if (selection.some(item => !canAnalyze(item, side))) return
  const folder = selection.length === 1 && selection[0].directory ? selection[0] : null
  if (!folder && selection.some(item => item.directory)) {
    notify('info', '请选择一个文件夹，或选择需要分析的文件。')
    return
  }
  const pane = panes[side]
  if (!selection.length && pane.directory && !pane.directoryId) return
  const link = selection.length === 1 && selection[0].kind === 'link' ? selection[0] : null
  analysisTarget.value = {
    entryIds: folder ? [] : selection.map(item => item.id),
    directoryId: folder?.id ?? link?.id ?? (selection.length ? null : pane.directoryId),
    label: selection.length > 1 ? `已选 ${selection.length} 个文件` : (folder?.path ?? selection[0]?.path ?? pane.directory) || space.name,
    external: Boolean(link),
  }
  analysisOpen.value = true
}

function jobCompleted(kind: string) {
  if (kind === 'ai.analyze') analysisRevision.value += 1
}

async function showFileMenu(event: MouseEvent | KeyboardEvent, side: Side, entry?: Entry) {
  if (event instanceof KeyboardEvent && event.key !== 'ContextMenu' && !(event.shiftKey && event.key === 'F10')) return
  event.preventDefault()
  event.stopPropagation()
  if (busy.value) return
  if (!panes[side].space?.available || (!entry && panes[side].link)) return
  focused.value = side
  const bounds = (event.target as Element | null)?.getBoundingClientRect()
  const [x, y] = event instanceof MouseEvent && (event.clientX || event.clientY)
    ? [event.clientX, event.clientY] : [bounds?.left ?? 0, bounds?.bottom ?? 0]
  contextMenu.value?.handleClose()
  context.value = { side, entry, x, y }
  if (entry && inWorkspace(entry, side)) void selectEntry(side, entry)
  await nextTick()
  contextMenu.value?.handleOpen()
  contextMenu.value?.popperRef?.updatePopper()
}

function updateBrowsedDirectory(workspace: string, previous: string, replacement: string, keepSuffix = false) {
  for (const pane of Object.values(panes)) {
    if (pane.space?.id !== workspace) continue
    if (pane.directory !== previous && !pane.directory.startsWith(previous + '/')) continue
    const directory = replacement + (keepSuffix ? pane.directory.slice(previous.length) : '')
    Object.assign(pane, { ...newPane(pane.space, directory), revision: pane.revision + 1 })
  }
}

async function recycleEntries(side: Side, entries: Entry[]) {
  if (!entries.length) return
  const space = paneSpaceId(side)
  try {
    await ElMessageBox.confirm(entries.length === 1 ? `将「${entries[0].name}」移到回收区？` : `将选中的 ${entries.length} 项移到回收区？`,
      '删除条目', { confirmButtonText: '移到回收区', cancelButtonText: '取消', type: 'warning' })
  } catch { return }
  if (space !== paneSpaceId(side) || busy.value) return
  const removed = new Set<string>()
  const failures: string[] = []
  await run(async () => {
    for (const entry of entries) {
      try {
        await operate('entries.action', { workspaceId: space, action: 'recycle', entryId: entry.id, path: '',
          operationId: crypto.randomUUID() })
        removed.add(entry.id)
        if (entry.directory) updateBrowsedDirectory(space, entry.path, parts(entry.path).at(-2)?.path ?? '')
      } catch { failures.push(entry.name) }
    }
    const pane = panes[side]
    pane.marked = pane.marked.filter(id => !removed.has(id))
    if (pane.selected && removed.has(pane.selected.id)) pane.selected = null
    if (detailsOpen.value && !detail.value) detailsOpen.value = false
    if (clipboard.value?.action === 'move') clipboard.value = { ...clipboard.value,
      entries: clipboard.value.entries.filter(entry => !removed.has(entry.id)) }
    if (removed.size) notify('success', `已将 ${removed.size} 项移到回收区。`)
    if (failures.length) notify('error', '无法删除 ' + failures.join('、'))
    await reloadAll()
  })
}

async function contextCommand(command: string) {
  const target = context.value
  if (!target || busy.value) return
  return executeFileCommand(command, target.side, target.entry, contextEntries.value)
}

async function executeFileCommand(command: string, side: Side, entry: Entry | undefined, entries: Entry[]) {
  if (command === 'details' && entry) {
    await selectEntry(side, entry)
    await inspect(side)
  } else if (command === 'open' && entry) {
    await openEntry(side, entry)
  } else if ((command === 'rename' || command === 'move') && entry && entries.length === 1) {
    await selectEntry(side, entry)
    planFileAction(command)
  } else if (command === 'analyze' && entry) {
    startAnalysis(side, entry)
  } else if ((command === 'cut' || command === 'copy') && entries.length && entries.every(item => copyable(item, side))) {
    clipboard.value = { action: command === 'cut' ? 'move' : 'copy', workspaceId: paneSpaceId(side), entries }
    notify('info', `已${command === 'cut' ? '剪切' : '复制'} ${entries.length} 项。请在目标目录打开右键菜单并选择「粘贴」。`)
  } else if (command === 'paste' && clipboard.value && canPasteTo(side) && (!entry || inWorkspace(entry, side))) {
    const current = clipboard.value
    const directory = entry?.directory ? entry.path : panes[side].directory
    const transferred = await transferTo(current.entries, current.workspaceId, side, directory, current.action)
    if (clipboard.value === current && current.action === 'move') {
      clipboard.value = { ...current, entries: current.entries.filter(item => !transferred.has(item.id)) }
    }
  } else if (command === 'recycle') {
    await recycleEntries(side, entries)
  }
}

function startDrag(event: DragEvent, source: Side, entry: Entry) {
  if (!dual.value || busy.value || !event.dataTransfer || !copyable(entry, source)) {
    event.preventDefault()
    return
  }
  const entries = chosen(source, entry).filter(item => copyable(item, source))
  const token = crypto.randomUUID()
  drag.value = { source, entries, token, workspaceId: paneSpaceId(source) }
  event.dataTransfer.effectAllowed = 'copy'
  event.dataTransfer.setData(fileMime, token)
}

function finishDrag() { drag.value = null; dropSide.value = null }

function allowDrop(event: DragEvent, side: Side, entry?: Entry) {
  const types = event.dataTransfer?.types
  if (panes[side].link || !panes[side].space?.available || (entry?.directory && !inWorkspace(entry, side))) {
    event.stopPropagation()
    return
  }
  if (entry && types?.includes(tagMime) && inWorkspace(entry, side)) {
    event.preventDefault()
    event.stopPropagation()
    return
  }
  if (!drag.value || drag.value.source === side || !types?.includes(fileMime) || busy.value) return
  event.preventDefault()
  event.stopPropagation()
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'copy'
  dropSide.value = side
}

function leavePane(event: DragEvent, side: Side) {
  const container = event.currentTarget as HTMLElement
  if (event.relatedTarget instanceof Node && container.contains(event.relatedTarget)) return
  if (dropSide.value === side) dropSide.value = null
}

async function transferTo(entries: Entry[], source: string, target: Side, destinationDirectory: string, action: 'copy' | 'move' = 'copy') {
  const transferred = new Set<string>()
  const destinationSpace = panes[target].space
  if (!entries.length || !source || !destinationSpace?.available || panes[target].link) return transferred
  const crossWorkspace = source !== destinationSpace.id
  await run(async () => {
    focused.value = target
    const skipped: string[] = []
    const failures: string[] = []
    for (const entry of entries) {
      const path = destinationDirectory ? destinationDirectory + '/' + entry.name : entry.name
      if ((entry.workspaceId && entry.workspaceId !== source) || entry.externalPath !== undefined ||
          entry.contentState === 'notDownloaded' || (!crossWorkspace &&
          (path === entry.path || (entry.directory && path.startsWith(entry.path + '/'))))) {
        skipped.push(entry.name)
        continue
      }
      try {
        const request = { workspaceId: source, action, entryId: entry.id, operationId: crypto.randomUUID() }
        if (crossWorkspace) {
          await operate('entries.transfer', { ...request, destinationWorkspaceId: destinationSpace.id, directory: destinationDirectory })
        } else {
          await operate('entries.action', { ...request, path })
          if (action === 'move' && entry.directory) updateBrowsedDirectory(source, entry.path, path, true)
        }
        transferred.add(entry.id)
      } catch (failure) {
        failures.push(entry.name + (failure instanceof Error && failure.message ? '（' + failure.message + '）' : ''))
      }
    }
    if (transferred.size && (crossWorkspace || action === 'copy')) {
      notify('success', `已提交 ${transferred.size} 个${action === 'copy' ? '复制' : '移动'}任务，可在后台任务查看进度。`)
    }
    if (transferred.size && action === 'move' && !crossWorkspace) {
      for (const pane of Object.values(panes)) {
        if (pane.space?.id !== source) continue
        pane.marked = pane.marked.filter(id => !transferred.has(id))
        if (pane.selected && transferred.has(pane.selected.id)) pane.selected = null
      }
      if (detailsOpen.value && !detail.value) detailsOpen.value = false
      notify('success', `已移动 ${transferred.size} 项。`)
      await reloadAll()
    }
    const issues = [...skipped, ...failures]
    if (issues.length) notify('error', `无法${action === 'copy' ? '复制' : '移动'}到目标目录：` + issues.join('、'))
  })
  return transferred
}

async function handleDrop(event: DragEvent, side: Side, entry?: Entry) {
  if (panes[side].link || !panes[side].space?.available || (entry?.directory && !inWorkspace(entry, side))) {
    event.stopPropagation()
    return
  }
  const value = event.dataTransfer?.getData(tagMime)
  if (entry && value && inWorkspace(entry, side)) {
    event.preventDefault()
    event.stopPropagation()
    focused.value = side
    await bulk({ tag: value }, entry)
    return
  }
  const payload = drag.value
  if (!dual.value || !payload || payload.source === side || payload.workspaceId !== paneSpaceId(payload.source) ||
      event.dataTransfer?.getData(fileMime) !== payload.token) return
  event.preventDefault()
  event.stopPropagation()
  finishDrag()
  await transferTo(payload.entries, payload.workspaceId, side, entry?.directory ? entry.path : panes[side].directory)
}

function parts(path: string) {
  const names = path.split('/').filter(Boolean)
  return names.map((name, index) => ({ name, path: names.slice(0, index + 1).join('/') }))
}

function entryIcon(entry: Entry) { return entry.directory ? Folder : entry.kind === 'link' ? Link : Document }
function entryKind(entry: Entry) { return entry.directory ? '文件夹' : entry.kind === 'link' ? '外部链接' :
  /\.([a-z0-9]{1,12})$/i.exec(entry.name)?.[1]?.toUpperCase() ?? '文件' }

onMounted(async () => {
  try {
    dual.value = localStorage.getItem('tagfile-dual') !== 'false'
    const sidebar = localStorage.getItem('tagfile-sidebar-collapsed')
    if (sidebar !== null) sidebarPreference.value = sidebar === 'true'
  } catch { /* Use the default desktop settings. */ }
  window.addEventListener('keydown', onShortcut)
  narrowLayout.addEventListener('change', updateSidebar)
  await run(initializePanes)
  availabilityTimer = window.setInterval(() => {
    void refreshWorkspaceStatus().catch(() => { /* The workspace page offers an explicit refresh. */ })
  }, 4000)
  try {
    removeSubscription = await listen<{ workspaceId: string }>('workspace.changed', { scope: 'active' }, payload => {
      if (visibleSides.value.some(side => paneSpaceId(side) === payload.workspaceId)) requestReload()
    })
  } catch { /* Explicit refresh remains available. */ }
})
onUnmounted(() => {
  window.clearInterval(availabilityTimer)
  window.removeEventListener('keydown', onShortcut)
  narrowLayout.removeEventListener('change', updateSidebar)
  void removeSubscription?.()
})
</script>

<template>
  <TitleBar :workspace="active?.name" />
  <el-container class="app-shell">
    <el-aside :width="sidebarCollapsed ? '48px' : '150px'" class="app-sidebar">
      <div class="sidebar-heading">
        <el-text v-if="!sidebarCollapsed" class="wordmark">导航</el-text>
        <el-button class="sidebar-toggle" text :icon="sidebarCollapsed ? Expand : Fold"
                   :aria-label="sidebarCollapsed ? '展开导航' : '收起导航'" :aria-expanded="!sidebarCollapsed"
                   aria-controls="main-navigation" @click="toggleSidebar" />
      </div>
      <el-menu id="main-navigation" aria-label="主导航" :collapse="sidebarCollapsed" :collapse-transition="false"
               :default-active="view" @select="changeView">
        <el-menu-item v-for="(label, item) in views" :key="item" :index="item" :data-view="item" :aria-label="label">
          <el-icon><component :is="viewIcons[item]" /></el-icon>
          <template #title>{{ label }}</template>
        </el-menu-item>
      </el-menu>
      <el-button class="sidebar-theme" text :icon="dark ? Sunny : Moon" :aria-label="dark ? '切换为浅色外观' : '切换为深色外观'"
                 :title="dark ? '切换为浅色外观' : '切换为深色外观'" @click="setTheme(dark ? 'light' : 'dark')" />
    </el-aside>
    <el-container class="app-content" direction="vertical">
    <el-header class="app-header" height="auto">
      <el-space wrap>
        <el-select v-if="!dual || !hasWorkspace" class="workspace-picker" aria-label="工作空间" placeholder="选择工作空间"
                   :model-value="workspaceId || undefined" :disabled="busy || !spaces.length"
                   popper-class="workspace-options" @change="switchSpace(String($event))">
          <el-option v-for="space in spaces" :key="space.id" :label="space.available ? space.name : space.name + '（离线）'" :value="space.id" />
        </el-select>
        <el-button id="choose-folder" :title="shortcuts.folder" :icon="FolderAdd" :disabled="busy" @click="chooseFolder">
          {{ dual && hasWorkspace ? '在' + labels[focused] + '打开文件夹' : '打开文件夹' }}
        </el-button>
      </el-space>
    </el-header>

    <el-main class="app-main">
      <el-splitter v-show="view === 'files'" layout="vertical" class="file-layout">
        <el-splitter-panel min="30%">
      <section class="file-view" aria-label="文件浏览" :aria-busy="busy">
        <template v-if="hasWorkspace">
          <div class="file-toolbar">
            <el-text v-if="active" id="active-folder" truncated :title="active.path">{{ active.path }}</el-text>
            <el-space wrap>
              <el-button type="primary" :icon="FolderAdd" :disabled="busy || !active?.available || !!currentPane.link"
                         :title="shortcuts.create" @click="planFileAction('create')">新建文件夹</el-button>
              <el-dropdown trigger="click" :disabled="busy || !active?.available || !!currentPane.link" @command="addLink(String($event))">
                <el-button :icon="Link" :disabled="busy || !active?.available || !!currentPane.link">添加链接<el-icon class="el-icon--right"><ArrowDown /></el-icon></el-button>
                <template #dropdown>
                  <el-dropdown-menu>
                    <el-dropdown-item command="file">链接文件</el-dropdown-item>
                    <el-dropdown-item command="directory">链接文件夹</el-dropdown-item>
                  </el-dropdown-menu>
                </template>
              </el-dropdown>
              <el-dropdown trigger="click" @command="fileCommand(String($event))">
                <el-button :icon="MoreFilled" aria-label="更多空间操作" :disabled="busy || !active?.available" />
                <template #dropdown>
                  <el-dropdown-menu>
                    <el-dropdown-item command="trash">回收区</el-dropdown-item>
                    <el-dropdown-item command="scan">重扫空间</el-dropdown-item>
                    <el-dropdown-item command="forget" divided>从列表移除</el-dropdown-item>
                  </el-dropdown-menu>
                </template>
              </el-dropdown>
              <el-button class="catalog-toggle" :title="shortcuts.catalog" :icon="CollectionTag" :disabled="!active?.available || !!currentPane.link" @click="catalogOpen = true">标签库</el-button>
              <el-button class="dual-toggle" :title="shortcuts.dual" :type="dual ? 'primary' : 'default'" plain :aria-pressed="dual" @click="toggleDual">双栏</el-button>
              <el-checkbox v-model="across">跨空间搜索</el-checkbox>
              <el-segmented v-model="layout" :options="['列表', '网格']" aria-label="显示方式">
                <template #default="{ item }">
                  <el-tooltip :content="item">
                    <el-icon :aria-label="item"><component :is="item === '列表' ? List : Grid" /></el-icon>
                  </el-tooltip>
                </template>
              </el-segmented>
            </el-space>
          </div>

          <el-splitter :key="dual ? 'dual' : 'single'" class="file-panes">
            <el-splitter-panel v-for="side in visibleSides" :key="side" :min="dual ? '24%' : undefined">
              <section :data-pane="side" tabindex="-1" :class="['file-pane', { 'pane-focused': focused === side, 'drop-target': dropSide === side }]"
                       :aria-label="labels[side]" @dragover="allowDrop($event, side)" @dragleave="leavePane($event, side)"
                       @drop="handleDrop($event, side)" @pointerdown="focusPane(side)" @focusin="focusPane(side)">
                <div v-if="dual" class="pane-workspace">
                  <el-tag :type="focused === side ? 'primary' : 'info'">{{ labels[side] }}</el-tag>
                  <el-select :aria-label="labels[side] + '工作空间'" placeholder="选择工作空间"
                             :model-value="paneSpaceId(side) || undefined" :disabled="busy"
                             @change="switchSpace(String($event), side)">
                    <el-option v-for="space in spaces" :key="space.id" :label="space.available ? space.name : space.name + '（离线）'" :value="space.id" />
                  </el-select>
                </div>
                <el-empty v-if="!panes[side].space?.available" class="pane-empty" :image-size="70"
                          :description="panes[side].space ? '工作空间离线' : '选择工作空间开始浏览'">
                  <el-space v-if="panes[side].space" wrap>
                    <el-button :icon="Refresh" :disabled="busy" @click="run(() => refreshWorkspaceStatus(true))">刷新状态</el-button>
                    <el-button type="primary" plain :icon="Folder" :disabled="busy" @click="locateWorkspace(paneSpaceId(side))">重新定位</el-button>
                  </el-space>
                </el-empty>
                <template v-else>
                <div class="pane-heading">
                  <el-breadcrumb separator="/" class="pane-breadcrumb">
                    <el-breadcrumb-item v-if="panes[side].space">
                      <el-button link :disabled="busy" @click="navigate(side, '')">{{ panes[side].space?.name }}</el-button>
                    </el-breadcrumb-item>
                    <el-breadcrumb-item v-for="part in parts(panes[side].directory)" :key="part.path">
                      <el-button link :disabled="busy" :title="part.name" @click="navigate(side, part.path)">{{ part.name }}</el-button>
                    </el-breadcrumb-item>
                    <template v-if="panes[side].link">
                      <el-breadcrumb-item>
                        <el-button link :disabled="busy" @click="navigateLinked(side, panes[side].link!.entry, '')">
                          {{ panes[side].link?.entry.name.replace(/\.taglink$/i, '') }}
                        </el-button>
                      </el-breadcrumb-item>
                      <el-breadcrumb-item v-for="part in parts(panes[side].link?.path ?? '')" :key="'link-' + part.path">
                        <el-button link :disabled="busy" :title="part.name"
                                   @click="navigateLinked(side, panes[side].link!.entry, part.path)">{{ part.name }}</el-button>
                      </el-breadcrumb-item>
                    </template>
                  </el-breadcrumb>
                  <el-button :icon="ArrowLeft" aria-label="上一级" title="上一级"
                             :disabled="busy || (!panes[side].directory && !panes[side].link)" @click="goUp(side)" />
                </div>
                <el-alert v-if="panes[side].link?.offline" type="info" :closable="false" title="原目录不可用，正在浏览本机保存的结构。" />
                <div class="pane-controls">
                  <el-input :id="'file-search-' + side" v-model="panes[side].query" clearable :prefix-icon="Search"
                            aria-label="搜索文件" placeholder="搜索文件、标签或字段"
                            :disabled="!!panes[side].link || !panes[side].space?.available"
                            @keydown.enter.prevent="goToPage(side)" @clear="goToPage(side)" />
                  <el-button :icon="Refresh" aria-label="刷新" :title="'刷新 ' + shortcuts.refresh" :disabled="busy" @click="goToPage(side, panes[side].page)" />
                  <el-button :icon="View" aria-label="条目详情" title="条目详情" :disabled="busy || !panes[side].selected"
                             @click="inspect(side)" />
                  <el-button :icon="MagicStick" aria-label="AI 分析" title="AI 分析"
                             :disabled="busy || !!panes[side].link || !panes[side].space?.available || chosen(side).some(item => !canAnalyze(item, side))"
                             @click="startAnalysis(side)" />
                  <el-button v-if="dual" :icon="CopyDocument" aria-label="复制到另一栏" title="复制到另一栏"
                             :disabled="busy || !panes[otherSide(side)].space?.available || !!panes[otherSide(side)].link || !chosen(side).some(item => copyable(item, side))"
                             @click="transferTo(chosen(side), paneSpaceId(side), otherSide(side), panes[otherSide(side)].directory)" />
                </div>

                <div class="pane-content" @contextmenu="showFileMenu($event, side)">
                  <el-table v-if="layout === '列表'" class="entries" :data="panes[side].entries" height="100%" row-key="id"
                            highlight-current-row :current-row-key="panes[side].selected?.id" @row-click="row => selectEntry(side, row)"
                            @row-contextmenu="(row, _, event) => showFileMenu(event, side, row)"
                            @row-dblclick="row => openEntry(side, row)">
                    <el-table-column width="36">
                      <template #default="{ row }">
                        <el-checkbox v-if="row.externalPath === undefined && inWorkspace(row as Entry, side)" :aria-label="'选择 ' + row.name"
                                     :model-value="panes[side].marked.includes(row.id)" @click.stop
                                     @change="markEntry(side, row as Entry, Boolean($event))" />
                      </template>
                    </el-table-column>
                    <el-table-column label="名称" min-width="136">
                      <template #default="{ row }">
                        <el-button link class="entry-button" :icon="entryIcon(row as Entry)" :title="row.path" :disabled="busy"
                                   :data-entry-path="row.path" :draggable="dual && copyable(row as Entry, side)"
                                   @click.stop="selectEntry(side, row as Entry)" @dblclick.stop="openEntry(side, row as Entry)"
                                   @keydown.enter.exact.prevent.stop="openEntry(side, row as Entry)"
                                   @keydown="showFileMenu($event, side, row as Entry)"
                                   @dragstart="startDrag($event, side, row as Entry)" @dragend="finishDrag"
                                   @dragover="allowDrop($event, side, row as Entry)" @drop="handleDrop($event, side, row as Entry)">
                          <el-text truncated>{{ panes[side].appliedQuery ? row.path : row.name }}</el-text>
                        </el-button>
                        <el-text v-if="row.workspaceName || row.contentState === 'notDownloaded'" size="small" type="info" truncated>
                          {{ row.workspaceName || '未下载正文' }}
                        </el-text>
                      </template>
                    </el-table-column>
                    <el-table-column label="类型" width="84">
                      <template #default="{ row }"><el-text size="small">{{ entryKind(row as Entry) }}</el-text></template>
                    </el-table-column>
                    <el-table-column label="标签" min-width="92">
                      <template #default="{ row }">
                        <el-space wrap :size="4">
                          <el-tag v-for="value in row.tags.slice(0, 2)" :key="value" :title="value">{{ value }}</el-tag>
                          <el-text v-if="row.tags.length > 2" type="info">+{{ row.tags.length - 2 }}</el-text>
                        </el-space>
                      </template>
                    </el-table-column>
                    <template #empty><el-empty :image-size="62" :description="panes[side].appliedQuery ? '没有匹配的文件' : '此文件夹为空'" /></template>
                  </el-table>

                  <el-scrollbar v-else class="entries">
                    <el-empty v-if="!panes[side].entries.length" :image-size="62"
                              :description="panes[side].appliedQuery ? '没有匹配的文件' : '此文件夹为空'" />
                    <el-row v-else :gutter="8" class="pane-grid">
                      <el-col v-for="row in panes[side].entries" :key="row.id" :span="dual ? 12 : 8" :xs="12">
                        <el-card shadow="never" :class="{ 'grid-selected': panes[side].selected?.id === row.id }"
                                 @contextmenu="showFileMenu($event, side, row)">
                          <el-space direction="vertical" alignment="start">
                            <el-checkbox v-if="row.externalPath === undefined && inWorkspace(row, side)" :aria-label="'选择 ' + row.name"
                                         :model-value="panes[side].marked.includes(row.id)" @change="markEntry(side, row, Boolean($event))" />
                            <el-button link class="entry-button" :icon="entryIcon(row)" :title="row.path" :disabled="busy"
                                       :data-entry-path="row.path" :draggable="dual && copyable(row, side)"
                                       @click="selectEntry(side, row)" @dblclick="openEntry(side, row)"
                                       @keydown.enter.exact.prevent="openEntry(side, row)"
                                       @keydown="showFileMenu($event, side, row)"
                                       @dragstart="startDrag($event, side, row)" @dragend="finishDrag"
                                       @dragover="allowDrop($event, side, row)" @drop="handleDrop($event, side, row)">
                              <el-text truncated>{{ panes[side].appliedQuery ? row.path : row.name }}</el-text>
                            </el-button>
                            <el-space v-if="row.tags.length" wrap :size="4">
                              <el-tag v-for="value in row.tags.slice(0, 2)" :key="value">{{ value }}</el-tag>
                              <el-text v-if="row.tags.length > 2" type="info">+{{ row.tags.length - 2 }}</el-text>
                            </el-space>
                          </el-space>
                        </el-card>
                      </el-col>
                    </el-row>
                  </el-scrollbar>
                </div>
                <div class="pane-footer">
                  <el-text v-if="panes[side].marked.length" type="primary">已选 {{ panes[side].marked.length }} 项</el-text>
                  <el-pagination :current-page="panes[side].page" :page-size="100" :total="panes[side].total"
                                 layout="total, prev, next" :disabled="busy" @current-change="goToPage(side, $event)" />
                </div>
                </template>
              </section>
            </el-splitter-panel>
          </el-splitter>
        </template>
        <el-empty v-else :description="active ? '工作空间暂不可用' : '打开本地文件夹开始管理'" />
      </section>
        </el-splitter-panel>
        <el-splitter-panel v-if="detailsOpen" min="20%" :size="detailSize" @update:size="detailSize = $event">
          <!-- Detail contents are part of the file view's vertical splitter. -->
          <section class="entry-panel" aria-label="条目详情" @pointerdown="focused = detailSide" @focusin="focused = detailSide">
            <div class="entry-panel-heading">
              <el-text tag="strong">条目详情</el-text>
              <el-button text :icon="Close" aria-label="关闭底部面板" title="关闭底部面板" @click="detailsOpen = false" />
            </div>
            <el-empty v-if="!detail" :image-size="52" description="选择文件查看详情" />
            <el-scrollbar v-else class="entry-panel-scroll">
              <div class="details">
        <el-space wrap class="detail-header">
          <el-icon :size="20"><component :is="entryIcon(detail)" /></el-icon>
          <el-text size="large">{{ detail.name }}</el-text>
          <el-tag type="info">{{ entryKind(detail) }}</el-tag>
          <el-button v-if="detail.contentState !== 'notDownloaded'" type="primary" :disabled="busy || !!panes[detailSide].link?.offline" @click="openEntry(detailSide, detail)">打开</el-button>
          <template v-if="detail.externalPath === undefined">
          <el-button :disabled="busy" @click="planFileAction('rename')">重命名</el-button>
          <el-button :disabled="busy" @click="planFileAction('copy')">复制</el-button>
          <el-button type="danger" plain :disabled="busy || !copyable(detail)" @click="recycleEntries(detailSide, [detail])">移到回收区</el-button>
          <template v-if="detail.kind === 'link'">
            <el-button :disabled="busy" @click="addLink('file', true)">绑定文件</el-button>
            <el-button :disabled="busy" @click="addLink('directory', true)">绑定文件夹</el-button>
          </template>
          </template>
        </el-space>
        <el-alert v-if="detail.contentState === 'notDownloaded'" title="仅有元数据，可在设备面板下载正文。" type="info" show-icon :closable="false" />
        <FilePreview v-if="view === 'files' && !detail.directory && detail.targetKind !== 'directory' && detail.contentState !== 'notDownloaded'"
                     :key="paneSpaceId(detailSide) + '/' + detail.id + '/' + detail.revision"
                     :workspace-id="paneSpaceId(detailSide)"
                     :entry-id="detail.externalPath === undefined ? detail.id : (panes[detailSide].link?.entry.id ?? detail.id)"
                     :external-path="detail.externalPath" :offline="panes[detailSide].link?.offline" :name="detail.name" compact />
        <template v-if="detail.externalPath === undefined">
            <el-card shadow="never" header="标签">
              <el-space v-if="detail.tags.length" wrap class="detail-tags">
                <el-tag v-for="value in detail.tags" :key="value" closable draggable="true"
                        @dragstart="$event.dataTransfer?.setData(tagMime, value)" @close="bulk({ tag: value, remove: true })">{{ value }}</el-tag>
              </el-space>
              <el-form class="detail-tag-form" @submit.prevent="addTag">
                <el-input v-model="tag" aria-label="新标签" placeholder="输入标签，逗号分隔" />
                <el-button native-type="submit" :disabled="busy || !tag.trim()">添加</el-button>
                <el-button v-if="detail.tags.length" text :disabled="busy" @click="bulk({ clear: true })">清空</el-button>
              </el-form>
            </el-card>
            <el-card shadow="never" header="自定义字段">
              <el-descriptions v-if="Object.keys(detail.fields).length" :column="1" border>
                <el-descriptions-item v-for="(value, name) in detail.fields" :key="name" :label="String(name)">{{ value }}</el-descriptions-item>
              </el-descriptions>
              <el-form label-position="top" class="entry-field-form" @submit.prevent="saveField">
                <div class="entry-field-inputs">
                <el-form-item label="字段名称">
                  <el-select v-model="fieldName" filterable allow-create default-first-option aria-label="字段名称" placeholder="选择或输入">
                    <el-option v-for="field in fields.filter(item => !item.archived)" :key="field.id" :label="field.name" :value="field.name" />
                  </el-select>
                </el-form-item>
                <el-form-item label="字段值"><el-input v-model="fieldValue" aria-label="字段值" placeholder="输入值" /></el-form-item>
                </div>
                <el-space wrap class="field-buttons">
                  <el-button native-type="submit" :disabled="busy || !fieldName">保存字段</el-button>
                  <el-button type="success" plain :disabled="busy" @click="bulk({ field: '状态', value: '完成' })">标记完成</el-button>
                  <el-button v-if="lastEdit?.entryId === detail.id" text :disabled="busy"
                             @click="bulk({ undo: lastEdit?.operationId }, detail); lastEdit = null">撤销上次修改</el-button>
                </el-space>
              </el-form>
            </el-card>
        <ExternalLinkPanel v-if="paneSpaceId(detailSide) && detail.contentState !== 'notDownloaded'"
                           :key="paneSpaceId(detailSide) + detail.id + detail.kind + detail.revision" :workspace-id="paneSpaceId(detailSide)"
                           :entry-id="detail.id" :entry-path="detail.path" :kind="detail.kind"
                           :target-kind="detail.targetKind" :directory="panes[detailSide].directory"
                           :open-request="0" @changed="run(reloadAll)" />
        </template>
              </div>
            </el-scrollbar>
          </section>
        </el-splitter-panel>
      </el-splitter>

      <el-scrollbar v-if="view === 'workspaces'" class="tool-view">
        <WorkspacesView :workspaces="spaces" :busy="busy" @refresh="run(() => refreshWorkspaceStatus(true))"
                        @locate="locateWorkspace" @forget="forgetWorkspace" />
      </el-scrollbar>
      <el-scrollbar v-if="visited.has('devices')" v-show="view === 'devices'" class="tool-view">
        <SyncView :workspace-id="workspaceId" :directory="currentPane.directory"
                     @joined="space => run(async () => { await getSpaces(); await openPane(focused, space.id) })" />
      </el-scrollbar>
      <el-scrollbar v-if="view === 'ai'" class="tool-view">
        <AiPanel :key="workspaceId" :workspace-id="workspaceId" :results-revision="analysisRevision" @changed="run(reloadAll)" />
      </el-scrollbar>
      <el-scrollbar v-show="view === 'jobs'" class="tool-view">
        <JobsView v-if="active?.available" :workspace-id="workspaceId" @changed="requestReload" @completed="jobCompleted" />
        <el-empty v-else description="打开工作空间后可以查看后台任务" />
      </el-scrollbar>
      <el-scrollbar v-if="view === 'settings'" class="tool-view">
        <SettingsView v-model:shortcuts="shortcuts" :theme="themePreference" @theme="setTheme" />
      </el-scrollbar>
    </el-main>
    </el-container>

    <span ref="contextAnchor" class="context-anchor" :style="{ left: context?.x + 'px', top: context?.y + 'px' }" aria-hidden="true" />
    <el-dropdown ref="contextMenu" class="context-trigger" trigger="click" virtual-triggering :virtual-ref="contextAnchor"
                 placement="bottom-start" popper-class="file-context-menu" :show-arrow="false" max-height="min(75vh, 300px)"
                 @command="contextCommand(String($event))">
      <template #dropdown>
        <el-dropdown-menu aria-label="文件操作">
          <el-dropdown-item v-if="context?.entry" command="open" data-file-command="open" :icon="Folder"
                            :disabled="context.entry.externalPath !== undefined
                              ? !context.entry.directory && panes[context.side].link?.offline
                              : !copyable(context.entry, context.side)">打开</el-dropdown-item>
          <template v-if="context?.entry && context.entry.externalPath === undefined">
            <el-dropdown-item command="details" data-file-command="details" :icon="View">查看详情</el-dropdown-item>
            <el-dropdown-item command="analyze" data-file-command="analyze" :icon="MagicStick"
                              :disabled="contextEntries.some(item => !canAnalyze(item, context?.side)) || !contextEntries.length">AI 分析</el-dropdown-item>
            <el-dropdown-item command="cut" data-file-command="cut" :icon="Scissor" divided
                              :disabled="!contextEntries.length || !contextEntries.every(item => copyable(item, context?.side))">剪切</el-dropdown-item>
            <el-dropdown-item command="copy" data-file-command="copy" :icon="CopyDocument"
                              :disabled="!contextEntries.length || !contextEntries.every(item => copyable(item, context?.side))">复制</el-dropdown-item>
          </template>
          <el-dropdown-item v-if="context?.entry?.externalPath === undefined" command="paste" data-file-command="paste" :icon="Document"
                            :disabled="!canPaste || !!(context?.entry && !inWorkspace(context.entry, context.side))">粘贴</el-dropdown-item>
          <template v-if="context?.entry && context.entry.externalPath === undefined">
            <el-dropdown-item command="rename" data-file-command="rename" :icon="Edit"
                              :disabled="contextEntries.length !== 1 || !copyable(context.entry, context.side)">重命名</el-dropdown-item>
            <el-dropdown-item command="move" data-file-command="move" :icon="Folder"
                              :disabled="contextEntries.length !== 1 || !copyable(context.entry, context.side)">移动到文件夹</el-dropdown-item>
            <el-dropdown-item command="recycle" data-file-command="recycle" :icon="Delete" divided
                              :disabled="!contextEntries.length || !contextEntries.every(item => copyable(item, context?.side))">删除</el-dropdown-item>
          </template>
        </el-dropdown-menu>
      </template>
    </el-dropdown>

    <el-drawer v-model="catalogOpen" title="标签库" direction="rtl" size="min(96vw, 520px)"
               append-to-body :modal="false" modal-penetrable>
      <CatalogPanel v-if="active?.available" :key="active.id" :workspace-id="active.id"
                    :directory="currentPane.directory" :used-tags="usedTags"
                    @query="searchTags" @tag="value => bulk({ tag: value })" @fields="value => fields = value" @changed="run(reloadAll)" />
    </el-drawer>


    <el-dialog v-model="analysisOpen" title="AI 分析" append-to-body destroy-on-close width="min(92vw, 760px)">
      <el-scrollbar v-if="analysisOpen && analysisTarget" max-height="65vh">
        <AiPanel :workspace-id="workspaceId" :entry-ids="analysisTarget.entryIds" :directory-id="analysisTarget.directoryId"
                 :target-label="analysisTarget.label" :can-bind-external="analysisTarget.external"
                 :results-revision="analysisRevision" contextual @changed="run(reloadAll)" />
      </el-scrollbar>
    </el-dialog>
    <el-dialog v-model="operationOpen" :title="fileActionLabels[fileAction]" append-to-body width="min(92vw, 480px)">
      <el-form label-position="top" @submit.prevent="submitFileAction">
        <el-form-item v-if="fileAction === 'rename'" label="新名称">
          <el-input v-model="destination" aria-label="新名称" />
        </el-form-item>
        <el-form-item v-else-if="fileAction === 'move'" label="目标文件夹">
          <el-input v-model="destination" aria-label="目标文件夹" placeholder="留空表示工作空间根目录" />
        </el-form-item>
        <el-form-item v-else label="空间内目标路径"><el-input v-model="destination" aria-label="空间内目标路径" /></el-form-item>
        <el-space>
          <el-button type="primary" native-type="submit" :disabled="busy || !validDestination">确认</el-button>
          <el-button @click="operationOpen = false">取消</el-button>
        </el-space>
      </el-form>
    </el-dialog>
    <el-dialog v-model="trashOpen" title="回收区" append-to-body width="min(92vw, 680px)">
      <el-table :data="trash" max-height="360" empty-text="回收区为空">
        <el-table-column prop="path" label="原路径" show-overflow-tooltip />
        <el-table-column label="操作" width="150">
          <template #default="{ row }">
            <el-button link type="primary" :disabled="busy" @click="manage('restore', '', row as Entry)">还原</el-button>
            <el-button link type="danger" :disabled="busy" @click="purgeEntry(row as Entry)">永久删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-dialog>
  </el-container>
</template>
