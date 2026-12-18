<script setup lang="ts">
import { t as tr } from '@/i18n'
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

import type { Entry, ListAttributes } from '@/types/entry'
import WorkspaceTabs from '@/components/WorkspaceTabs.vue'
import FileGlyph from '@/components/FileGlyph.vue'
import { columns, columnText } from '@/services/columns'
import ColumnMenu from '@/components/ColumnMenu.vue'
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
  indexing?: boolean
  indexFailed?: boolean
}
interface LinkedLocation {
  entry: Entry
  path: string
  offline: boolean
}
interface LinkedPage {
  entries: (ListAttributes & { path: string; name: string; directory: boolean })[]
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
  folderScope: 'direct' | 'tree' | null
  searching: boolean
  indexing: boolean
  indexFailed: boolean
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
const labels = {
  get left() {
    return tr('leftPane')
  },
  get right() {
    return tr('rightPane')
  },
}
const views = {
  get files() {
    return tr('files')
  },
  get workspaces() {
    return tr('workspaces')
  },
  get devices() {
    return tr('devices')
  },
  get ai() {
    return tr('aiAssistant')
  },
  get jobs() {
    return tr('tasks')
  },
  get settings() {
    return tr('settings')
  },
}
const viewIcons = {
  files: Folder,
  workspaces: FolderAdd,
  devices: Connection,
  ai: MagicStick,
  jobs: Tickets,
  settings: Setting,
}
const fileActionLabels = {
  get create() {
    return tr('newFolder')
  },
  get rename() {
    return tr('rename')
  },
  get move() {
    return tr('moveToFolder')
  },
  get copy() {
    return tr('copy')
  },
}

function newPane(space: Space | null = null, directory = space?.directory ?? ''): Pane {
  return {
    space,
    link: null,
    directory,
    directoryId: '',
    entries: [],
    query: '',
    appliedQuery: '',
    folderScope: null,
    searching: false,
    indexing: false,
    indexFailed: false,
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
const hasWorkspace = computed(() => spaces.value.length > 0)
const view = ref<ViewName>('files')
const visited = ref(new Set<ViewName>())
const layout = ref<'list' | 'grid'>('list')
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
const columnFields = computed(() => [
  ...new Set([
    ...fields.value.filter((field) => !field.archived).map((field) => field.name),
    ...visibleSides.value.flatMap((side) => panes[side].entries.flatMap((entry) => Object.keys(entry.fields))),
  ]),
])
const fieldName = ref('')
const fieldValue = ref('')
watch([() => paneSpaceId(detailSide.value), () => detail.value?.id], () => {
  tag.value = ''
  fieldName.value = ''
  fieldValue.value = ''
})
const lastEdit = ref<{ entryId: string; operationId: string } | null>(null)
const catalogOpen = ref(false)
const catalogRevision = ref(0)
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
    notify('warning', tr('couldNotSaveShortcutsChangesApply'))
  }
})

function onShortcut(event: KeyboardEvent) {
  if (event.key === 'Delete' && event.target instanceof Element && event.target.closest('.pane-workspace')) return
  if (event.defaultPrevented || event.isComposing || event.keyCode === 229) return
  const target = event.target
  const value = combination(event)
  if (target instanceof HTMLInputElement && target.closest('.search-field') &&
      (value === 'Ctrl+F' || (value && value === shortcuts.value.search))) {
    event.preventDefault()
    if (!event.repeat) target.select()
    return
  }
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
  const command = value && commands.find((id) => shortcuts.value[id] === value)
  if (!command) return
  // Closed overlays can remain mounted during their leave animations.
  if (
    document.querySelector(':is([role=dialog],[role=menu],[role=listbox]):not([data-state=closed]):not([hidden])')
  )
    return
  const global = ['settings', 'devices', 'folder', 'search'].includes(command)
  if (!global && view.value !== 'files') return
  if (
    ['copy', 'cut', 'selectAll'].includes(command) &&
    window.getSelection()?.toString() &&
    !document.activeElement?.closest('[role=dialog][data-state=closed]')
  )
    return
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
      failure instanceof Error && failure.message ? failure.message : tr('actionFailedCheckTheFolderAnd'),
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
  void reloadAll(true)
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

const searches: Partial<Record<Side, AbortController>> = {}
const refreshAfterSearch = new Set<Side>()

function stopSearch(side: Side) {
  searches[side]?.abort()
  delete searches[side]
  refreshAfterSearch.delete(side)
  panes[side].searching = false
}

function emptyPaneLabel(pane: Pane) {
  if (pane.searching) return tr('searchingFiles')
  if (!pane.appliedQuery) return tr('thisFolderIsEmpty')
  return pane.indexing ? tr('buildingSearchIndex') : tr('noMatchingFiles')
}

function applyPage(side: Side, result: Page) {
  const pane = panes[side]
  pane.entries = result.entries
  pane.indexing = !!result.indexing
  pane.indexFailed = !!result.indexFailed
  pane.total = result.total
  if (result.directoryId !== undefined) pane.directoryId = result.directoryId
  const refreshed = result.entries.find((item) => item.id === pane.selected?.id)
  if (refreshed) pane.selected = refreshed
  else if (pane.selected && pane.page === 1) pane.selected = null
}

async function searchPane(side: Side, id: string, query: string, offset: number, restored?: TabLocation) {
  const pane = panes[side]
  const controller = new AbortController()
  searches[side] = controller
  pane.searching = true
  const revision = pane.revision
  const current = () => !controller.signal.aborted && revision === pane.revision && paneSpaceId(side) === id
  const args = { scope: 'active', workspaceId: id, directory: pane.directory, query }
  const options = { signal: controller.signal, timeoutMs: 30_000 }
  try {
    const result = across.value && !pane.folderScope
      ? await invoke<Page>('entries.searchSpaces', {
          scope: 'active',
          workspaceIds: spaces.value.filter((item) => item.available).map((item) => item.id),
          query, offset, limit: 100,
        }, options)
      : await invoke<Page>(pane.folderScope === 'direct' ? 'entries.listDirect' : 'entries.list', { ...args, offset, limit: 100 }, options)
    if (!current()) return
    applyPage(side, result)
    if (restored && !pane.selected) restoreSelection(pane, restored)
    if (pane.page > 1 && !result.entries.length) {
      pane.page = Math.max(1, Math.ceil(result.total / 100))
      await load(side)
    }
  } catch (failure) {
    if (current()) notify('error', failure instanceof Error && failure.message ? failure.message : tr('searchFailed'))
  } finally {
    if (searches[side] === controller) {
      const needsRefresh = refreshAfterSearch.has(side)
      stopSearch(side)
      if (needsRefresh) requestReload()
    }
  }
}

async function load(side: Side, restored?: TabLocation) {
  stopSearch(side)
  const pane = panes[side]
  const space = pane.space
  if (!space?.available) return
  const revision = ++pane.revision
  const query = pane.appliedQuery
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
      size: item.size,
      modifiedAt: item.modifiedAt,
      createdAt: item.createdAt,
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
  if (query) {
    void searchPane(side, space.id, query, offset, restored)
    return
  }
  const result = await operate<Page>('entries.list', {
    workspaceId: space.id, directory: pane.directory, query, offset, limit: 100,
  })
  if (revision !== pane.revision || space.id !== paneSpaceId(side)) return
  applyPage(side, result)
  if (pane.page > 1 && !result.entries.length) {
    pane.page = Math.max(1, Math.ceil(result.total / 100))
    await load(side)
  }
}

async function reloadAll(passive = false) {
  const sides = visibleSides.value.filter((side) => {
    if (!passive || !panes[side].searching) return true
    refreshAfterSearch.add(side)
    return false
  })
  const loads = await Promise.allSettled(sides.map((side) => load(side)))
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
      for (const id of [...tabIds[side]]) {
        if (!result.workspaces.some((space) => space.id === id)) await removeTab(side, id, true)
      }
      if (!previous || previous.id !== pane.space?.id) continue
      const current = result.workspaces.find((space) => space.id === previous.id)
      if (!current) continue
      pane.space = current
      if (previous.available === current.available && previous.path === current.path) continue
      stopSearch(side)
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

const tabSides = ['left', 'right'] as const
const tabIds = reactive<Record<Side, string[]>>({ left: [], right: [] })
type TabLocation = Pick<Pane, 'directory' | 'link' | 'page' | 'marked' | 'query' | 'appliedQuery' | 'folderScope'> & {
  selection?: string
}
const locations: Record<Side, Map<string, TabLocation>> = { left: new Map(), right: new Map() }
const tabDialog = ref(false)
const tabSide = ref<Side>('left')

function openTabDialog(side: Side) {
  focused.value = tabSide.value = side
  tabDialog.value = true
}

const registeredSpaces = computed(() => new Map(spaces.value.map((space) => [space.id, space])))

function tabSpaces(side: Side) {
  return tabIds[side].flatMap((id) => registeredSpaces.value.get(id) ?? [])
}

function saveTabs(side: Side) {
  try {
    localStorage.setItem('tagfile.tabs.v1.' + side, JSON.stringify({ ids: tabIds[side], active: paneSpaceId(side) }))
  } catch {
    /* Session only. */
  }
}

function restoreTabs(side: Side, fallback: string | null) {
  const known = new Set(spaces.value.map((space) => space.id))
  try {
    const saved = JSON.parse(localStorage.getItem('tagfile.tabs.v1.' + side) ?? 'null')
    if (Array.isArray(saved?.ids)) {
      const ids = [...new Set<string>(saved.ids)].filter((id) => known.has(id))
      tabIds[side] = ids
      return ids.find((id) => id === saved.active) ?? ids[0]
    }
    const legacy = localStorage.getItem('tagfile-workspace-' + side)
    if (legacy && known.has(legacy)) return legacy
  } catch {
    /* Use the current workspace when preferences are unavailable. */
  }
  return fallback
}

function restoreSelection(pane: Pane, saved: TabLocation) {
  pane.selected = pane.entries.find((item) => item.id === saved.selection) ?? null
  pane.marked = saved.marked.filter((id) => pane.entries.some((item) => item.id === id))
}

async function mountPane(side: Side, space: Space | null, directory?: string) {
  stopSearch(side)
  finishDrag()
  const pane = panes[side]
  if (pane.space && tabIds[side].includes(pane.space.id)) {
    const { directory, link, page, marked, query, appliedQuery, folderScope } = pane
    locations[side].set(pane.space.id, { directory, link, page, marked, query, appliedQuery, folderScope, selection: pane.selected?.id })
  }
  const saved = space && locations[side].get(space.id)
  Object.assign(pane, newPane(space, saved?.directory ?? directory), { revision: pane.revision + 1 })
  if (space && !tabIds[side].includes(space.id)) tabIds[side].push(space.id)
  saveTabs(side)
  if (!space) return
  locations[side].delete(space.id)
  if (saved) {
    pane.page = saved.page
    pane.folderScope = saved.folderScope
    pane.appliedQuery = saved.appliedQuery
    pane.link = saved.link
  }
  if (!space.available) return
  try {
    await load(side, saved || undefined)
  } catch (failure) {
    if (!pane.directory && !pane.link) throw failure
    pane.directory = ''
    pane.link = null
    pane.page = 1
    await load(side)
  }
  if (saved && pane.space?.id === space.id) {
    if (!pane.searching) restoreSelection(pane, saved)
    pane.query = saved.query
  }
}

async function openPane(side: Side, id: string, directory?: string) {
  const space = await operate<Space>('workspace.openPane', { workspaceId: id, side })
  await mountPane(side, space, directory)
}

async function removeTab(side: Side, id: string, forgotten = false) {
  const index = tabIds[side].indexOf(id)
  if (index < 0) return
  const activeTab = paneSpaceId(side) === id
  let replacement: Space | null = null
  if (activeTab) {
    const remaining = tabSpaces(side).filter((space) => space.id !== id)
    const next = remaining[index] ?? remaining.at(-1)
    if (next) replacement = await operate<Space>('workspace.openPane', { workspaceId: next.id, side })
    else if (!forgotten) await operate('workspace.closePane', { workspaceId: id, side })
  }
  tabIds[side].splice(index, 1)
  locations[side].delete(id)
  if (activeTab) await mountPane(side, replacement)
  else saveTabs(side)
}

async function initializePanes() {
  const result = await getSpaces()
  for (const side of tabSides) {
    const preferred = restoreTabs(side, result.panes?.[side] ?? result.active)
    if (preferred) await openPane(side, preferred, side === 'left' ? undefined : '')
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
    const first = !spaces.value.length
    await getSpaces()
    if (view.value !== 'files') changeView('files')
    await mountPane(side, space)
    if (first) await openPane(otherSide(side), space.id, '')
  })
}

async function switchSpace(id: string, side = focused.value) {
  if (busy.value) return
  focused.value = side
  if (detailsOpen.value && view.value === 'files') detailSide.value = side
  if (id === paneSpaceId(side)) return
  await run(async () => {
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
      notify('success', tr('workspaceReconnected'))
    }
  })
}

async function forgetWorkspace(id: string) {
  const space = spaces.value.find((item) => item.id === id)
  if (!space) return
  try {
    await confirmAction(
      tr('removeFromThisDeviceSWorkspace', { name: space.name }),
      tr('removeWorkspace'),
      tr('remove'),
    )
  } catch {
    return
  }
  await run(async () => {
    await operate('workspace.forget', { workspaceId: id })
    await getSpaces()
    for (const side of tabSides) await removeTab(side, id, true)
    if (clipboard.value?.workspaceId === id) clipboard.value = null
    notify('success', tr('workspaceRemovedFromThisDevice'))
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
    pane.appliedQuery = ''
    pane.folderScope = null
    pane.page = 1
    await load(side)
  })
}

async function goToPage(side: Side, page = 1, scope?: Pane['folderScope']) {
  await run(async () => {
    focused.value = side
    const pane = panes[side]
    pane.page = page
    const query = pane.query.trim()
    if (!query || query !== pane.appliedQuery || scope !== undefined) pane.folderScope = query ? scope ?? null : null
    pane.appliedQuery = query
    await load(side)
  })
}

async function searchTags(value: string, recursive?: boolean) {
  currentPane.value.query = value
  await goToPage(focused.value, 1, recursive === undefined ? null : recursive ? 'tree' : 'direct')
}

function toggleDual() {
  dual.value = !dual.value
  if (!dual.value) {
    stopSearch('right')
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
    if ((changes.tag || changes.tags) && results.some((result) => result.entry)) catalogRevision.value++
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
  if (type === 'bool') value = ['true', 'yes', '是', '1'].includes(fieldValue.value.trim().toLowerCase())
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
    if (action === 'copy') notify('success', tr('copyQueuedTrackProgressInTasks'))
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
      notify('success', tr('scanQueued'))
    })
  else if (command === 'forget') await forgetWorkspace(workspaceId.value)
}

async function purgeEntry(entry: Entry) {
  const owner = workspaceId.value
  try {
    await confirmAction(
      tr('permanentlyDeleteYouCannotRestoreIt', { name: entry.name }),
      tr('deletePermanently'),
      tr('deletePermanently'),
    )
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
      notify('success', tr('permanentlyDeleted'))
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
    notify('info', tr('chooseAFolderOrSelectFiles'))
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
        ? tr('selectedFiles', { count: selection.length })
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
  for (const side of tabSides) {
    const saved = locations[side].get(workspace)
    if (saved && (saved.directory === previous || saved.directory.startsWith(previous + '/'))) {
      saved.directory = replacement + (keepSuffix ? saved.directory.slice(previous.length) : '')
      if (!keepSuffix) locations[side].delete(workspace)
    }
    const pane = panes[side]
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
      entries.length === 1
        ? tr('moveToTheTrash', { name: entries[0].name })
        : tr('moveTheSelectedItemsToThe', { count: entries.length }),
      tr('deleteItem'),
      tr('moveToTrash'),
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
    if (removed.size) notify('success', tr('movedToTrash', { count: removed.size }))
    if (failures.length) notify('error', tr('couldNotDelete') + failures.join(tr('listSeparator')))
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
      tr('rightClickInsideTheDestinationFolder', {
        action: command === 'cut' ? tr('cut') : tr('copy'),
        count: entries.length,
      }),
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
          entry.name + (failure instanceof Error && failure.message ? tr('errorDetail', { detail: failure.message }) : ''),
        )
      }
    }
    if (transferred.size && (crossWorkspace || action === 'copy')) {
      notify(
        'success',
        tr('queuedTasksTrackProgressInTasks', {
          count: transferred.size,
          action: action === 'copy' ? tr('copy') : tr('move'),
        }),
      )
    }
    if (transferred.size && action === 'move' && !crossWorkspace) {
      for (const pane of Object.values(panes)) {
        if (pane.space?.id !== source) continue
        pane.marked = pane.marked.filter((id) => !transferred.has(id))
        if (pane.selected && transferred.has(pane.selected.id)) pane.selected = null
      }
      if (detailsOpen.value && !detail.value) detailsOpen.value = false
      notify('success', tr('movedItems', { count: transferred.size }))
      await reloadAll()
    }
    const issues = [...skipped, ...failures]
    if (issues.length)
      notify(
        'error',
        tr('failedForTheDestinationFolder', { action: action === 'copy' ? tr('copy') : tr('move') }) +
          issues.join(tr('listSeparator')),
      )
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
    ? tr('folder')
    : entry.kind === 'link'
      ? tr('externalLink')
      : (/\.([a-z0-9]{1,12})$/i.exec(entry.name)?.[1]?.toUpperCase() ?? tr('files'))
}

onMounted(async () => {
  try {
    if (['grid', '网格'].includes(localStorage.getItem('tagfile-layout') || '')) layout.value = 'grid'
    dual.value = localStorage.getItem('tagfile-dual') !== 'false'
    const sidebar = localStorage.getItem('tagfile-sidebar-collapsed')
    if (sidebar !== null) sidebarPreference.value = sidebar === 'true'
  } catch {
    /* Use the default desktop settings. */
  }
  window.addEventListener('keydown', onShortcut)
  narrowLayout.addEventListener('change', updateSidebar)
  await run(async () => {
    try {
      removeSubscription = await listen<{ workspaceId: string }>(
        'workspace.changed',
        { scope: 'active' },
        (payload) => {
          if (visibleSides.value.some((side) => paneSpaceId(side) === payload.workspaceId ||
              (across.value && panes[side].appliedQuery))) requestReload()
        },
      )
    } catch {
      /* Explicit refresh remains available. */
    }
    await initializePanes()
  })
  availabilityTimer = window.setInterval(() => {
    void refreshWorkspaceStatus().catch(() => {
      /* The workspace page offers an explicit refresh. */
    })
  }, 4000)
})
onUnmounted(() => {
  for (const side of tabSides) stopSearch(side)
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
        :aria-label="tr('searchFiles')"
        :placeholder="narrow ? tr('searchFiles') : (dual ? labels[focused] + ' · ' : '') + tr('searchFilesTagsOrFields')"
        :disabled="!!currentPane.link || !active.available"
        @keydown.enter.prevent="!$event.isComposing && goToPage(focused, 1, null)"
        @clear="goToPage(focused)"
      />
      <kbd v-if="!currentPane.query">{{ shortcuts.search }}</kbd>
    </div>
  </TitleBar>
  <div class="app-shell" :class="{ collapsed: sidebarCollapsed }">
    <aside class="app-sidebar">
      <nav id="main-navigation" :aria-label="tr('mainNavigation')">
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
            :title="tr('tagLibrary')"
            :aria-label="tr('tagLibrary')"
            @click="
              changeView('files');
              catalogOpen = true
            "
          >
            <CollectionTag />
            <span>{{ tr('tagLibrary') }}</span>
          </button>
        </template>
      </nav>
      <div v-if="!sidebarCollapsed" class="sidebar-places">
        <h3>
          {{ tr('workspaces') }}
          <Button
            size="icon-xs"
            variant="ghost"
            :aria-label="tr('openWorkspace')"
            @click="chooseFolder"
            :disabled="busy"
          >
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
          <small v-if="!space.available">{{ tr('offline') }}</small>
        </button>
        <template v-if="usedTags.length && !currentPane.link">
          <h3>{{ tr('tagsOnThisPage') }}</h3>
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
          :title="tr('trash')"
          :aria-label="tr('trash')"
        >
          <Delete />
          <span>{{ tr('trash') }}</span>
        </button>
        <button
          data-view="settings"
          :aria-current="view === 'settings' ? 'page' : undefined"
          :title="tr('settings')"
          :aria-label="tr('settings')"
          @click="changeView('settings')"
        >
          <Setting />
          <span>{{ tr('settings') }}</span>
        </button>
        <button
          class="sidebar-theme"
          :aria-label="dark ? tr('switchToLightMode') : tr('switchToDarkMode')"
          :title="dark ? tr('switchToLightMode') : tr('switchToDarkMode')"
          @click="setTheme(dark ? 'light' : 'dark')"
        >
          <component :is="dark ? Sunny : Moon" />
          <span>{{ dark ? tr('lightMode') : tr('darkMode') }}</span>
        </button>
      </div>
    </aside>
    <main class="app-main">
      <header class="app-header" v-if="view !== 'devices' && view !== 'settings'">
        <Button
          id="choose-folder"
          :aria-label="tr('openFolder')"
          :title="tr('openFolder') + ' ' + shortcuts.folder"
          :disabled="busy"
          variant="ghost"
          size="sm"
          @click="chooseFolder"
        >
          <FolderOpen />
          <span>{{ tr('openFolder') }}</span>
        </Button>
        <template v-if="view === 'files' && hasWorkspace">
          <Button
            variant="ghost"
            size="sm"
            :disabled="busy || !active?.available || !!currentPane.link"
            :title="tr('newFolder') + ' ' + shortcuts.create"
            :aria-label="tr('newFolder')"
            @click="planFileAction('create')"
          >
            <FolderAdd />
            <span>{{ tr('newFolder') }}</span>
          </Button>
          <DropdownMenu>
            <DropdownMenuTrigger as-child>
              <Button
                variant="ghost"
                size="sm"
                :aria-label="tr('addLink')"
                :disabled="busy || !active?.available || !!currentPane.link"
              >
                <Link />
                <span>{{ tr('addLink') }}</span>
                <ArrowDown />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start">
              <DropdownMenuItem @select="addLink('file')">
                <Document />
                {{ tr('linkFile') }}
              </DropdownMenuItem>
              <DropdownMenuItem @select="addLink('directory')">
                <Folder />
                {{ tr('linkFolder') }}
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
          <Button
            class="catalog-toggle"
            variant="ghost"
            size="sm"
            :title="tr('tagLibrary') + ' ' + shortcuts.catalog"
            :aria-label="tr('tagLibrary')"
            :disabled="!active?.available || !!currentPane.link"
            @click="catalogOpen = true"
          >
            <CollectionTag />
            <span>{{ tr('tagLibrary') }}</span>
          </Button>
          <Button
            variant="ghost"
            size="sm"
            :aria-label="tr('aiAnalysis')"
            :title="tr('aiAnalysis') + ' ' + shortcuts.analyze"
            :disabled="
              busy ||
              !!currentPane.link ||
              !active?.available ||
              chosen(focused).some((item) => !canAnalyze(item, focused))
            "
            @click="startAnalysis(focused)"
          >
            <MagicStick />
            <span>{{ tr('aiAnalysis') }}</span>
          </Button>
          <DropdownMenu>
            <DropdownMenuTrigger as-child>
              <Button
                size="icon-sm"
                variant="ghost"
                :aria-label="tr('moreWorkspaceActions')"
                :title="tr('moreWorkspaceActions')"
                :disabled="busy || !active?.available"
              >
                <MoreFilled />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start">
              <DropdownMenuItem @select="fileCommand('trash')">
                <Delete />
                {{ tr('trash') }}
              </DropdownMenuItem>
              <DropdownMenuItem @select="fileCommand('scan')">
                <Refresh />
                {{ tr('rescanWorkspace') }}
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem @select="fileCommand('forget')">{{ tr('removeFromList') }}</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
          <div class="ml-auto flex gap-2 items-center">
            <ColumnMenu v-if="layout === 'list'" :fields="columnFields" />
            <CheckField v-model="across">{{ tr('searchAllWorkspaces') }}</CheckField>
            <div class="segments" role="group" :aria-label="tr('viewAs')">
              <button
                v-for="item in ['list', 'grid'] as const"
                :key="item"
                :aria-label="item === 'list' ? tr('list') : tr('grid')"
                :title="item === 'list' ? tr('list') : tr('grid')"
                :aria-pressed="layout === item"
                @click="layout = item"
              >
                <component :is="item === 'list' ? List : Grid" />
              </button>
            </div>
            <Button
              class="dual-toggle"
              :title="tr('dualPane') + ' ' + shortcuts.dual"
              variant="ghost"
              size="sm"
              :aria-label="tr('dualPane')"
              :aria-pressed="dual"
              @click="toggleDual"
            >
              <Columns2 />
              <span>{{ tr('dualPane') }}</span>
            </Button>
          </div>
        </template>
        <Choice
          v-if="view !== 'files' && view !== 'workspaces'"
          class="workspace-picker"
          :aria-label="tr('workspaces')"
          :placeholder="tr('selectWorkspace')"
          :model-value="workspaceId"
          :disabled="busy || !spaces.length"
          menu-class="workspace-options"
          @update:model-value="switchSpace($event)"
        >
          <SelectItem v-for="space in spaces" :key="space.id" :value="space.id">
            {{ space.name }}{{ space.available ? '' : tr('offlineSuffix') }}
          </SelectItem>
        </Choice>
      </header>
      <ResizablePanelGroup v-show="view === 'files'" direction="vertical" class="file-layout">
        <ResizablePanel :min-size="30" :order="1">
          <section class="file-view" :aria-label="tr('browseFiles')" :aria-busy="busy">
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
                      <WorkspaceTabs
                        :spaces="tabSpaces(side)"
                        :active="paneSpaceId(side)"
                        :label="dual ? (side === 'left' ? tr('leftWorkspace') : tr('rightWorkspace')) : tr('workspaces')"
                        :busy="busy"
                        @select="switchSpace($event, side)"
                        @close="(id) => run(() => removeTab(side, id))"
                        @add="openTabDialog(side)"
                      />
                      <EmptyState
                        v-if="!panes[side].space?.available"
                        class="pane-empty"
                        :description="panes[side].space ? tr('workspaceOffline') : tr('selectAWorkspaceToBrowse')"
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
                            {{ tr('refreshStatus') }}
                          </Button>
                          <Button
                            type="button"
                            size="sm"
                            variant="default"
                            :disabled="busy"
                            @click="locateWorkspace(paneSpaceId(side))"
                          >
                            <Folder />
                            {{ tr('locateFolder') }}
                          </Button>
                        </div>
                        <Button v-else variant="outline" :disabled="busy" @click="openTabDialog(side)">
                          <Folder /> {{ tr('newWorkspaceTab') }}
                        </Button>
                      </EmptyState>
                      <template v-else>
                        <div class="pane-heading">
                          <div class="pane-breadcrumb">
                            <span v-if="!panes[side].directory && !panes[side].link" class="gap-1.5 text-xs text-muted-foreground whitespace-nowrap">
                              <Folder class="size-3.5" /> {{ tr('workspaceRoot') }}
                            </span>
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
                            :aria-label="tr('upOneLevel')"
                            :title="tr('upOneLevel')"
                            :disabled="busy || (!panes[side].directory && !panes[side].link)"
                            @click="goUp(side)"
                          >
                            <ArrowLeft />
                          </Button>
                        </div>
                        <Notice
                          v-if="panes[side].link?.offline"
                          tone="info"
                          :title="tr('sourceUnavailableShowingALocallySaved')"
                        />
                        <div class="pane-controls">
                          <span v-if="panes[side].searching" role="status" class="text-xs text-muted-foreground">
                            {{ tr('searchingFiles') }}
                          </span>
                          <Button
                            v-if="panes[side].appliedQuery"
                            :aria-label="tr('clearFilters')"
                            class="max-w-36"
                            variant="secondary"
                            size="xs"
                            :title="tr('clearFilters')"
                            @click="
                              panes[side].query = '';
                              goToPage(side)
                            "
                          >
                            <span class="truncate">{{ panes[side].folderScope === 'direct' ? tr('folderOnly') + ' · ' : '' }}{{ panes[side].appliedQuery }}</span>
                            <Close />
                          </Button>
                          <Button
                            type="button"
                            size="icon-sm"
                            variant="ghost"
                            :aria-label="tr('refresh')"
                            :title="tr('refresh') + ' ' + shortcuts.refresh"
                            :disabled="busy"
                            @click="goToPage(side, panes[side].page)"
                          >
                            <Refresh />
                          </Button>
                          <Button
                            type="button"
                            size="icon-sm"
                            variant="ghost"
                            :aria-label="tr('itemDetails')"
                            :title="tr('itemDetails')"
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
                            :aria-label="tr('copyToOtherPane')"
                            :title="tr('copyToOtherPane')"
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
                            :description="
                              emptyPaneLabel(panes[side])
                            "
                          />
                          <EntryCollection
                            v-else
                            :entries="panes[side].entries"
                            :grid="layout === 'grid'"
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
                                    :aria-label="tr('select') + ' ' + row.name"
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
                                    :kind="row.directory ? 'directory' : row.kind"
                                    :workspace="paneSpaceId(side)"
                                    :entry-id="row.id"
                                    :revision="row.modifiedAt ?? row.revision"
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
                                      {{ row.workspaceName || tr('contentNotDownloaded') }}
                                    </small>
                                  </span>
                                </button>
                                <template v-for="id in layout === 'list' ? columns : (['tags'] as const)" :key="id">
                                  <div v-if="id === 'tags'" class="file-tags" data-column="tags">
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
                                  <span
                                    v-else
                                    class="entry-type"
                                    :data-column="id"
                                    :title="columnText(row, id, entryKind(row))"
                                  >
                                    {{ columnText(row, id, entryKind(row)) }}
                                  </span>
                                </template>
                              </div>
                            </template>
                          </EntryCollection>
                        </div>
                        <div class="pane-footer">
                          <span class="text-primary" v-if="panes[side].marked.length">
                            {{ tr('selectedItems', { count: panes[side].marked.length }) }}
                          </span>
                          <span v-if="panes[side].indexing || panes[side].indexFailed" role="status" class="truncate text-xs text-muted-foreground">
                            {{ panes[side].indexing ? tr('buildingSearchIndex') : tr('indexFailed') }}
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
              :description="active ? tr('workspaceUnavailable') : tr('chooseAFolderToUseAs')"
            >
              <Button :disabled="busy" @click="chooseFolder">
                <FolderOpen />
                {{ tr('openLocalFolder') }}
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
            :aria-label="tr('itemDetails')"
            @pointerdown="focused = detailSide"
            @focusin="focused = detailSide"
          >
            <div class="entry-panel-heading">
              <strong>{{ tr('itemDetails') }}</strong>
              <Button
                type="button"
                size="icon-sm"
                variant="ghost"
                :aria-label="tr('closeBottomPanel')"
                :title="tr('closeBottomPanel')"
                @click="detailsOpen = false"
              >
                <Close />
              </Button>
            </div>
            <EmptyState v-if="!detail" :description="tr('selectAFileToViewDetails')" />
            <div v-else class="details" :class="{ 'details-readonly': detail.externalPath !== undefined }">
              <div class="detail-preview" :key="paneSpaceId(detailSide) + detail.id">
                <div class="flex items-center flex-wrap gap-2 detail-header">
                  <span class="glyph"><component :is="entryIcon(detail)" /></span>
                  <span class="min-w-0 flex-1 truncate font-medium" :title="detail.name">{{ detail.name }}</span>
                  <Badge variant="secondary" data-tone="info">{{ entryKind(detail) }}</Badge>
                  <span v-if="!detail.directory && detail.size != null" class="text-xs text-muted-foreground">
                    {{ columnText(detail, 'size', entryKind(detail)) }}
                  </span>
                </div>
                <Notice
                  v-if="detail.contentState === 'notDownloaded'"
                  :title="tr('onlyMetadataIsAvailableDownloadThe')"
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
                <dl class="detail-info">
                  <div class="col-span-full">
                    <dt>{{ tr('entryPath') }}</dt>
                    <dd>{{ detail.path }}</dd>
                  </div>
                  <div v-if="detail.modifiedAt">
                    <dt>{{ tr('modified') }}</dt>
                    <dd>{{ columnText(detail, 'modifiedAt', entryKind(detail)) }}</dd>
                  </div>
                  <div v-if="detail.createdAt">
                    <dt>{{ tr('created') }}</dt>
                    <dd>{{ columnText(detail, 'createdAt', entryKind(detail)) }}</dd>
                  </div>
                  <div v-if="detail.description" class="col-span-full">
                    <dt>{{ tr('description') }}</dt>
                    <dd>{{ detail.description }}</dd>
                  </div>
                </dl>
                <div class="flex flex-wrap items-center gap-1">
                  <Button
                    type="button"
                    size="sm"
                    variant="default"
                    v-if="detail.contentState !== 'notDownloaded'"
                    :disabled="busy || !!panes[detailSide].link?.offline"
                    @click="openEntry(detailSide, detail)"
                  >
                    {{ tr('open') }}
                  </Button>
                  <template v-if="detail.externalPath === undefined">
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      :disabled="busy"
                      @click="planFileAction('rename')"
                    >
                      {{ tr('rename') }}
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      :disabled="busy"
                      @click="planFileAction('copy')"
                    >
                      {{ tr('copy') }}
                    </Button>
                    <Button
                      class="text-destructive"
                      type="button"
                      size="sm"
                      variant="ghost"
                      :disabled="busy || !copyable(detail)"
                      @click="recycleEntries(detailSide, [detail])"
                    >
                      {{ tr('moveToTrash') }}
                    </Button>
                    <template v-if="detail.kind === 'link'">
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        :disabled="busy"
                        @click="addLink('file', true)"
                      >
                        {{ tr('bindFile') }}
                      </Button>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        :disabled="busy"
                        @click="addLink('directory', true)"
                      >
                        {{ tr('bindFolder') }}
                      </Button>
                    </template>
                  </template>
                </div>
              </div>
              <div v-if="detail.externalPath === undefined" class="detail-metadata" :key="detailSide + detail.id">
                <SectionPanel :heading="tr('tags')">
                  <div v-if="detail.tags.length" class="flex items-center flex-wrap gap-2 detail-tags">
                    <Badge
                      variant="secondary"
                      v-for="value in detail.tags"
                      :key="value"
                      draggable="true"
                      @dragstart="$event.dataTransfer?.setData(tagMime, value)"
                    >
                      {{ value }}
                      <button
                        :aria-label="tr('removeTag') + ' ' + value"
                        @click="bulk({ tag: value, remove: true })"
                      >
                        <Close class="size-3" />
                      </button>
                    </Badge>
                  </div>
                  <form class="detail-tag-form" @submit.prevent="addTag">
                    <Input
                      v-model="tag"
                      :aria-label="tr('newTags')"
                      :placeholder="tr('enterTagsSeparatedByCommas')"
                    />
                    <Button type="submit" size="sm" variant="outline" :disabled="busy || !tag.trim()">
                      {{ tr('add') }}
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      v-if="detail.tags.length"
                      :disabled="busy"
                      @click="bulk({ clear: true })"
                    >
                      {{ tr('clear') }}
                    </Button>
                  </form>
                </SectionPanel>
                <SectionPanel :heading="tr('customFields')">
                  <dl class="facts" v-if="Object.keys(detail.fields).length">
                    <div v-for="(value, name) in detail.fields" :key="name">
                      <dt>{{ String(name) }}</dt>
                      <dd>{{ value }}</dd>
                    </div>
                  </dl>
                  <form class="entry-field-form" @submit.prevent="saveField">
                    <div class="entry-field-inputs">
                      <div class="field">
                        <span class="field-label">{{ tr('fieldName') }}</span>
                        <div class="field-control">
                          <Input
                            v-model="fieldName"
                            list="defined-fields"
                            :aria-label="tr('fieldName')"
                            :placeholder="tr('selectOrEnter')"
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
                        <span class="field-label">{{ tr('fieldValue') }}</span>
                        <div class="field-control">
                          <Input
                            v-model="fieldValue"
                            :aria-label="tr('fieldValue')"
                            :placeholder="tr('enterAValue')"
                          />
                        </div>
                      </div>
                    </div>
                    <div class="flex items-center flex-wrap gap-2 field-buttons">
                      <Button type="submit" size="sm" variant="outline" :disabled="busy || !fieldName">
                        {{ tr('saveField') }}
                      </Button>
                      <Button
                        class="text-primary"
                        type="button"
                        size="sm"
                        variant="secondary"
                        :disabled="busy"
                        @click="bulk({ field: '状态', value: '完成' })"
                      >
                        {{ tr('markComplete') }}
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
                        {{ tr('undoLastChange') }}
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
              </div>
            </div>
          </section>
        </ResizablePanel>
      </ResizablePanelGroup>
      <footer v-if="view === 'files' && active" class="statusbar">
        <HardDrive class="size-3.5" />
        <span id="active-folder" class="truncate" :title="active.path">{{ active.path }}</span>
        <span class="ml-auto shrink-0">
          {{ dual ? labels[focused] + ' · ' : '' }}{{ active.available ? tr('online') : tr('offline') }}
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
        <EmptyState v-else :description="tr('openAWorkspaceToViewBackground')" />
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
      <DropdownMenuContent
        class="file-context-menu"
        align="start"
        :aria-label="tr('fileActions')"
        @close-auto-focus.prevent
      >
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
          {{ tr('open') }}
        </DropdownMenuItem>
        <template v-if="context?.entry && context.entry.externalPath === undefined">
          <DropdownMenuItem data-file-command="details" @select="contextCommand('details')">
            <View />
            {{ tr('viewDetails') }}
            <DropdownMenuShortcut>{{ shortcuts.details }}</DropdownMenuShortcut>
          </DropdownMenuItem>
          <DropdownMenuItem
            data-file-command="analyze"
            :disabled="contextEntries.some((item) => !canAnalyze(item, context?.side)) || !contextEntries.length"
            @select="contextCommand('analyze')"
          >
            <MagicStick />
            {{ tr('aiAnalysis') }}
            <DropdownMenuShortcut>{{ shortcuts.analyze }}</DropdownMenuShortcut>
          </DropdownMenuItem>
          <DropdownMenuItem
            data-file-command="cut"
            :disabled="!contextEntries.length || !contextEntries.every((item) => copyable(item, context?.side))"
            @select="contextCommand('cut')"
          >
            <Scissor />
            {{ tr('cut') }}
            <DropdownMenuShortcut>{{ shortcuts.cut }}</DropdownMenuShortcut>
          </DropdownMenuItem>
          <DropdownMenuItem
            data-file-command="copy"
            :disabled="!contextEntries.length || !contextEntries.every((item) => copyable(item, context?.side))"
            @select="contextCommand('copy')"
          >
            <CopyDocument />
            {{ tr('copy') }}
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
          {{ tr('paste') }}
          <DropdownMenuShortcut>{{ shortcuts.paste }}</DropdownMenuShortcut>
        </DropdownMenuItem>
        <template v-if="context?.entry && context.entry.externalPath === undefined">
          <DropdownMenuItem
            data-file-command="rename"
            :disabled="contextEntries.length !== 1 || !copyable(context.entry, context.side)"
            @select="contextCommand('rename')"
          >
            <Edit />
            {{ tr('rename') }}
            <DropdownMenuShortcut>{{ shortcuts.rename }}</DropdownMenuShortcut>
          </DropdownMenuItem>
          <DropdownMenuItem
            data-file-command="move"
            :disabled="contextEntries.length !== 1 || !copyable(context.entry, context.side)"
            @select="contextCommand('move')"
          >
            <Folder />
            {{ tr('moveToFolder') }}
          </DropdownMenuItem>
          <DropdownMenuItem
            data-file-command="recycle"
            :disabled="!contextEntries.length || !contextEntries.every((item) => copyable(item, context?.side))"
            @select="contextCommand('recycle')"
          >
            <Delete />
            {{ tr('delete') }}
            <DropdownMenuShortcut>{{ shortcuts.recycle }}</DropdownMenuShortcut>
          </DropdownMenuItem>
        </template>
      </DropdownMenuContent>
    </DropdownMenu>
    <aside v-if="catalogOpen" class="catalog-dock" @keydown.esc="catalogOpen = false">
      <div class="flex items-center justify-between pb-3">
        <h2 class="flex gap-2 items-center">
          <CollectionTag class="size-4 text-primary" />
          {{ tr('tagLibrary') }}
        </h2>
        <Button variant="ghost" size="icon-sm" :aria-label="tr('closeTagLibrary')" @click="catalogOpen = false">
          <Close />
        </Button>
      </div>
      <CatalogPanel
        v-if="active?.available"
        :key="active.id"
        :workspace-id="active.id"
        :directory="currentPane.directory"
        :used-tags="usedTags"
        :linked="!!currentPane.link"
        :folder-scope="currentPane.folderScope"
        :filter="currentPane.folderScope ? currentPane.appliedQuery : ''"
        :revision="catalogRevision"
        @query="searchTags"
        @tag="(value) => bulk({ tag: value })"
        @fields="(value) => (fields = value)"
        @changed="run(reloadAll)"
      />
    </aside>
    <Toaster position="bottom-right" :theme="dark ? 'dark' : 'light'" close-button />
    <Modal v-model="tabDialog" :title="tr('newWorkspaceTab')" width="min(92vw, 460px)">
      <div class="grid max-h-[48vh] gap-1 overflow-y-auto">
        <Button
          v-for="space in spaces"
          :key="space.id"
          :data-open-workspace="space.id"
          variant="ghost"
          class="h-auto min-w-0 justify-start gap-3 py-2 text-left"
          :title="space.path"
          @click="
            tabDialog = false;
            switchSpace(space.id, tabSide)
          "
        >
          <HardDrive />
          <span class="grid min-w-0 gap-0.5">
            <span class="truncate">{{ space.name }}{{ space.available ? '' : tr('offlineSuffix') }}</span>
            <span class="truncate text-xs font-normal text-muted-foreground">{{ space.path }}</span>
          </span>
          <Badge v-if="tabIds[tabSide].includes(space.id)" variant="secondary" class="ml-auto">{{ tr('tabOpen') }}</Badge>
        </Button>
      </div>
      <Button
        variant="outline"
        @click="
          tabDialog = false;
          focused = tabSide;
          chooseFolder()
        "
      >
        <Folder /> {{ tr('openLocalFolder') }}
      </Button>
    </Modal>
    <ConfirmDialog />
    <Modal v-model="analysisOpen" :title="tr('aiAnalysis')" width="min(92vw, 760px)">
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
          <span class="field-label">{{ tr('newName') }}</span>
          <div class="field-control">
            <Input v-model="destination" :aria-label="tr('newName')" />
          </div>
        </div>
        <div class="field" v-else-if="fileAction === 'move'">
          <span class="field-label">{{ tr('destinationFolder') }}</span>
          <div class="field-control">
            <Input
              v-model="destination"
              :aria-label="tr('destinationFolder')"
              :placeholder="tr('leaveBlankForTheWorkspaceRoot')"
            />
          </div>
        </div>
        <div class="field" v-else>
          <span class="field-label">{{ tr('destinationInWorkspace') }}</span>
          <div class="field-control">
            <Input v-model="destination" :aria-label="tr('destinationInWorkspace')" />
          </div>
        </div>
        <div class="flex items-center flex-wrap gap-2">
          <Button type="submit" size="sm" variant="default" :disabled="busy || !validDestination">
            {{ tr('confirm') }}
          </Button>
          <Button type="button" size="sm" variant="outline" @click="operationOpen = false">
            {{ tr('cancel') }}
          </Button>
        </div>
      </form>
    </Modal>
    <Modal v-model="trashOpen" :title="tr('trash')" width="min(92vw, 680px)">
      <EmptyState v-if="!trash.length" :description="tr('trashIsEmpty')" />
      <ul v-else class="divide-y max-h-96 overflow-auto">
        <li v-for="row in trash" :key="row.id" class="flex gap-3 items-center py-2">
          <span class="truncate mr-auto" :title="row.path">{{ row.path }}</span>
          <Button variant="ghost" :disabled="busy" @click="manage('restore', '', row)">{{ tr('restore') }}</Button>
          <Button variant="ghost" class="text-destructive" :disabled="busy" @click="purgeEntry(row)">
            {{ tr('deletePermanently') }}
          </Button>
        </li>
      </ul>
    </Modal>
  </div>
</template>
