<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, shallowRef } from 'vue'
import { ArrowDown, ArrowLeft, CollectionTag, CopyDocument, Document, Folder, FolderAdd, Grid,
  Link, List, Moon, MoreFilled, Refresh, Search, Sunny, View } from '@element-plus/icons-vue'
import { bridge } from './bridge'
import CatalogPanel, { type Field } from './CatalogPanel.vue'
import JobPanel from './JobPanel.vue'
import AiPanel from './AiPanel.vue'
import DevicePanel from './DevicePanel.vue'
import ExternalLinkPanel from './ExternalLinkPanel.vue'

interface Space { id: string; name: string; path: string; directory: string; available: boolean }
interface Entry {
  id: string; name: string; path: string; directory: boolean; revision: number; tags: string[]
  fields: Record<string, unknown>; kind: string; targetKind?: string | null; contentState?: string
  workspaceId?: string; workspaceName?: string
}
interface Page { entries: Entry[]; total: number; directoryId?: string }
interface Pane {
  directory: string; directoryId: string; entries: Entry[]; query: string; appliedQuery: string
  page: number; total: number; marked: string[]; selected: Entry | null; revision: number
}
type Side = 'left' | 'right'
type ViewName = 'files' | 'devices' | 'ai' | 'jobs'
type FileAction = 'create' | 'move' | 'copy'
interface CopyDrag { token: string; source: Side; workspaceId: string; entries: Entry[] }

const fileMime = 'application/x-tagfile-file-copy'
const tagMime = 'application/x-tagfile-tag'
const labels = { left: '左栏', right: '右栏' }
const views = { files: '文件', devices: '设备同步', ai: 'AI 助手', jobs: '后台任务' }
const fileActionLabels = { create: '新建文件夹', move: '重命名或移动', copy: '复制' }

function newPane(directory = ''): Pane {
  return { directory, directoryId: '', entries: [], query: '', appliedQuery: '', page: 1, total: 0,
    marked: [], selected: null, revision: 0 }
}

const panes = reactive({ left: newPane(), right: newPane() })
const focused = ref<Side>('left')
const dual = ref(true)
const visibleSides = computed<Side[]>(() => dual.value ? ['left', 'right'] : ['left'])
const currentPane = computed(() => panes[focused.value])
const spaces = ref<Space[]>([])
const active = ref<Space | null>(null)
const view = ref<ViewName>('files')
const visited = ref(new Set<ViewName>())
const layout = ref('列表')
const across = ref(false)
const dark = ref(false)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const drag = shallowRef<CopyDrag | null>(null)
const dropSide = ref<Side | null>(null)
const detailsOpen = ref(false)
const detailSide = ref<Side>('left')
const detail = computed(() => panes[detailSide.value].selected)
const preview = ref('')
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
const usedTags = computed(() => [...new Set(currentPane.value.entries.flatMap(item => item.tags))])
const workspaceId = computed(() => active.value?.id ?? '')
let removeSubscription: (() => Promise<void>) | undefined
let reloadPending = false
let refreshing = false

function changeView(target: string) {
  if (!(target in views)) return
  view.value = target as ViewName
  visited.value.add(view.value)
  detailsOpen.value = false
  catalogOpen.value = false
}

function setTheme(isDark: boolean) {
  dark.value = isDark
  document.documentElement.classList.toggle('dark', isDark)
  try { localStorage.setItem('tagfile-theme', isDark ? 'dark' : 'light') } catch { /* Session preference. */ }
}

function onShortcut(event: KeyboardEvent) {
  if (!event.ctrlKey || event.key.toLowerCase() !== 'f' || !active.value?.available) return
  event.preventDefault()
  changeView('files')
  void nextTick(() => document.getElementById('file-search-' + focused.value)?.focus())
}

async function run(work: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try { await work() }
  catch (failure) { error.value = failure instanceof Error && failure.message
    ? failure.message : '操作未完成。请检查文件夹后重试。' }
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
  return bridge.invoke<T>(command, { scope: 'active', workspaceId: workspaceId.value, ...args }, { timeoutMs: 180_000 })
}

async function load(side: Side) {
  const space = active.value
  if (!space?.available) return
  const pane = panes[side]
  const revision = ++pane.revision
  const query = pane.query.trim()
  const offset = (pane.page - 1) * 100
  const result = across.value && query
    ? await bridge.invoke<Page>('entries.searchSpaces', {
        scope: 'active', workspaceIds: spaces.value.filter(item => item.available).map(item => item.id),
        query, offset, limit: 100,
      }, { timeoutMs: 30_000 })
    : await operate<Page>('entries.list', { directory: pane.directory, query, offset, limit: 100 })
  if (revision !== pane.revision || space.id !== workspaceId.value) return
  pane.appliedQuery = query
  pane.entries = result.entries
  pane.total = result.total
  if (result.directoryId !== undefined) pane.directoryId = result.directoryId
  const refreshed = result.entries.find(item => item.id === pane.selected?.id)
  if (refreshed) pane.selected = refreshed
  if (pane.page > 1 && !result.entries.length) {
    pane.page = Math.max(1, Math.ceil(result.total / 100))
    await load(side)
  }
}

async function reloadAll() {
  const id = workspaceId.value
  const side = focused.value
  if (dual.value) await load(otherSide(side))
  if (workspaceId.value === id) await load(dual.value ? side : 'left')
}

async function getSpaces() {
  const result = await bridge.invoke<{ workspaces: Space[]; active: string | null }>('workspace.list', { scope: 'active' })
  spaces.value = result.workspaces
  return result.workspaces.find(space => space.id === result.active) ?? null
}

async function show(space: Space | null) {
  finishDrag()
  active.value = space
  Object.assign(panes.left, { ...newPane(space?.directory), revision: panes.left.revision + 1 })
  Object.assign(panes.right, { ...newPane(), revision: panes.right.revision + 1 })
  focused.value = 'left'
  across.value = false
  detailsOpen.value = catalogOpen.value = trashOpen.value = operationOpen.value = false
  fields.value = []
  lastEdit.value = null
  if (!space?.available) return
  try { await reloadAll() }
  catch (failure) {
    if (!panes.left.directory) throw failure
    panes.left.directory = ''
    await reloadAll()
  }
  fields.value = (await operate<{ fields: Field[] }>('catalog.read', { directory: '' })).fields
}

async function chooseFolder() {
  await run(async () => {
    const space = await bridge.invoke<Space | null>('workspace.choose', { action: 'open' }, { timeoutMs: 180_000 })
    if (!space) return
    await getSpaces()
    changeView('files')
    await show(space)
  })
}

async function switchSpace(id: string) {
  if (id === workspaceId.value) return
  await run(async () => show(await operate<Space>('workspace.activate', { workspaceId: id })))
}

async function forget() {
  await run(async () => {
    await operate('workspace.forget')
    await show(await getSpaces())
  })
}

async function navigate(side: Side, path: string) {
  await run(async () => {
    focused.value = side
    const pane = panes[side]
    pane.directory = path
    pane.directoryId = ''
    pane.selected = null
    pane.marked = []
    pane.query = ''
    pane.page = 1
    if (side === detailSide.value) detailsOpen.value = false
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
  if (dual.value && active.value?.available) void run(reloadAll)
}

function inWorkspace(entry: Entry) {
  return !entry.workspaceId || entry.workspaceId === workspaceId.value
}

async function selectEntry(side: Side, entry: Entry) {
  if (!inWorkspace(entry)) {
    await switchSpace(entry.workspaceId!)
    if (!inWorkspace(entry)) return
  }
  focused.value = side
  panes[side].selected = entry
  if (detailsOpen.value) void inspect(side)
}

async function openEntry(side: Side, entry: Entry) {
  await selectEntry(side, entry)
  if (!inWorkspace(entry)) return
  if (entry.directory) await navigate(side, entry.path)
  else if (entry.contentState !== 'notDownloaded') await run(async () => { await operate('entries.open', { entryId: entry.id }) })
}

async function inspect(side: Side) {
  const entry = panes[side].selected
  if (!entry || !inWorkspace(entry)) return
  detailSide.value = side
  focused.value = side
  preview.value = ''
  detailsOpen.value = true
  if (!entry.directory && entry.contentState !== 'notDownloaded') {
    try {
      const result = await operate<{ text: string | null }>('entries.preview', { entryId: entry.id })
      if (detail.value?.id === entry.id && detailsOpen.value) preview.value = result.text ?? ''
    } catch { /* Details remain available without a text preview. */ }
  }
}

function markEntry(side: Side, entry: Entry, marked: boolean) {
  if (!inWorkspace(entry)) return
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
  if (!items.length || items.some(item => !inWorkspace(item))) return
  await run(async () => {
    const results = await operate<{ id: string; entry?: Entry; operationId: string; error?: string }[]>('entries.bulk', {
      items: items.map(item => ({ id: item.id, revision: item.revision })), changes, operationId: crypto.randomUUID(),
    })
    const updated = results.find(result => result.id === panes[pane].selected?.id)
    if (updated?.entry) {
      panes[pane].selected = updated.entry
      lastEdit.value = { entryId: updated.id, operationId: updated.operationId }
    }
    error.value = results.flatMap(result => result.error ? [result.error] : []).join(' · ')
    await reloadAll()
  })
}

async function addTag() {
  const values = tag.value.split(/[,，]/).map(value => value.trim()).filter(Boolean)
  if (!values.length) return
  await bulk({ tags: values })
  if (!error.value) tag.value = ''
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
    if (action === 'copy') notice.value = '已提交复制任务，可在后台任务查看进度。'
    else {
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
  destination.value = action === 'create'
    ? currentPane.value.directory && currentPane.value.directory + '/'
    : operationEntry.value?.path ?? ''
  detailsOpen.value = false
  operationOpen.value = true
}

async function addLink(kind: string, rebind = false) {
  await run(async () => {
    await operate('links.choose', { kind, entryId: rebind ? detail.value?.id : '', directory: currentPane.value.directory,
      operationId: crypto.randomUUID() })
    await reloadAll()
  })
}

async function fileCommand(command: string) {
  if (command === 'trash') await run(async () => { trash.value = await operate<Entry[]>('entries.trash'); trashOpen.value = true })
  else if (command === 'scan') await run(async () => { await operate('entries.scan'); notice.value = '已提交扫描任务。' })
  else if (command === 'forget') await forget()
}

function otherSide(side: Side): Side { return side === 'left' ? 'right' : 'left' }

function copyable(entry: Entry) {
  return inWorkspace(entry) && entry.contentState !== 'notDownloaded'
}

function startDrag(event: DragEvent, source: Side, entry: Entry) {
  if (!dual.value || busy.value || !event.dataTransfer || !copyable(entry)) {
    event.preventDefault()
    return
  }
  const entries = chosen(source, entry).filter(copyable)
  const token = crypto.randomUUID()
  drag.value = { source, entries, token, workspaceId: workspaceId.value }
  event.dataTransfer.effectAllowed = 'copy'
  event.dataTransfer.setData(fileMime, token)
}

function finishDrag() { drag.value = null; dropSide.value = null }

function allowDrop(event: DragEvent, side: Side, entry?: Entry) {
  const types = event.dataTransfer?.types
  if (entry?.directory && !inWorkspace(entry)) {
    event.stopPropagation()
    return
  }
  if (entry && types?.includes(tagMime) && inWorkspace(entry)) {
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

async function copyTo(entries: Entry[], destinationDirectory: string) {
  if (!entries.length) return
  await run(async () => {
    const skipped: string[] = []
    let queued = 0
    for (const entry of entries.filter(copyable)) {
      const path = destinationDirectory ? destinationDirectory + '/' + entry.name : entry.name
      if (path === entry.path || (entry.directory && path.startsWith(entry.path + '/'))) {
        skipped.push(entry.name)
        continue
      }
      try {
        await operate('entries.action', { action: 'copy', entryId: entry.id, path, operationId: crypto.randomUUID() })
        queued += 1
      } catch { skipped.push(entry.name) }
    }
    if (queued) notice.value = `已提交 ${queued} 个复制任务，可在后台任务查看进度。`
    if (skipped.length) error.value = '无法复制到当前位置：' + skipped.join('、')
  })
}

async function handleDrop(event: DragEvent, side: Side, entry?: Entry) {
  if (entry?.directory && !inWorkspace(entry)) {
    event.stopPropagation()
    return
  }
  const value = event.dataTransfer?.getData(tagMime)
  if (entry && value && inWorkspace(entry)) {
    event.preventDefault()
    event.stopPropagation()
    focused.value = side
    await bulk({ tag: value }, entry)
    return
  }
  const payload = drag.value
  if (!dual.value || !payload || payload.source === side || payload.workspaceId !== workspaceId.value ||
      event.dataTransfer?.getData(fileMime) !== payload.token) return
  event.preventDefault()
  event.stopPropagation()
  finishDrag()
  focused.value = side
  await copyTo(payload.entries, entry?.directory && inWorkspace(entry) ? entry.path : panes[side].directory)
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
    setTheme(localStorage.getItem('tagfile-theme') === 'dark')
    dual.value = localStorage.getItem('tagfile-dual') !== 'false'
  } catch { /* Use the default desktop settings. */ }
  window.addEventListener('keydown', onShortcut)
  await run(async () => show(await getSpaces()))
  try {
    removeSubscription = await bridge.listen('workspace.changed', { scope: 'active' }, payload => {
      if ((payload as { workspaceId?: string }).workspaceId === workspaceId.value) requestReload()
    })
  } catch { /* Explicit refresh remains available. */ }
})
onUnmounted(() => {
  window.removeEventListener('keydown', onShortcut)
  void removeSubscription?.()
})
</script>

<template>
  <el-container class="app-shell" direction="vertical">
    <el-header class="app-header" height="auto">
      <el-space wrap>
        <el-text size="large" class="wordmark">Tagfile</el-text>
        <el-select class="workspace-picker" aria-label="工作空间" placeholder="选择工作空间"
                   :model-value="workspaceId || undefined" :disabled="busy || !spaces.length"
                   popper-class="workspace-options" @change="switchSpace(String($event))">
          <el-option v-for="space in spaces" :key="space.id" :label="space.name" :value="space.id" :disabled="!space.available" />
        </el-select>
        <el-button id="choose-folder" :icon="FolderAdd" :disabled="busy" @click="chooseFolder">打开文件夹</el-button>
      </el-space>
      <el-menu mode="horizontal" :default-active="view" :ellipsis="false" @select="changeView">
        <el-menu-item v-for="(label, item) in views" :key="item" :index="item" :data-view="item">{{ label }}</el-menu-item>
      </el-menu>
      <el-button circle text :icon="dark ? Sunny : Moon" :aria-label="dark ? '切换为浅色外观' : '切换为深色外观'"
                 @click="setTheme(!dark)" />
    </el-header>

    <el-main class="app-main">
      <el-alert v-if="error" :title="error" type="error" show-icon @close="error = ''" />
      <el-alert v-if="notice" :title="notice" type="success" show-icon @close="notice = ''" />

      <section v-show="view === 'files'" class="file-view" aria-label="文件浏览" :aria-busy="busy">
        <template v-if="active?.available">
          <div class="file-toolbar">
            <el-text id="active-folder" truncated :title="active.path">{{ active.path }}</el-text>
            <el-space wrap>
              <el-button type="primary" :icon="FolderAdd" :disabled="busy" @click="planFileAction('create')">新建文件夹</el-button>
              <el-dropdown trigger="click" @command="addLink(String($event))">
                <el-button :icon="Link" :disabled="busy">添加链接<el-icon class="el-icon--right"><ArrowDown /></el-icon></el-button>
                <template #dropdown>
                  <el-dropdown-menu>
                    <el-dropdown-item command="file">链接文件</el-dropdown-item>
                    <el-dropdown-item command="directory">链接文件夹</el-dropdown-item>
                  </el-dropdown-menu>
                </template>
              </el-dropdown>
              <el-dropdown trigger="click" @command="fileCommand(String($event))">
                <el-button :icon="MoreFilled" aria-label="更多空间操作" :disabled="busy" />
                <template #dropdown>
                  <el-dropdown-menu>
                    <el-dropdown-item command="trash">回收区</el-dropdown-item>
                    <el-dropdown-item command="scan">重扫空间</el-dropdown-item>
                    <el-dropdown-item command="forget" divided>从列表移除</el-dropdown-item>
                  </el-dropdown-menu>
                </template>
              </el-dropdown>
              <el-button class="catalog-toggle" :icon="CollectionTag" @click="catalogOpen = true">标签库</el-button>
              <el-button class="dual-toggle" :type="dual ? 'primary' : 'default'" plain :aria-pressed="dual" @click="toggleDual">双栏</el-button>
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
              <section :data-pane="side" :class="['file-pane', { 'pane-focused': focused === side, 'drop-target': dropSide === side }]"
                       :aria-label="labels[side]" @dragover="allowDrop($event, side)" @dragleave="leavePane($event, side)"
                       @drop="handleDrop($event, side)" @pointerdown="focused = side" @focusin="focused = side">
                <div class="pane-heading">
                  <el-tag v-if="dual" :type="focused === side ? 'primary' : 'info'">{{ labels[side] }}</el-tag>
                  <el-breadcrumb separator="/" class="pane-breadcrumb">
                    <el-breadcrumb-item><el-button link :disabled="busy" @click="navigate(side, '')">{{ active.name }}</el-button></el-breadcrumb-item>
                    <el-breadcrumb-item v-for="part in parts(panes[side].directory)" :key="part.path">
                      <el-button link :disabled="busy" :title="part.name" @click="navigate(side, part.path)">{{ part.name }}</el-button>
                    </el-breadcrumb-item>
                  </el-breadcrumb>
                  <el-button :icon="ArrowLeft" aria-label="上一级" title="上一级"
                             :disabled="busy || !panes[side].directory" @click="navigate(side, parts(panes[side].directory).at(-2)?.path ?? '')" />
                </div>
                <div class="pane-controls">
                  <el-input :id="'file-search-' + side" v-model="panes[side].query" clearable :prefix-icon="Search"
                            aria-label="搜索文件" placeholder="搜索文件、标签或字段"
                            @keydown.enter.prevent="goToPage(side)" @clear="goToPage(side)" />
                  <el-button :icon="Refresh" aria-label="刷新" title="刷新" :disabled="busy" @click="goToPage(side, panes[side].page)" />
                  <el-button :icon="View" aria-label="条目详情" title="条目详情" :disabled="!panes[side].selected"
                             @click="inspect(side)" />
                  <el-button v-if="dual" :icon="CopyDocument" aria-label="复制到另一栏" title="复制到另一栏"
                             :disabled="busy || !chosen(side).some(copyable)"
                             @click="copyTo(chosen(side), panes[otherSide(side)].directory)" />
                </div>

                <div class="pane-content">
                  <el-table v-if="layout === '列表'" class="entries" :data="panes[side].entries" height="100%" row-key="id"
                            highlight-current-row :current-row-key="panes[side].selected?.id" @row-click="row => selectEntry(side, row)">
                    <el-table-column width="36">
                      <template #default="{ row }">
                        <el-checkbox v-if="inWorkspace(row as Entry)" :aria-label="'选择 ' + row.name"
                                     :model-value="panes[side].marked.includes(row.id)" @click.stop
                                     @change="markEntry(side, row as Entry, Boolean($event))" />
                      </template>
                    </el-table-column>
                    <el-table-column label="名称" min-width="136">
                      <template #default="{ row }">
                        <el-button link class="entry-button" :icon="entryIcon(row as Entry)" :title="row.path"
                                   :data-entry-path="row.path" :draggable="dual && copyable(row as Entry)"
                                   @click.stop="selectEntry(side, row as Entry)" @dblclick.stop="openEntry(side, row as Entry)"
                                   @keydown.enter.prevent.stop="openEntry(side, row as Entry)"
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
                        <el-card shadow="never" :class="{ 'grid-selected': panes[side].selected?.id === row.id }">
                          <el-space direction="vertical" alignment="start">
                            <el-checkbox v-if="inWorkspace(row)" :aria-label="'选择 ' + row.name"
                                         :model-value="panes[side].marked.includes(row.id)" @change="markEntry(side, row, Boolean($event))" />
                            <el-button link class="entry-button" :icon="entryIcon(row)" :title="row.path"
                                       :data-entry-path="row.path" :draggable="dual && copyable(row)"
                                       @click="selectEntry(side, row)" @dblclick="openEntry(side, row)"
                                       @keydown.enter.prevent="openEntry(side, row)"
                                       @dragstart="startDrag($event, side, row)" @dragend="finishDrag"
                                       @dragover="allowDrop($event, side, row)" @drop="handleDrop($event, side, row)">
                              <el-text truncated>{{ panes[side].appliedQuery ? row.path : row.name }}</el-text>
                            </el-button>
                            <el-space wrap :size="4">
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
              </section>
            </el-splitter-panel>
          </el-splitter>
        </template>
        <el-empty v-else :description="active ? '工作空间暂不可用' : '打开本地文件夹开始管理'" />
      </section>

      <el-scrollbar v-if="visited.has('devices')" v-show="view === 'devices'" class="tool-view">
        <DevicePanel :workspace-id="workspaceId" :directory="currentPane.directory"
                     @joined="space => run(async () => { await getSpaces(); await show(space) })" />
      </el-scrollbar>
      <el-scrollbar v-if="visited.has('ai')" v-show="view === 'ai'" class="tool-view">
        <AiPanel :workspace-id="workspaceId" :entry-ids="chosen(focused).filter(item => !item.directory && inWorkspace(item)).map(item => item.id)"
                 :directory-id="currentPane.selected?.kind === 'link' || currentPane.selected?.directory ? currentPane.selected.id : currentPane.directoryId || (currentPane.directory ? null : '')"
                 :target-label="currentPane.selected?.kind === 'link' || currentPane.selected?.directory ? currentPane.selected.path : currentPane.directory || active?.path || ''"
                 :can-bind-external="currentPane.selected?.kind === 'link'" @changed="run(reloadAll)" />
      </el-scrollbar>
      <el-scrollbar v-show="view === 'jobs'" class="tool-view">
        <JobPanel v-if="active?.available" :workspace-id="workspaceId" @changed="requestReload" />
        <el-empty v-else description="打开工作空间后可以查看后台任务" />
      </el-scrollbar>
    </el-main>

    <el-drawer v-model="catalogOpen" title="标签库" direction="rtl" size="min(96vw, 440px)"
               append-to-body :modal="false" modal-penetrable>
      <CatalogPanel v-if="active?.available" :key="active.id" :workspace-id="active.id"
                    :directory="currentPane.directory" :used-tags="usedTags"
                    @query="searchTags" @tag="value => bulk({ tag: value })" @fields="value => fields = value" @changed="run(reloadAll)" />
    </el-drawer>

    <el-drawer v-model="detailsOpen" title="条目详情" direction="btt" size="57%" append-to-body :modal="false" modal-penetrable :lock-scroll="false"
               :resizable="{ minSize: '32%', maxSize: '88%' }" class="entry-drawer">
      <section v-if="detail" class="details" aria-label="条目详情" @pointerdown="focused = detailSide" @focusin="focused = detailSide">
        <el-alert v-if="error" :title="error" type="error" show-icon @close="error = ''" />
        <el-space wrap class="detail-header">
          <el-icon :size="20"><component :is="entryIcon(detail)" /></el-icon>
          <el-text size="large">{{ detail.name }}</el-text>
          <el-tag type="info">{{ entryKind(detail) }}</el-tag>
          <el-button v-if="detail.contentState !== 'notDownloaded'" type="primary" :disabled="busy" @click="detailsOpen = false; openEntry(detailSide, detail)">打开</el-button>
          <el-button :disabled="busy" @click="planFileAction('move')">重命名或移动</el-button>
          <el-button :disabled="busy" @click="planFileAction('copy')">复制</el-button>
          <el-button type="danger" plain :disabled="busy" @click="manage('recycle', '', detail)">移到回收区</el-button>
          <template v-if="detail.kind === 'link'">
            <el-button :disabled="busy" @click="addLink('file', true)">绑定文件</el-button>
            <el-button :disabled="busy" @click="addLink('directory', true)">绑定文件夹</el-button>
          </template>
        </el-space>
        <el-alert v-if="detail.contentState === 'notDownloaded'" title="仅有元数据，可在设备面板下载正文。" type="info" show-icon :closable="false" />
        <el-row :gutter="12" class="detail-content">
          <el-col :xs="24" :sm="12">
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
          </el-col>
          <el-col :xs="24" :sm="12">
            <el-card shadow="never" header="自定义字段">
              <el-descriptions v-if="Object.keys(detail.fields).length" :column="1" border>
                <el-descriptions-item v-for="(value, name) in detail.fields" :key="name" :label="String(name)">{{ value }}</el-descriptions-item>
              </el-descriptions>
              <el-form label-position="top" class="entry-field-form" @submit.prevent="saveField">
                <el-form-item label="字段名称">
                  <el-select v-model="fieldName" filterable allow-create default-first-option aria-label="字段名称" placeholder="选择或输入">
                    <el-option v-for="field in fields.filter(item => !item.archived)" :key="field.id" :label="field.name" :value="field.name" />
                  </el-select>
                </el-form-item>
                <el-form-item label="字段值"><el-input v-model="fieldValue" aria-label="字段值" placeholder="输入值" /></el-form-item>
                <el-space wrap class="field-buttons">
                  <el-button native-type="submit" :disabled="busy || !fieldName">保存字段</el-button>
                  <el-button type="success" plain :disabled="busy" @click="bulk({ field: '状态', value: '完成' })">标记完成</el-button>
                  <el-button v-if="lastEdit?.entryId === detail.id" text :disabled="busy"
                             @click="bulk({ undo: lastEdit?.operationId }, detail); lastEdit = null">撤销上次修改</el-button>
                </el-space>
              </el-form>
            </el-card>
          </el-col>
        </el-row>
        <ExternalLinkPanel v-if="active && detail.contentState !== 'notDownloaded'"
                           :key="active.id + detail.id + detail.kind + detail.revision" :workspace-id="active.id"
                           :entry-id="detail.id" :entry-path="detail.path" :kind="detail.kind"
                           :target-kind="detail.targetKind" :directory="panes[detailSide].directory" @changed="run(reloadAll)" />
        <el-card v-if="preview" shadow="never" header="文本预览"><pre class="text-preview">{{ preview }}</pre></el-card>
      </section>
    </el-drawer>

    <el-dialog v-model="operationOpen" :title="fileActionLabels[fileAction]" append-to-body width="min(92vw, 480px)">
      <el-form label-position="top" @submit.prevent="manage(fileAction, destination.trim(), operationEntry)">
        <el-form-item label="空间内目标路径"><el-input v-model="destination" aria-label="空间内目标路径" /></el-form-item>
        <el-space>
          <el-button type="primary" native-type="submit" :disabled="busy || !destination.trim()">确认</el-button>
          <el-button @click="operationOpen = false">取消</el-button>
        </el-space>
      </el-form>
    </el-dialog>
    <el-dialog v-model="trashOpen" title="回收区" append-to-body width="min(92vw, 680px)">
      <el-table :data="trash" max-height="360" empty-text="回收区为空">
        <el-table-column prop="path" label="原路径" show-overflow-tooltip />
        <el-table-column label="操作" width="88">
          <template #default="{ row }"><el-button link type="primary" :disabled="busy" @click="manage('restore', '', row as Entry)">还原</el-button></template>
        </el-table-column>
      </el-table>
    </el-dialog>
  </el-container>
</template>
