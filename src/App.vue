<script setup lang="ts">
import SectionPanel from '@/components/desktop/SectionPanel.vue'
import Choice from '@/components/desktop/Choice.vue'
import SearchField from '@/components/desktop/SearchField.vue'
import CheckField from '@/components/desktop/CheckField.vue'
import EmptyState from '@/components/desktop/EmptyState.vue'
import Modal from '@/components/desktop/Modal.vue'
import Notice from '@/components/desktop/Notice.vue'
import Pager from '@/components/desktop/Pager.vue'
import ConfirmDialog from '@/components/desktop/ConfirmDialog.vue'
import { SelectItem } from '@/components/ui/select'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { ResizablePanelGroup, ResizableHandle, ResizablePanel } from '@/components/ui/resizable'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuTrigger,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuShortcut,
} from '@/components/ui/dropdown-menu'
import { Toaster } from '@/components/ui/sonner'
import {
  defineAsyncComponent,
  computed,
  nextTick,
  onMounted,
  onUnmounted,
  reactive,
  ref,
  shallowRef,
  watch,
} from 'vue'
import {
  ChevronDown as ArrowDown,
  ArrowUp as ArrowLeft,
  X as Close,
  Tags as CollectionTag,
  Network as Connection,
  Copy as CopyDocument,
  Trash2 as Delete,
  File as Document,
  Pencil as Edit,
  Columns2,
  HardDrive,
  Plus,
  FolderOpen,
  Folder,
  FolderPlus as FolderAdd,
  LayoutGrid as Grid,
  Link,
  List,
  Sparkles as MagicStick,
  Moon,
  Ellipsis as MoreFilled,
  RefreshCw as Refresh,
  Scissors as Scissor,
  Settings2 as Setting,
  Sun as Sunny,
  ListChecks as Tickets,
  PanelBottom as View,
} from '@lucide/vue'
import { workspaceCommand } from './services/workspace'
import { listen } from '@serpens-app/api/event'
import { invoke } from '@serpens-app/api/core'
import { notify, confirmAction } from './services/notify'
import { combination, commands, readBindings, storageKey } from './services/shortcuts'
import type { Field } from './components/CatalogPanel.vue'
import FilePreview from './components/FilePreview.vue'
import { useTheme } from './services/theme'
import TitleBar from './components/TitleBar.vue'

import type { Entry } from '@/types/entry'
import FileGlyph from '@/components/FileGlyph.vue'
import EntryCollection from '@/components/EntryCollection.vue'
import { Checkbox } from '@/components/ui/checkbox'

const CatalogPanel = defineAsyncComponent(() => import('./components/CatalogPanel.vue'))
const JobsView = defineAsyncComponent(() => import('./views/JobsView.vue'))
const AiPanel = defineAsyncComponent(() => import('./components/AiPanel.vue'))
const SyncView = defineAsyncComponent(() => import('./views/SyncView.vue'))
const ExternalLinkPanel = defineAsyncComponent(() => import('./components/ExternalLinkPanel.vue'))
const SettingsView = defineAsyncComponent(() => import('./views/SettingsView.vue'))
const WorkspacesView = defineAsyncComponent(() => import('./views/WorkspacesView.vue'))

interface Space {
  id: string
  name: string
  path: string
  directory: string
  available: boolean
}
function tagColor(name: string) {
  const hue = Array.from(name).reduce((hash, letter) => (hash * 31 + letter.charCodeAt(0)) % 360, 37)
  return 'hsl(' + hue + ' 56% ' + (dark.value ? 74 : 38) + '%)'
}
interface Page {
  entries: Entry[]
  total: number
  directoryId?: string
}
interface LinkedLocation {
  entry: Entry
  path: string
  offline: boolean
}
interface LinkedPage {
  entries: { path: string; name: string; directory: boolean }[]
  total: number
  offline: boolean
}
interface Pane {
  space: Space | null
  link: LinkedLocation | null
  directory: string
  directoryId: string
  entries: Entry[]
  query: string
  appliedQuery: string
  page: number
  total: number
  marked: string[]
  selected: Entry | null
  revision: number
}
type Side = 'left' | 'right'
type ViewName = 'files' | 'workspaces' | 'devices' | 'ai' | 'jobs' | 'settings'
type FileAction = 'create' | 'rename' | 'move' | 'copy'
interface AnalysisTarget {
  entryIds: string[]
  directoryId: string | null
  label: string
  external: boolean
}
interface CopyDrag {
  token: string
  source: Side
  workspaceId: string
  entries: Entry[]
}
interface FileClipboard {
  action: 'copy' | 'move'
  workspaceId: string
  entries: Entry[]
}

const fileMime = 'application/x-tagfile-file-copy'
const tagMime = 'application/x-tagfile-tag'
const labels = { left: '左栏', right: '右栏' }
const views = {
  files: '文件',
  workspaces: '工作空间',
  devices: '设备同步',
  ai: 'AI 助手',
  jobs: '后台任务',
  settings: '设置',
}
const viewIcons = {
  files: Folder,
  workspaces: FolderAdd,
  devices: Connection,
  ai: MagicStick,
  jobs: Tickets,
  settings: Setting,
}
const fileActionLabels = { create: '新建文件夹', rename: '重命名', move: '移动到文件夹', copy: '复制' }

function newPane(space: Space | null = null, directory = space?.directory ?? ''): Pane {
  return {
    space,
    link: null,
    directory,
    directoryId: '',
    entries: [],
    query: '',
    appliedQuery: '',
    page: 1,
    total: 0,
    marked: [],
    selected: null,
    revision: 0,
  }
}

const panes = reactive({ left: newPane(), right: newPane() })
const focused = ref<Side>('left')
const dual = ref(true)
const visibleSides = computed<Side[]>(() => (dual.value ? ['left', 'right'] : ['left']))
const currentPane = computed(() => panes[focused.value])
const spaces = ref<Space[]>([])
const active = computed(() => currentPane.value.space)
const hasWorkspace = computed(() => visibleSides.value.some((side) => panes[side].space))
const view = ref<ViewName>('files')
const visited = ref(new Set<ViewName>())
const layout = ref('列表')
watch(layout, (value) => {
  try {
    localStorage.setItem('tagfile-layout', value)
  } catch {
    /* Session only. */
  }
})
const across = ref(false)
const { themePreference, dark, setTheme, appearance, setAppearance } = useTheme()
const busy = ref(false)
const narrowLayout = window.matchMedia('(max-width: 700px)')
const narrow = ref(narrowLayout.matches)
const sidebarPreference = ref<boolean | null>(null)
const sidebarCollapsed = computed(() => sidebarPreference.value ?? narrow.value)
const clipboard = shallowRef<FileClipboard | null>(null)
const context = shallowRef<{ side: Side; entry?: Entry; x: number; y: number } | null>(null)
const menuOpen = ref(false)
const contextEntries = computed(() => {
  const target = context.value
  return target?.entry ? chosen(target.side, target.entry).filter((item) => inWorkspace(item, target.side)) : []
})
function canPasteTo(side: Side) {
  return (
    !!clipboard.value?.entries.length &&
    visibleSides.value.some((source) => paneSpaceId(source) === clipboard.value?.workspaceId) &&
    !panes[side].link &&
    !!panes[side].space?.available
  )
}
const canPaste = computed(() => !!context.value && canPasteTo(context.value.side))
const drag = shallowRef<CopyDrag | null>(null)
const dropSide = ref<Side | null>(null)
const detailsOpen = ref(false)
const detailSize = ref(38)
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
  const parent =
    fileAction.value === 'rename'
      ? (parts(entry.path).at(-2)?.path ?? '')
      : value.replace(/\\/g, '/').replace(/\/+$/, '')
  return [parent, fileAction.value === 'rename' ? value : entry.name].filter(Boolean).join('/')
})
const validDestination = computed(() => {
  if (fileAction.value === 'rename' && (!destination.value.trim() || /[\\/]/.test(destination.value))) return false
  return Boolean(operationPath.value) && operationPath.value !== operationEntry.value?.path
})
const usedTags = computed(() => [...new Set(currentPane.value.entries.flatMap((item) => item.tags))])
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
  menuOpen.value = false
  if (target === 'workspaces')
    void refreshWorkspaceStatus().catch(() => {
      /* Use the explicit refresh action. */
    })
}

function paneSpaceId(side: Side) {
  return panes[side].space?.id ?? ''
}

function focusPane(side: Side) {
  if (!busy.value) focused.value = side
}

function updateSidebar(event: MediaQueryListEvent) {
  narrow.value = event.matches
}

function toggleSidebar() {
  sidebarPreference.value = !sidebarCollapsed.value
  try {
    localStorage.setItem('tagfile-sidebar-collapsed', String(sidebarPreference.value))
  } catch {
    /* Session preference. */
  }
}

const shortcuts = ref(readBindings({ getItem: (key) => localStorage.getItem(key) }))
watch(shortcuts, (values) => {
  try {
    localStorage.setItem(storageKey, JSON.stringify(values))
  } catch {
    notify('warning', '无法保存快捷键，更改仅在本次运行中有效。')
  }
})

function onShortcut(event: KeyboardEvent) {
  if (event.defaultPrevented || event.isComposing || event.keyCode === 229) return
  const target = event.target
  if (
    event.key === 'Escape' &&
    catalogOpen.value &&
    !document.querySelector('[role=dialog],[role=listbox],[role=menu]')
  ) {
    catalogOpen.value = false
    return
  }
  if (
    target instanceof HTMLElement &&
    (target.isContentEditable ||
      target.closest(
        'input,textarea,select,[role="textbox"],[role="combobox"],[role="menu"],[role="dialog"],[role="listbox"],video,audio',
      ))
  )
    return
  const value = combination(event)
  const command = value && commands.find((id) => shortcuts.value[id] === value)
  if (!command) return
  // Closed overlays can remain mounted during their leave animations.
  if (
    document.querySelector(':is([role=dialog],[role=menu],[role=listbox]):not([data-state=closed]):not([hidden])')
  )
    return
  const global = ['settings', 'devices', 'folder', 'search'].includes(command)
  if (!global && view.value !== 'files') return
  if (['copy', 'cut', 'selectAll'].includes(command) && window.getSelection()?.toString() && !document.activeElement?.closest('[role=dialog][data-state=closed]')) return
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
  if (command === 'catalog') {
    catalogOpen.value = !catalogOpen.value
    return
  }
  if (command === 'create') return planFileAction('create')
  if (command === 'selectAll') {
    pane.marked = pane.entries.filter((item) => inWorkspace(item, side)).map((item) => item.id)
    return
  }
  if (command === 'paste') return void executeFileCommand(command, side, undefined, [])
  const items = chosen(side).filter(
    (item) => pane.entries.some((row) => row.id === item.id) && inWorkspace(item, side),
  )
  if (!items.length || (command !== 'details' && !items.every((item) => copyable(item, side)))) return
  void executeFileCommand(command, side, items[0], items)
}

async function run(work: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  try {
    await work()
  } catch (failure) {
    notify(
      'error',
      failure instanceof Error && failure.message ? failure.message : '操作未完成。请检查文件夹后重试。',
    )
  } finally {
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
  void reloadAll()
    .catch(() => {
      /* Explicit refresh can report an unavailable location. */
    })
    .finally(() => {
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
      workspaceId: space.id,
      entryId: link.entry.id,
      path: link.path,
      offset,
      limit: 100,
    })
    if (revision !== pane.revision || space.id !== paneSpaceId(side)) return
    link.offline = page.offline
    pane.entries = page.entries.map((item) => ({
      id: link.entry.id + '/' + item.path,
      path: link.entry.path + '/' + item.path,
      externalPath: item.path,
      name: item.name,
      directory: item.directory,
      revision: 0,
      kind: 'external',
      tags: [],
      fields: {},
    }))
    pane.total = page.total
    if (pane.page > 1 && !pane.entries.length) {
      pane.page = Math.max(1, Math.ceil(page.total / 100))
      await load(side)
    }
    return
  }
  const result =
    across.value && query
      ? await invoke<Page>(
          'entries.searchSpaces',
          {
            scope: 'active',
            workspaceIds: spaces.value.filter((item) => item.available).map((item) => item.id),
            query,
            offset,
            limit: 100,
          },
          { timeoutMs: 30_000 },
        )
      : await operate<Page>('entries.list', {
          workspaceId: space.id,
          directory: pane.directory,
          query,
          offset,
          limit: 100,
        })
  if (revision !== pane.revision || space.id !== paneSpaceId(side)) return
  pane.appliedQuery = query
  pane.entries = result.entries
  pane.total = result.total
  if (result.directoryId !== undefined) pane.directoryId = result.directoryId
  const refreshed = result.entries.find((item) => item.id === pane.selected?.id)
  if (refreshed) pane.selected = refreshed
  else if (pane.selected && !query && pane.page === 1) pane.selected = null
  if (pane.page > 1 && !result.entries.length) {
    pane.page = Math.max(1, Math.ceil(result.total / 100))
    await load(side)
  }
}

async function reloadAll() {
  const loads = await Promise.allSettled(visibleSides.value.map(load))
  const failure = loads.find((result) => result.status === 'rejected')
  if (failure?.status === 'rejected') throw failure.reason
}

function listSpaces() {
  return invoke<{ workspaces: Space[]; active: string | null; panes?: Partial<Record<Side, string>> }>(
    'workspace.list',
    { scope: 'active' },
  )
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
      const current = result.workspaces.find((space) => space.id === previous.id)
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
    await Promise.all(
      reload.map(async (side) => {
        const pane = panes[side]
        const id = paneSpaceId(side)
        try {
          await load(side)
        } catch (failure) {
          if (paneSpaceId(side) !== id || !pane.space?.available) return
          if (!pane.directory && !pane.link) throw failure
          pane.directory = ''
          pane.link = null
          pane.page = 1
          await load(side)
        }
      }),
    )
  } finally {
    registryRefreshing = false
  }
}

async function mountPane(side: Side, space: Space | null, directory?: string) {
  finishDrag()
  Object.assign(panes[side], { ...newPane(space, directory), revision: panes[side].revision + 1 })
  if (!space?.available) return
  try {
    await load(side)
  } catch (failure) {
    if (!panes[side].directory) throw failure
    panes[side].directory = ''
    await load(side)
  }
}

async function openPane(side: Side, id: string, directory?: string) {
  const space = await operate<Space>('workspace.openPane', { workspaceId: id, side })
  await mountPane(side, space, directory)
  try {
    localStorage.setItem('tagfile-workspace-' + side, id)
  } catch {
    /* Session preference. */
  }
}

async function initializePanes() {
  const result = await getSpaces()
  for (const side of ['left', 'right'] as const) {
    let preferred = result.panes?.[side]
    try {
      preferred ??= localStorage.getItem('tagfile-workspace-' + side) ?? undefined
    } catch {
      /* Session preference. */
    }
    const space =
      spaces.value.find((item) => item.id === preferred) ?? spaces.value.find((item) => item.id === result.active)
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
  } catch {
    /* Explicit catalog refresh remains available. */
  }
})

async function chooseFolder() {
  const side = focused.value
  await run(async () => {
    const space = await invoke<Space | null>(
      'workspace.choosePane',
      { action: 'open', side },
      { timeoutMs: 180_000 },
    ).catch((error) => {
      if (error instanceof Error && error.message === 'NOT_FOUND') return null
      throw error
    })
    if (!space) return
    await getSpaces()
    changeView('files')
    await mountPane(side, space)
    try {
      localStorage.setItem('tagfile-workspace-' + side, space.id)
    } catch {
      /* Session preference. */
    }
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
    const result = await invoke<Space | null>(
      'workspace.locate',
      { action: 'open', workspaceId: id },
      { timeoutMs: 180_000 },
    ).catch((error) => {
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
  const space = spaces.value.find((item) => item.id === id)
  if (!space) return
  try {
    await confirmAction(
      `将「${space.name}」从此设备的工作空间列表移除？原文件和空间数据会保留在文件夹中。`,
      '移除工作空间',
      '移除',
    )
  } catch {
    return
  }
  await run(async () => {
    await operate('workspace.forget', { workspaceId: id })
    await getSpaces()
    for (const side of ['left', 'right'] as const) {
      if (paneSpaceId(side) !== id) continue
      await mountPane(side, null)
      try {
        localStorage.removeItem('tagfile-workspace-' + side)
      } catch {
        /* Session preference. */
      }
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
  try {
    localStorage.setItem('tagfile-dual', String(dual.value))
  } catch {
    /* Session preference. */
  }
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
    else if (!link.offline)
      await run(async () => {
        await operate('links.openChild', {
          workspaceId: paneSpaceId(side),
          entryId: link.entry.id,
          path: entry.externalPath,
        })
      })
    return
  }
  if (entry.directory) await navigate(side, entry.path)
  else if (entry.kind === 'link' && entry.targetKind === 'directory' && entry.contentState !== 'notDownloaded') {
    await navigateLinked(side, entry, '')
  } else if (entry.contentState !== 'notDownloaded')
    await run(async () => {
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
      link: { entry, path, offline: false },
      revision: pane.revision,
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
  return navigate(side, pane.link ? pane.directory : (parts(pane.directory).at(-2)?.path ?? ''))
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
  pane.marked = marked ? [...new Set([...pane.marked, entry.id])] : pane.marked.filter((id) => id !== entry.id)
}

function chosen(side: Side, fallback?: Entry) {
  const pane = panes[side]
  return pane.marked.length && (!fallback || pane.marked.includes(fallback.id))
    ? pane.entries.filter((item) => pane.marked.includes(item.id))
    : fallback
      ? [fallback]
      : pane.selected
        ? [pane.selected]
        : []
}

async function bulk(changes: Record<string, unknown>, target?: Entry) {
  const pane = focused.value
  const items = target ? [target] : chosen(pane)
  if (!items.length || items.some((item) => item.externalPath !== undefined || !inWorkspace(item, pane)))
    return false
  let saved = false
  await run(async () => {
    const results = await operate<{ id: string; entry?: Entry; operationId: string; error?: string }[]>(
      'entries.bulk',
      {
        items: items.map((item) => ({ id: item.id, revision: item.revision })),
        changes,
        operationId: crypto.randomUUID(),
      },
    )
    const updated = results.find((result) => result.id === panes[pane].selected?.id)
    if (updated?.entry) {
      panes[pane].selected = updated.entry
      lastEdit.value = { entryId: updated.id, operationId: updated.operationId }
    }
    const failures = results.flatMap((result) => (result.error ? [result.error] : []))
    if (failures.length) notify('error', failures.join(' · '))
    saved = !failures.length
    await reloadAll()
  })
  return saved
}

async function addTag() {
  const values = tag.value
    .split(/[,，]/)
    .map((value) => value.trim())
    .filter(Boolean)
  if (!values.length) return
  if (await bulk({ tags: values })) tag.value = ''
}

async function saveField() {
  const name = fieldName.value.trim()
  if (!name) return
  const type = fields.value.find((field) => field.name === name)?.type
  let value: unknown = fieldValue.value
  if (type === 'number') value = fieldValue.value.trim() ? Number(fieldValue.value) : null
  if (type === 'bool') value = ['true', '是', '1'].includes(fieldValue.value.trim().toLowerCase())
  if (type === 'multi')
    value = fieldValue.value
      .split(/[,，]/)
      .map((item) => item.trim())
      .filter(Boolean)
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
  const parent = entry ? (parts(entry.path).at(-2)?.path ?? '') : ''
  destination.value =
    action === 'create'
      ? currentPane.value.directory
        ? currentPane.value.directory + '/'
        : ''
      : action === 'rename'
        ? (entry?.name ?? '')
        : action === 'move'
          ? parent
          : (entry?.path ?? '')
  operationOpen.value = true
}

function submitFileAction() {
  if (!validDestination.value) return
  void manage(fileAction.value === 'rename' ? 'move' : fileAction.value, operationPath.value, operationEntry.value)
}

async function addLink(kind: string, rebind = false) {
  const side = rebind ? detailSide.value : focused.value
  await run(async () => {
    await operate('links.choose', {
      workspaceId: paneSpaceId(side),
      kind,
      entryId: rebind ? detail.value?.id : '',
      directory: panes[side].directory,
      operationId: crypto.randomUUID(),
    })
    await reloadAll()
  })
}

async function fileCommand(command: string) {
  if (command === 'trash')
    await run(async () => {
      trash.value = await operate<Entry[]>('entries.trash')
      trashOpen.value = true
    })
  else if (command === 'scan')
    await run(async () => {
      await operate('entries.scan')
      notify('success', '已提交扫描任务。')
    })
  else if (command === 'forget') await forgetWorkspace(workspaceId.value)
}

async function purgeEntry(entry: Entry) {
  const owner = workspaceId.value
  try {
    await confirmAction(`永久删除「${entry.name}」？删除后无法从回收区还原。`, '永久删除', '永久删除')
  } catch {
    return
  }
  if (!trashOpen.value || workspaceId.value !== owner) return
  await run(async () => {
    try {
      await operate('entries.action', {
        action: 'purge',
        entryId: entry.id,
        path: '',
        operationId: crypto.randomUUID(),
      })
      notify('success', '已永久删除。')
    } finally {
      trash.value = await operate<Entry[]>('entries.trash')
    }
  })
}

function otherSide(side: Side): Side {
  return side === 'left' ? 'right' : 'left'
}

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
  if (selection.some((item) => !canAnalyze(item, side))) return
  const folder = selection.length === 1 && selection[0].directory ? selection[0] : null
  if (!folder && selection.some((item) => item.directory)) {
    notify('info', '请选择一个文件夹，或选择需要分析的文件。')
    return
  }
  const pane = panes[side]
  if (!selection.length && pane.directory && !pane.directoryId) return
  const link = selection.length === 1 && selection[0].kind === 'link' ? selection[0] : null
  analysisTarget.value = {
    entryIds: folder ? [] : selection.map((item) => item.id),
    directoryId: folder?.id ?? link?.id ?? (selection.length ? null : pane.directoryId),
    label:
      selection.length > 1
        ? `已选 ${selection.length} 个文件`
        : (folder?.path ?? selection[0]?.path ?? pane.directory) || space.name,
    external: Boolean(link),
  }
  analysisOpen.value = true
}

function jobCompleted(kind: string) {
  if (kind === 'ai.analyze') analysisRevision.value += 1
}

async function showFileMenu(event: MouseEvent | KeyboardEvent, side: Side, entry?: Entry) {
  if (event instanceof KeyboardEvent && event.key !== 'ContextMenu' && !(event.shiftKey && event.key === 'F10'))
    return
  event.preventDefault()
  event.stopPropagation()
  if (busy.value) return
  if (!panes[side].space?.available || (!entry && panes[side].link)) return
  focused.value = side
  const bounds = (event.target as Element | null)?.getBoundingClientRect()
  const [x, y] =
    event instanceof MouseEvent && (event.clientX || event.clientY)
      ? [event.clientX, event.clientY]
      : [bounds?.left ?? 0, bounds?.bottom ?? 0]
  menuOpen.value = false
  context.value = { side, entry, x, y }
  if (entry && inWorkspace(entry, side)) void selectEntry(side, entry)
  await nextTick()
  menuOpen.value = true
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
    await confirmAction(
      entries.length === 1 ? `将「${entries[0].name}」移到回收区？` : `将选中的 ${entries.length} 项移到回收区？`,
      '删除条目',
      '移到回收区',
    )
  } catch {
    return
  }
  if (space !== paneSpaceId(side) || busy.value) return
  const removed = new Set<string>()
  const failures: string[] = []
  await run(async () => {
    for (const entry of entries) {
      try {
        await operate('entries.action', {
          workspaceId: space,
          action: 'recycle',
          entryId: entry.id,
          path: '',
          operationId: crypto.randomUUID(),
        })
        removed.add(entry.id)
        if (entry.directory) updateBrowsedDirectory(space, entry.path, parts(entry.path).at(-2)?.path ?? '')
      } catch {
        failures.push(entry.name)
      }
    }
    const pane = panes[side]
    pane.marked = pane.marked.filter((id) => !removed.has(id))
    if (pane.selected && removed.has(pane.selected.id)) pane.selected = null
    if (detailsOpen.value && !detail.value) detailsOpen.value = false
    if (clipboard.value?.action === 'move')
      clipboard.value = {
        ...clipboard.value,
        entries: clipboard.value.entries.filter((entry) => !removed.has(entry.id)),
      }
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
  } else if (
    (command === 'cut' || command === 'copy') &&
    entries.length &&
    entries.every((item) => copyable(item, side))
  ) {
    clipboard.value = { action: command === 'cut' ? 'move' : 'copy', workspaceId: paneSpaceId(side), entries }
    notify(
      'info',
      `已${command === 'cut' ? '剪切' : '复制'} ${entries.length} 项。请在目标目录打开右键菜单并选择「粘贴」。`,
    )
  } else if (command === 'paste' && clipboard.value && canPasteTo(side) && (!entry || inWorkspace(entry, side))) {
    const current = clipboard.value
    const directory = entry?.directory ? entry.path : panes[side].directory
    const transferred = await transferTo(current.entries, current.workspaceId, side, directory, current.action)
    if (clipboard.value === current && current.action === 'move') {
      clipboard.value = { ...current, entries: current.entries.filter((item) => !transferred.has(item.id)) }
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
  const entries = chosen(source, entry).filter((item) => copyable(item, source))
  const token = crypto.randomUUID()
  drag.value = { source, entries, token, workspaceId: paneSpaceId(source) }
  event.dataTransfer.effectAllowed = 'copy'
  event.dataTransfer.setData(fileMime, token)
}

function finishDrag() {
  drag.value = null
  dropSide.value = null
}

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

async function transferTo(
  entries: Entry[],
  source: string,
  target: Side,
  destinationDirectory: string,
  action: 'copy' | 'move' = 'copy',
) {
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
      if (
        (entry.workspaceId && entry.workspaceId !== source) ||
        entry.externalPath !== undefined ||
        entry.contentState === 'notDownloaded' ||
        (!crossWorkspace && (path === entry.path || (entry.directory && path.startsWith(entry.path + '/'))))
      ) {
        skipped.push(entry.name)
        continue
      }
      try {
        const request = { workspaceId: source, action, entryId: entry.id, operationId: crypto.randomUUID() }
        if (crossWorkspace) {
          await operate('entries.transfer', {
            ...request,
            destinationWorkspaceId: destinationSpace.id,
            directory: destinationDirectory,
          })
        } else {
          await operate('entries.action', { ...request, path })
          if (action === 'move' && entry.directory) updateBrowsedDirectory(source, entry.path, path, true)
        }
        transferred.add(entry.id)
      } catch (failure) {
        failures.push(
          entry.name + (failure instanceof Error && failure.message ? '（' + failure.message + '）' : ''),
        )
      }
    }
    if (transferred.size && (crossWorkspace || action === 'copy')) {
      notify(
        'success',
        `已提交 ${transferred.size} 个${action === 'copy' ? '复制' : '移动'}任务，可在后台任务查看进度。`,
      )
    }
    if (transferred.size && action === 'move' && !crossWorkspace) {
      for (const pane of Object.values(panes)) {
        if (pane.space?.id !== source) continue
        pane.marked = pane.marked.filter((id) => !transferred.has(id))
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
  if (
    !dual.value ||
    !payload ||
    payload.source === side ||
    payload.workspaceId !== paneSpaceId(payload.source) ||
    event.dataTransfer?.getData(fileMime) !== payload.token
  )
    return
  event.preventDefault()
  event.stopPropagation()
  finishDrag()
  await transferTo(
    payload.entries,
    payload.workspaceId,
    side,
    entry?.directory ? entry.path : panes[side].directory,
  )
}

function parts(path: string) {
  const names = path.split('/').filter(Boolean)
  return names.map((name, index) => ({ name, path: names.slice(0, index + 1).join('/') }))
}

function entryIcon(entry: Entry) {
  return entry.directory ? Folder : entry.kind === 'link' ? Link : Document
}
function entryKind(entry: Entry) {
  return entry.directory
    ? '文件夹'
    : entry.kind === 'link'
      ? '外部链接'
      : (/\.([a-z0-9]{1,12})$/i.exec(entry.name)?.[1]?.toUpperCase() ?? '文件')
}

onMounted(async () => {
  try {
    if (localStorage.getItem('tagfile-layout') === '网格') layout.value = '网格'
    dual.value = localStorage.getItem('tagfile-dual') !== 'false'
    const sidebar = localStorage.getItem('tagfile-sidebar-collapsed')
    if (sidebar !== null) sidebarPreference.value = sidebar === 'true'
  } catch {
    /* Use the default desktop settings. */
  }
  window.addEventListener('keydown', onShortcut)
  narrowLayout.addEventListener('change', updateSidebar)
  await run(initializePanes)
  availabilityTimer = window.setInterval(() => {
    void refreshWorkspaceStatus().catch(() => {
      /* The workspace page offers an explicit refresh. */
    })
  }, 4000)
  try {
    removeSubscription = await listen<{ workspaceId: string }>(
      'workspace.changed',
      { scope: 'active' },
      (payload) => {
        if (visibleSides.value.some((side) => paneSpaceId(side) === payload.workspaceId)) requestReload()
      },
    )
  } catch {
    /* Explicit refresh remains available. */
  }
})
onUnmounted(() => {
  window.clearInterval(availabilityTimer)
  window.removeEventListener('keydown', onShortcut)
  narrowLayout.removeEventListener('change', updateSidebar)
  void removeSubscription?.()
})
</script>

<template>
  <TitleBar :collapsed="sidebarCollapsed" @toggle="toggleSidebar">
    <div v-if="view === 'files' && active" class="global-search">
      <SearchField
        :id="'file-search-' + focused"
        v-model="currentPane.query"
        aria-label="搜索文件"
        :placeholder="(dual ? labels[focused] + ' · ' : '') + '搜索文件、标签或字段'"
        :disabled="!!currentPane.link || !active.available"
        @keydown.enter.prevent="!$event.isComposing && goToPage(focused)"
        @clear="goToPage(focused)"
      />
      <kbd v-if="!currentPane.query">{{ shortcuts.search }}</kbd>
    </div>
  </TitleBar>
  <div class="app-shell" :class="{ collapsed: sidebarCollapsed }">
    <aside class="app-sidebar">
      <nav id="main-navigation" aria-label="主导航">
        <template v-for="(label, item) in views" :key="item">
          <button
            v-if="item !== 'settings'"
            :data-view="item"
            :aria-label="label"
            :title="label"
            :aria-current="view === item ? 'page' : undefined"
            @click="changeView(item)"
          >
            <component :is="viewIcons[item]" />
            <span>{{ label }}</span>
          </button>
          <button
            v-if="item === 'workspaces'"
            :disabled="!active?.available || !!currentPane.link"
            title="标签库"
            aria-label="标签库"
            @click="
              changeView('files');
              catalogOpen = true
            "
          >
            <CollectionTag />
            <span>标签库</span>
          </button>
        </template>
      </nav>
      <div v-if="!sidebarCollapsed" class="sidebar-places">
        <h3>
          工作空间
          <Button size="icon-xs" variant="ghost" aria-label="打开工作空间" @click="chooseFolder" :disabled="busy">
            <Plus />
          </Button>
        </h3>
        <button
          v-for="space in spaces"
          :key="space.id"
          :title="space.path"
          :disabled="busy"
          :class="{ current: active?.id === space.id }"
          @click="
            changeView('files');
            switchSpace(space.id)
          "
        >
          <HardDrive />
          <span class="truncate">{{ space.name }}</span>
          <small v-if="!space.available">离线</small>
        </button>
        <template v-if="usedTags.length && !currentPane.link">
          <h3>当前页标签</h3>
          <button
            v-for="name in usedTags"
            :key="name"
            :title="name"
            :disabled="busy"
            @click="
              changeView('files');
              searchTags(JSON.stringify('+' + name))
            "
          >
            <i class="tag-dot" :style="{ background: tagColor(name) }"></i>
            <span class="truncate">{{ name }}</span>
            <small>{{ currentPane.entries.filter((row) => row.tags.includes(name)).length }}</small>
          </button>
        </template>
      </div>
      <div class="mt-auto pt-2 border-t">
        <button
          :disabled="busy || !active?.available"
          @click="fileCommand('trash')"
          title="回收区"
          aria-label="回收区"
        >
          <Delete />
          <span>回收区</span>
        </button>
        <button
          data-view="settings"
          :aria-current="view === 'settings' ? 'page' : undefined"
          title="设置"
          aria-label="设置"
          @click="changeView('settings')"
        >
          <Setting />
          <span>设置</span>
        </button>
        <button
          class="sidebar-theme"
          :aria-label="dark ? '切换为浅色外观' : '切换为深色外观'"
          :title="dark ? '切换为浅色外观' : '切换为深色外观'"
          @click="setTheme(dark ? 'light' : 'dark')"
        >
          <component :is="dark ? Sunny : Moon" />
          <span>{{ dark ? '浅色外观' : '深色外观' }}</span>
        </button>
      </div>
    </aside>
    <main class="app-main">
      <header class="app-header" v-if="view !== 'devices' && view !== 'settings'">
        <Button
          id="choose-folder"
          aria-label="打开文件夹"
          :title="'打开文件夹 ' + shortcuts.folder"
          :disabled="busy"
          variant="ghost"
          size="sm"
          @click="chooseFolder"
        >
          <FolderOpen />
          <span>打开文件夹</span>
        </Button>
        <template v-if="view === 'files' && hasWorkspace">
          <Button
            variant="ghost"
            size="sm"
            :disabled="busy || !active?.available || !!currentPane.link"
            :title="'新建文件夹 ' + shortcuts.create"
            aria-label="新建文件夹"
            @click="planFileAction('create')"
          >
            <FolderAdd />
            <span>新建文件夹</span>
          </Button>
          <DropdownMenu>
            <DropdownMenuTrigger as-child>
              <Button
                variant="ghost"
                size="sm"
                aria-label="添加链接"
                :disabled="busy || !active?.available || !!currentPane.link"
              >
                <Link />
                <span>添加链接</span>
                <ArrowDown />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start">
              <DropdownMenuItem @select="addLink('file')">
                <Document />
                链接文件
              </DropdownMenuItem>
              <DropdownMenuItem @select="addLink('directory')">
                <Folder />
                链接文件夹
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
          <Button
            class="catalog-toggle"
            variant="ghost"
            size="sm"
            :title="'标签库 ' + shortcuts.catalog"
            aria-label="标签库"
            :disabled="!active?.available || !!currentPane.link"
            @click="catalogOpen = true"
          >
            <CollectionTag />
            <span>标签库</span>
          </Button>
          <Button
            variant="ghost"
            size="sm"
            aria-label="AI 分析"
            :title="'AI 分析 ' + shortcuts.analyze"
            :disabled="
              busy ||
              !!currentPane.link ||
              !active?.available ||
              chosen(focused).some((item) => !canAnalyze(item, focused))
            "
            @click="startAnalysis(focused)"
          >
            <MagicStick />
            <span>AI 分析</span>
          </Button>
          <DropdownMenu>
            <DropdownMenuTrigger as-child>
              <Button
                size="icon-sm"
                variant="ghost"
                aria-label="更多空间操作"
                title="更多空间操作"
                :disabled="busy || !active?.available"
              >
                <MoreFilled />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start">
              <DropdownMenuItem @select="fileCommand('trash')">
                <Delete />
                回收区
              </DropdownMenuItem>
              <DropdownMenuItem @select="fileCommand('scan')">
                <Refresh />
                重扫空间
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem @select="fileCommand('forget')">从列表移除</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
          <div class="ml-auto flex gap-2 items-center">
            <CheckField v-model="across">跨空间搜索</CheckField>
            <div class="segments" role="group" aria-label="显示方式">
              <button
                v-for="item in ['列表', '网格']"
                :key="item"
                :aria-label="item"
                :title="item"
                :aria-pressed="layout === item"
                @click="layout = item"
              >
                <component :is="item === '列表' ? List : Grid" />
              </button>
            </div>
            <Button
              class="dual-toggle"
              :title="'双栏 ' + shortcuts.dual"
              variant="ghost"
              size="sm"
              aria-label="双栏"
              :aria-pressed="dual"
              @click="toggleDual"
            >
              <Columns2 />
              <span>双栏</span>
            </Button>
          </div>
        </template>
        <Choice
          v-if="view !== 'files' && view !== 'workspaces'"
          class="workspace-picker"
          aria-label="工作空间"
          placeholder="选择工作空间"
          :model-value="workspaceId"
          :disabled="busy || !spaces.length"
          menu-class="workspace-options"
          @update:model-value="switchSpace($event)"
        >
          <SelectItem v-for="space in spaces" :key="space.id" :value="space.id">
            {{ space.name }}{{ space.available ? '' : '（离线）' }}
          </SelectItem>
        </Choice>
      </header>
      <ResizablePanelGroup v-show="view === 'files'" direction="vertical" class="file-layout">
        <ResizablePanel :min-size="30" :order="1">
          <section class="file-view" aria-label="文件浏览" :aria-busy="busy">
            <template v-if="hasWorkspace">
              <ResizablePanelGroup :key="dual ? 'dual' : 'single'" direction="horizontal" class="file-panes">
                <template v-for="(side, index) in visibleSides" :key="side">
                  <ResizableHandle v-if="index" />
                  <ResizablePanel :min-size="dual ? 24 : 0" :order="index">
                    <section
                      :data-pane="side"
                      tabindex="-1"
                      :class="['file-pane', { 'pane-focused': focused === side, 'drop-target': dropSide === side }]"
                      :aria-label="labels[side]"
                      @dragover="allowDrop($event, side)"
                      @dragleave="leavePane($event, side)"
                      @drop="handleDrop($event, side)"
                      @pointerdown="focusPane(side)"
                      @focusin="focusPane(side)"
                    >
                      <div class="pane-workspace">
                        <HardDrive class="size-4 text-muted-foreground shrink-0" />
                        <Choice
                          class="workspace-picker"
                          menu-class="workspace-options"
                          :aria-label="dual ? labels[side] + '工作空间' : '工作空间'"
                          placeholder="选择工作空间"
                          :model-value="paneSpaceId(side) || undefined"
                          :disabled="busy"
                          @update:model-value="switchSpace(String($event), side)"
                        >
                          <SelectItem v-for="space in spaces" :key="space.id" :value="space.id">
                            {{ space.available ? space.name : space.name + '（离线）' }}
                          </SelectItem>
                        </Choice>
                      </div>
                      <EmptyState
                        v-if="!panes[side].space?.available"
                        class="pane-empty"
                        :description="panes[side].space ? '工作空间离线' : '选择工作空间开始浏览'"
                      >
                        <div class="flex items-center flex-wrap gap-2" v-if="panes[side].space">
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            :disabled="busy"
                            @click="run(() => refreshWorkspaceStatus(true))"
                          >
                            <Refresh />
                            刷新状态
                          </Button>
                          <Button
                            type="button"
                            size="sm"
                            variant="default"
                            :disabled="busy"
                            @click="locateWorkspace(paneSpaceId(side))"
                          >
                            <Folder />
                            重新定位
                          </Button>
                        </div>
                      </EmptyState>
                      <template v-else>
                        <div class="pane-heading">
                          <div class="pane-breadcrumb">
                            <span v-if="panes[side].space && (panes[side].link || panes[side].directory)">
                              <Button
                                class="px-1.5 h-7"
                                type="button"
                                size="sm"
                                variant="ghost"
                                :disabled="busy"
                                @click="navigate(side, '')"
                              >
                                {{ panes[side].space?.name }}
                              </Button>
                            </span>
                            <span v-for="part in parts(panes[side].directory)" :key="part.path">
                              <Button
                                class="px-1.5 h-7"
                                type="button"
                                size="sm"
                                variant="ghost"
                                :disabled="busy"
                                :title="part.name"
                                @click="navigate(side, part.path)"
                              >
                                {{ part.name }}
                              </Button>
                            </span>
                            <template v-if="panes[side].link">
                              <span>
                                <Button
                                  class="px-1.5 h-7"
                                  type="button"
                                  size="sm"
                                  variant="ghost"
                                  :disabled="busy"
                                  @click="navigateLinked(side, panes[side].link!.entry, '')"
                                >
                                  {{ panes[side].link?.entry.name.replace(/\.taglink$/i, '') }}
                                </Button>
                              </span>
                              <span v-for="part in parts(panes[side].link?.path ?? '')" :key="'link-' + part.path">
                                <Button
                                  class="px-1.5 h-7"
                                  type="button"
                                  size="sm"
                                  variant="ghost"
                                  :disabled="busy"
                                  :title="part.name"
                                  @click="navigateLinked(side, panes[side].link!.entry, part.path)"
                                >
                                  {{ part.name }}
                                </Button>
                              </span>
                            </template>
                          </div>
                          <Button
                            type="button"
                            size="icon-sm"
                            variant="ghost"
                            aria-label="上一级"
                            title="上一级"
                            :disabled="busy || (!panes[side].directory && !panes[side].link)"
                            @click="goUp(side)"
                          >
                            <ArrowLeft />
                          </Button>
                        </div>
                        <Notice
                          v-if="panes[side].link?.offline"
                          tone="info"
                          title="原目录不可用，正在浏览本机保存的结构。"
                        />
                        <div class="pane-controls">
                          <Button
                            v-if="panes[side].appliedQuery"
                            class="max-w-36"
                            variant="secondary"
                            size="xs"
                            title="清除筛选"
                            @click="
                              panes[side].query = '';
                              goToPage(side)
                            "
                          >
                            <span class="truncate">{{ panes[side].appliedQuery }}</span>
                            <Close />
                          </Button>
                          <Button
                            type="button"
                            size="icon-sm"
                            variant="ghost"
                            aria-label="刷新"
                            :title="'刷新 ' + shortcuts.refresh"
                            :disabled="busy"
                            @click="goToPage(side, panes[side].page)"
                          >
                            <Refresh />
                          </Button>
                          <Button
                            type="button"
                            size="icon-sm"
                            variant="ghost"
                            aria-label="条目详情"
                            title="条目详情"
                            :disabled="busy || !panes[side].selected"
                            @click="inspect(side)"
                          >
                            <View />
                          </Button>

                          <Button
                            type="button"
                            size="icon-sm"
                            variant="ghost"
                            v-if="dual"
                            aria-label="复制到另一栏"
                            title="复制到另一栏"
                            :disabled="
                              busy ||
                              !panes[otherSide(side)].space?.available ||
                              !!panes[otherSide(side)].link ||
                              !chosen(side).some((item) => copyable(item, side))
                            "
                            @click="
                              transferTo(
                                chosen(side),
                                paneSpaceId(side),
                                otherSide(side),
                                panes[otherSide(side)].directory,
                              )
                            "
                          >
                            <CopyDocument />
                          </Button>
                        </div>

                        <div class="pane-content" @contextmenu="showFileMenu($event, side)">
                          <EmptyState
                            v-if="!panes[side].entries.length"
                            class="min-h-full"
                            :description="panes[side].appliedQuery ? '没有匹配的文件' : '此文件夹为空'"
                          />
                          <EntryCollection
                            v-else
                            :entries="panes[side].entries"
                            :grid="layout === '网格'"
                            :compact="appearance.compact"
                          >
                            <template #default="{ row }">
                              <div
                                class="file-entry"
                                :class="{
                                  selected: panes[side].selected?.id === row.id,
                                  marked: panes[side].marked.includes(row.id),
                                }"
                                @contextmenu="showFileMenu($event, side, row)"
                                @click="selectEntry(side, row)"
                                @dblclick="openEntry(side, row)"
                              >
                                <div class="mark-slot" @click.stop @dblclick.stop>
                                  <Checkbox
                                    v-if="row.externalPath === undefined && inWorkspace(row, side)"
                                    :aria-label="'选择 ' + row.name"
                                    :model-value="panes[side].marked.includes(row.id)"
                                    @update:model-value="markEntry(side, row, $event === true)"
                                  />
                                </div>
                                <button
                                  class="entry-button"
                                  :title="row.path"
                                  :disabled="busy"
                                  :data-entry-path="row.path"
                                  :draggable="dual && copyable(row, side)"
                                  @keydown.enter.exact.prevent.stop="openEntry(side, row)"
                                  @keydown="showFileMenu($event, side, row)"
                                  @dragstart="startDrag($event, side, row)"
                                  @dragend="finishDrag"
                                  @dragover="allowDrop($event, side, row)"
                                  @drop="handleDrop($event, side, row)"
                                >
                                  <FileGlyph
                                    :name="row.name"
                                    :kind="entryKind(row)"
                                    :workspace="paneSpaceId(side)"
                                    :entry-id="row.id"
                                    :revision="row.revision"
                                    :preview="
                                      !row.workspaceName &&
                                      row.externalPath === undefined &&
                                      row.contentState !== 'notDownloaded'
                                    "
                                  />
                                  <span class="min-w-0 truncate">
                                    {{ panes[side].appliedQuery ? row.path : row.name }}
                                    <small
                                      v-if="row.workspaceName || row.contentState === 'notDownloaded'"
                                      class="block truncate text-muted-foreground"
                                    >
                                      {{ row.workspaceName || '未下载正文' }}
                                    </small>
                                  </span>
                                </button>
                                <div class="file-tags">
                                  <span
                                    v-for="value in row.tags.slice(0, 2)"
                                    :key="value"
                                    :title="value"
                                    class="tag-pill"
                                    :style="{ '--tag': tagColor(value) }"
                                  >
                                    {{ value }}
                                  </span>
                                  <small v-if="row.tags.length > 2">+{{ row.tags.length - 2 }}</small>
                                </div>
                                <span class="entry-type">{{ entryKind(row) }}</span>
                              </div>
                            </template>
                          </EntryCollection>
                        </div>
                        <div class="pane-footer">
                          <span class="text-primary" v-if="panes[side].marked.length">
                            已选 {{ panes[side].marked.length }} 项
                          </span>
                          <Pager
                            :page="panes[side].page"
                            :page-size="100"
                            :total="panes[side].total"
                            :disabled="busy"
                            @go="goToPage(side, $event)"
                          />
                        </div>
                      </template>
                    </section>
                  </ResizablePanel>
                </template>
              </ResizablePanelGroup>
            </template>
            <EmptyState
              v-else
              class="welcome"
              :description="active ? '工作空间暂不可用' : '选择一个文件夹作为工作空间'"
            >
              <Button :disabled="busy" @click="chooseFolder">
                <FolderOpen />
                打开本地文件夹
              </Button>
            </EmptyState>
          </section>
        </ResizablePanel>
        <ResizableHandle v-if="detailsOpen" />
        <ResizablePanel
          v-if="detailsOpen"
          :order="2"
          :min-size="20"
          :default-size="detailSize"
          @resize="
            (size) => {
              if (size >= 20 && size <= 70) detailSize = size
            }
          "
        >
          <!-- Detail contents are part of the file view's vertical splitter. -->
          <section
            class="entry-panel"
            aria-label="条目详情"
            @pointerdown="focused = detailSide"
            @focusin="focused = detailSide"
          >
            <div class="entry-panel-heading">
              <strong>条目详情</strong>
              <Button
                type="button"
                size="icon-sm"
                variant="ghost"
                aria-label="关闭底部面板"
                title="关闭底部面板"
                @click="detailsOpen = false"
              >
                <Close />
              </Button>
            </div>
            <EmptyState v-if="!detail" description="选择文件查看详情" />
            <div v-else class="overflow-auto entry-panel-scroll">
              <div class="details">
                <div class="flex items-center flex-wrap gap-2 detail-header">
                  <span class="glyph large"><component :is="entryIcon(detail)" /></span>
                  <span class="text-base">{{ detail.name }}</span>
                  <Badge variant="secondary" data-tone="info">{{ entryKind(detail) }}</Badge>
                  <Button
                    type="button"
                    size="sm"
                    variant="default"
                    v-if="detail.contentState !== 'notDownloaded'"
                    :disabled="busy || !!panes[detailSide].link?.offline"
                    @click="openEntry(detailSide, detail)"
                  >
                    打开
                  </Button>
                  <template v-if="detail.externalPath === undefined">
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      :disabled="busy"
                      @click="planFileAction('rename')"
                    >
                      重命名
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      :disabled="busy"
                      @click="planFileAction('copy')"
                    >
                      复制
                    </Button>
                    <Button
                      class="text-destructive"
                      type="button"
                      size="sm"
                      variant="ghost"
                      :disabled="busy || !copyable(detail)"
                      @click="recycleEntries(detailSide, [detail])"
                    >
                      移到回收区
                    </Button>
                    <template v-if="detail.kind === 'link'">
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        :disabled="busy"
                        @click="addLink('file', true)"
                      >
                        绑定文件
                      </Button>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        :disabled="busy"
                        @click="addLink('directory', true)"
                      >
                        绑定文件夹
                      </Button>
                    </template>
                  </template>
                </div>
                <Notice
                  v-if="detail.contentState === 'notDownloaded'"
                  title="仅有元数据，可在设备面板下载正文。"
                  tone="info"
                />
                <FilePreview
                  v-if="
                    view === 'files' &&
                    !detail.directory &&
                    detail.targetKind !== 'directory' &&
                    detail.contentState !== 'notDownloaded'
                  "
                  :key="paneSpaceId(detailSide) + '/' + detail.id + '/' + detail.revision"
                  :workspace-id="paneSpaceId(detailSide)"
                  :entry-id="
                    detail.externalPath === undefined ? detail.id : (panes[detailSide].link?.entry.id ?? detail.id)
                  "
                  :external-path="detail.externalPath"
                  :offline="panes[detailSide].link?.offline"
                  :name="detail.name"
                  compact
                />
                <template v-if="detail.externalPath === undefined">
                  <SectionPanel heading="标签">
                    <div v-if="detail.tags.length" class="flex items-center flex-wrap gap-2 detail-tags">
                      <Badge
                        variant="secondary"
                        v-for="value in detail.tags"
                        :key="value"
                        draggable="true"
                        @dragstart="$event.dataTransfer?.setData(tagMime, value)"
                      >
                        {{ value }}
                        <button :aria-label="'移除标签 ' + value" @click="bulk({ tag: value, remove: true })">
                          <Close class="size-3" />
                        </button>
                      </Badge>
                    </div>
                    <form class="detail-tag-form" @submit.prevent="addTag">
                      <Input v-model="tag" aria-label="新标签" placeholder="输入标签，逗号分隔" />
                      <Button type="submit" size="sm" variant="outline" :disabled="busy || !tag.trim()">
                        添加
                      </Button>
                      <Button
                        type="button"
                        size="sm"
                        variant="ghost"
                        v-if="detail.tags.length"
                        :disabled="busy"
                        @click="bulk({ clear: true })"
                      >
                        清空
                      </Button>
                    </form>
                  </SectionPanel>
                  <SectionPanel heading="自定义字段">
                    <dl class="facts" v-if="Object.keys(detail.fields).length">
                      <div v-for="(value, name) in detail.fields" :key="name">
                        <dt>{{ String(name) }}</dt>
                        <dd>{{ value }}</dd>
                      </div>
                    </dl>
                    <form class="entry-field-form" @submit.prevent="saveField">
                      <div class="entry-field-inputs">
                        <div class="field">
                          <span class="field-label">字段名称</span>
                          <div class="field-control">
                            <Input
                              v-model="fieldName"
                              list="defined-fields"
                              aria-label="字段名称"
                              placeholder="选择或输入"
                            />
                            <datalist id="defined-fields">
                              <option
                                v-for="field in fields.filter((item) => !item.archived)"
                                :key="field.id"
                                :value="field.name"
                              />
                            </datalist>
                          </div>
                        </div>
                        <div class="field">
                          <span class="field-label">字段值</span>
                          <div class="field-control">
                            <Input v-model="fieldValue" aria-label="字段值" placeholder="输入值" />
                          </div>
                        </div>
                      </div>
                      <div class="flex items-center flex-wrap gap-2 field-buttons">
                        <Button type="submit" size="sm" variant="outline" :disabled="busy || !fieldName">
                          保存字段
                        </Button>
                        <Button
                          class="text-primary"
                          type="button"
                          size="sm"
                          variant="secondary"
                          :disabled="busy"
                          @click="bulk({ field: '状态', value: '完成' })"
                        >
                          标记完成
                        </Button>
                        <Button
                          type="button"
                          size="sm"
                          variant="ghost"
                          v-if="lastEdit?.entryId === detail.id"
                          :disabled="busy"
                          @click="
                            bulk({ undo: lastEdit?.operationId }, detail);
                            lastEdit = null
                          "
                        >
                          撤销上次修改
                        </Button>
                      </div>
                    </form>
                  </SectionPanel>
                  <ExternalLinkPanel
                    v-if="paneSpaceId(detailSide) && detail.contentState !== 'notDownloaded'"
                    :key="paneSpaceId(detailSide) + detail.id + detail.kind + detail.revision"
                    :workspace-id="paneSpaceId(detailSide)"
                    :entry-id="detail.id"
                    :entry-path="detail.path"
                    :kind="detail.kind"
                    :target-kind="detail.targetKind"
                    :directory="panes[detailSide].directory"
                    :open-request="0"
                    @changed="run(reloadAll)"
                  />
                </template>
              </div>
            </div>
          </section>
        </ResizablePanel>
      </ResizablePanelGroup>
      <footer v-if="view === 'files' && active" class="statusbar">
        <HardDrive class="size-3.5" />
        <span id="active-folder" class="truncate" :title="active.path">{{ active.path }}</span>
        <span class="ml-auto shrink-0">
          {{ dual ? labels[focused] + ' · ' : '' }}{{ active.available ? '在线' : '离线' }}
        </span>
      </footer>

      <div v-if="view === 'workspaces'" class="overflow-auto tool-view">
        <WorkspacesView
          :workspaces="spaces"
          :busy="busy"
          @refresh="run(() => refreshWorkspaceStatus(true))"
          @locate="locateWorkspace"
          @forget="forgetWorkspace"
        />
      </div>
      <div v-if="visited.has('devices')" v-show="view === 'devices'" class="overflow-auto tool-view">
        <SyncView :workspace-id="workspaceId" :workspaces="spaces" :refresh-spaces="getSpaces" />
      </div>
      <div v-if="view === 'ai'" class="overflow-auto tool-view">
        <AiPanel
          :key="workspaceId"
          :workspace-id="workspaceId"
          :results-revision="analysisRevision"
          @changed="run(reloadAll)"
        />
      </div>
      <div v-show="view === 'jobs'" class="overflow-auto tool-view">
        <JobsView
          v-if="active?.available"
          :workspace-id="workspaceId"
          @changed="requestReload"
          @completed="jobCompleted"
        />
        <EmptyState v-else description="打开工作空间后可以查看后台任务" />
      </div>
      <div v-if="view === 'settings'" class="overflow-auto tool-view">
        <SettingsView
          v-model:shortcuts="shortcuts"
          :theme="themePreference"
          @theme="setTheme"
          :appearance="appearance"
          @update:appearance="setAppearance"
        />
      </div>
    </main>

    <DropdownMenu v-model:open="menuOpen" :modal="false">
      <DropdownMenuTrigger as-child>
        <span
          class="fixed size-px pointer-events-none"
          :style="{ left: context?.x + 'px', top: context?.y + 'px' }"
          aria-hidden="true"
          tabindex="-1"
        />
      </DropdownMenuTrigger>
      <DropdownMenuContent class="file-context-menu" align="start" aria-label="文件操作" @close-auto-focus.prevent>
        <DropdownMenuItem
          v-if="context?.entry"
          data-file-command="open"
          :disabled="
            context.entry.externalPath !== undefined
              ? !context.entry.directory && panes[context.side].link?.offline
              : !copyable(context.entry, context.side)
          "
          @select="contextCommand('open')"
        >
          <Folder />
          打开
        </DropdownMenuItem>
        <template v-if="context?.entry && context.entry.externalPath === undefined">
          <DropdownMenuItem data-file-command="details" @select="contextCommand('details')">
            <View />
            查看详情
            <DropdownMenuShortcut>{{ shortcuts.details }}</DropdownMenuShortcut>
          </DropdownMenuItem>
          <DropdownMenuItem
            data-file-command="analyze"
            :disabled="contextEntries.some((item) => !canAnalyze(item, context?.side)) || !contextEntries.length"
            @select="contextCommand('analyze')"
          >
            <MagicStick />
            AI 分析
            <DropdownMenuShortcut>{{ shortcuts.analyze }}</DropdownMenuShortcut>
          </DropdownMenuItem>
          <DropdownMenuItem
            data-file-command="cut"
            :disabled="!contextEntries.length || !contextEntries.every((item) => copyable(item, context?.side))"
            @select="contextCommand('cut')"
          >
            <Scissor />
            剪切
            <DropdownMenuShortcut>{{ shortcuts.cut }}</DropdownMenuShortcut>
          </DropdownMenuItem>
          <DropdownMenuItem
            data-file-command="copy"
            :disabled="!contextEntries.length || !contextEntries.every((item) => copyable(item, context?.side))"
            @select="contextCommand('copy')"
          >
            <CopyDocument />
            复制
            <DropdownMenuShortcut>{{ shortcuts.copy }}</DropdownMenuShortcut>
          </DropdownMenuItem>
        </template>
        <DropdownMenuItem
          v-if="context?.entry?.externalPath === undefined"
          data-file-command="paste"
          :disabled="!canPaste || !!(context?.entry && !inWorkspace(context.entry, context.side))"
          @select="contextCommand('paste')"
        >
          <Document />
          粘贴
          <DropdownMenuShortcut>{{ shortcuts.paste }}</DropdownMenuShortcut>
        </DropdownMenuItem>
        <template v-if="context?.entry && context.entry.externalPath === undefined">
          <DropdownMenuItem
            data-file-command="rename"
            :disabled="contextEntries.length !== 1 || !copyable(context.entry, context.side)"
            @select="contextCommand('rename')"
          >
            <Edit />
            重命名
            <DropdownMenuShortcut>{{ shortcuts.rename }}</DropdownMenuShortcut>
          </DropdownMenuItem>
          <DropdownMenuItem
            data-file-command="move"
            :disabled="contextEntries.length !== 1 || !copyable(context.entry, context.side)"
            @select="contextCommand('move')"
          >
            <Folder />
            移动到文件夹
          </DropdownMenuItem>
          <DropdownMenuItem
            data-file-command="recycle"
            :disabled="!contextEntries.length || !contextEntries.every((item) => copyable(item, context?.side))"
            @select="contextCommand('recycle')"
          >
            <Delete />
            删除
            <DropdownMenuShortcut>{{ shortcuts.recycle }}</DropdownMenuShortcut>
          </DropdownMenuItem>
        </template>
      </DropdownMenuContent>
    </DropdownMenu>
    <aside v-if="catalogOpen" class="catalog-dock" @keydown.esc="catalogOpen = false">
      <div class="flex items-center justify-between pb-3">
        <h2 class="flex gap-2 items-center">
          <CollectionTag class="size-4 text-primary" />
          标签库
        </h2>
        <Button variant="ghost" size="icon-sm" aria-label="关闭标签库" @click="catalogOpen = false">
          <Close />
        </Button>
      </div>
      <CatalogPanel
        v-if="active?.available"
        :key="active.id"
        :workspace-id="active.id"
        :directory="currentPane.directory"
        :used-tags="usedTags"
        @query="searchTags"
        @tag="(value) => bulk({ tag: value })"
        @fields="(value) => (fields = value)"
        @changed="run(reloadAll)"
      />
    </aside>
    <Toaster position="bottom-right" :theme="dark ? 'dark' : 'light'" close-button />
    <ConfirmDialog />
    <Modal v-model="analysisOpen" title="AI 分析" width="min(92vw, 760px)">
      <div class="overflow-auto" v-if="analysisOpen && analysisTarget" style="max-height: 65vh">
        <AiPanel
          :workspace-id="workspaceId"
          :entry-ids="analysisTarget.entryIds"
          :directory-id="analysisTarget.directoryId"
          :target-label="analysisTarget.label"
          :can-bind-external="analysisTarget.external"
          :results-revision="analysisRevision"
          contextual
          @changed="run(reloadAll)"
        />
      </div>
    </Modal>
    <Modal v-model="operationOpen" :title="fileActionLabels[fileAction]" width="min(92vw, 480px)">
      <form @submit.prevent="submitFileAction">
        <div class="field" v-if="fileAction === 'rename'">
          <span class="field-label">新名称</span>
          <div class="field-control">
            <Input v-model="destination" aria-label="新名称" />
          </div>
        </div>
        <div class="field" v-else-if="fileAction === 'move'">
          <span class="field-label">目标文件夹</span>
          <div class="field-control">
            <Input v-model="destination" aria-label="目标文件夹" placeholder="留空表示工作空间根目录" />
          </div>
        </div>
        <div class="field" v-else>
          <span class="field-label">空间内目标路径</span>
          <div class="field-control"><Input v-model="destination" aria-label="空间内目标路径" /></div>
        </div>
        <div class="flex items-center flex-wrap gap-2">
          <Button type="submit" size="sm" variant="default" :disabled="busy || !validDestination">确认</Button>
          <Button type="button" size="sm" variant="outline" @click="operationOpen = false">取消</Button>
        </div>
      </form>
    </Modal>
    <Modal v-model="trashOpen" title="回收区" width="min(92vw, 680px)">
      <EmptyState v-if="!trash.length" description="回收区为空" />
      <ul v-else class="divide-y max-h-96 overflow-auto">
        <li v-for="row in trash" :key="row.id" class="flex gap-3 items-center py-2">
          <span class="truncate mr-auto" :title="row.path">{{ row.path }}</span>
          <Button variant="ghost" :disabled="busy" @click="manage('restore', '', row)">还原</Button>
          <Button variant="ghost" class="text-destructive" :disabled="busy" @click="purgeEntry(row)">
            永久删除
          </Button>
        </li>
      </ul>
    </Modal>
  </div>
</template>
