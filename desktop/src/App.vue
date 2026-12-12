<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import { bridge } from './bridge'
import Icon from './Icon.vue'
import CatalogPanel, { type Field } from './CatalogPanel.vue'
import JobPanel from './JobPanel.vue'
import AiPanel from './AiPanel.vue'
import DevicePanel from './DevicePanel.vue'
import ExternalLinkPanel from './ExternalLinkPanel.vue'

interface Space {
  id: string
  name: string
  path: string
  directory: string
  available: boolean
}
interface Entry {
  id: string
  name: string
  path: string
  directory: boolean
  revision: number
  tags: string[]
  fields: Record<string, unknown>
  kind: string
  targetKind?: string | null
  contentState?: string
  workspaceId?: string
  workspaceName?: string
}
interface Page {
  entries: Entry[]
  total: number
  nextOffset: number | null
  directoryId?: string
}

type View = 'files' | 'devices' | 'ai' | 'jobs'

const toolViews: { id: View; label: string; icon: string }[] = [
  { id: 'devices', label: '设备同步', icon: 'device' },
  { id: 'ai', label: 'AI 助手', icon: 'sparkles' },
  { id: 'jobs', label: '后台任务', icon: 'activity' },
]

const spaces = ref<Space[]>([])
const active = ref<Space | null>(null)
const entries = ref<Entry[]>([])
const selected = ref<Entry | null>(null)
const preview = ref('')
const query = ref('')
const appliedQuery = ref('')
const directory = ref('')
const offset = ref(0)
const nextOffset = ref<number | null>(null)
const total = ref(0)
const layout = ref<'list' | 'grid'>('list')
const tag = ref('')
const fieldName = ref('')
const fieldValue = ref('')
const busy = ref(false)
const error = ref('')
const selection = ref<string[]>([])
const fields = ref<Field[]>([])
const fileAction = ref('')
const destination = ref('')
const showTrash = ref(false)
const trash = ref<Entry[]>([])
const lastEdit = ref<{ entryId: string; operationId: string } | null>(null)
const view = ref<View>('files')
const visited = ref(new Set<View>())
const catalogOpen = ref(false)
const navigationOpen = ref(false)
const navigationButton = ref<HTMLButtonElement | null>(null)
const closeNavigationButton = ref<HTMLButtonElement | null>(null)
const searchBox = ref<HTMLInputElement | null>(null)
const destinationBox = ref<HTMLInputElement | null>(null)
const fileMenu = ref<HTMLDetailsElement | null>(null)
const dark = ref(false)
const activeDirectoryId = ref('')
const searchAcross = ref(false)
const usedTags = computed(() => [...new Set(entries.value.flatMap(item => item.tags))])
const crumbs = computed(() => {
  const parts = directory.value.split('/').filter(Boolean)
  return parts.map((name, index) => ({ name, path: parts.slice(0, index + 1).join('/') }))
})
const folderTitle = computed(() => appliedQuery.value ? '搜索结果' : crumbs.value.at(-1)?.name || active.value?.name)
const pageLabel = computed(() => entries.value.length
  ? `${offset.value + 1}–${offset.value + entries.value.length} / ${total.value}` : `${total.value} 项`)
let removeSubscription: (() => Promise<void>) | undefined
let loadVersion = 0

function changeView(target: View) {
  view.value = target
  visited.value.add(target)
  navigationOpen.value = false
  catalogOpen.value = false
}

function toggleCatalog() {
  const show = !catalogOpen.value
  changeView('files')
  catalogOpen.value = show
}

function setNavigation(open: boolean) {
  navigationOpen.value = open
  void nextTick(() => (open ? closeNavigationButton.value : navigationButton.value)?.focus())
}

function setTheme(isDark: boolean) {
  dark.value = isDark
  document.documentElement.dataset.theme = isDark ? 'dark' : 'light'
  try { localStorage.setItem('tagfile-theme', isDark ? 'dark' : 'light') } catch { /* Theme applies for this session. */ }
}

function onShortcut(event: KeyboardEvent) {
  if (event.ctrlKey && event.key.toLowerCase() === 'f' && active.value?.available) {
    event.preventDefault()
    changeView('files')
    void nextTick(() => searchBox.value?.focus())
  }
  if (event.key === 'Escape' && !event.defaultPrevented) {
    if (navigationOpen.value) setNavigation(false)
    else if (fileMenu.value?.open) fileMenu.value.open = false
    else if (fileAction.value) fileAction.value = ''
    else if (catalogOpen.value) catalogOpen.value = false
    else if (view.value === 'files') selected.value = null
  }
}

function entryType(entry: Entry) {
  if (entry.kind === 'link') return { label: '外部链接', icon: 'link', tone: 'link' }
  if (entry.directory) return { label: '文件夹', icon: 'folder', tone: 'folder' }
  const extension = /\.([a-z0-9]{1,12})$/i.exec(entry.name)?.[1]?.toLowerCase()
  if (extension && ['png', 'jpg', 'jpeg', 'webp', 'bmp', 'gif', 'svg'].includes(extension)) {
    return { label: extension.toUpperCase(), icon: 'image', tone: 'image' }
  }
  return { label: extension?.toUpperCase() || '文件', icon: 'file', tone: extension === 'pdf' ? 'pdf' : 'file' }
}

async function run(work: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try { await work() }
  catch { error.value = '操作未完成。请检查文件夹是否可访问，刷新后重试。' }
  finally { busy.value = false }
}

async function load() {
  if (!active.value?.available) return
  const version = ++loadVersion
  const requestedQuery = query.value.trim()
  const page = searchAcross.value && requestedQuery
    ? await bridge.invoke<Page>('entries.searchSpaces', {
      scope: 'active', workspaceIds: spaces.value.filter(space => space.available).map(space => space.id),
      query: requestedQuery, offset: offset.value, limit: 100,
    }, { timeoutMs: 30_000 })
    : await bridge.invoke<Page>('entries.list', {
    scope: 'active', workspaceId: active.value.id, directory: directory.value,
    query: requestedQuery, offset: offset.value, limit: 100,
  }, { timeoutMs: 30_000 })
  if (version !== loadVersion) return
  appliedQuery.value = requestedQuery
  entries.value = page.entries
  const refreshed = page.entries.find(entry => entry.id === selected.value?.id)
  if (refreshed) selected.value = refreshed
  total.value = page.total
  nextOffset.value = page.nextOffset
  if (page.directoryId !== undefined) activeDirectoryId.value = page.directoryId
}

async function show(space: Space | null) {
  ++loadVersion
  active.value = space
  directory.value = space?.directory ?? ''
  query.value = ''
  appliedQuery.value = ''
  searchAcross.value = false
  entries.value = []
  selected.value = null
  selection.value = []
  fields.value = []
  showTrash.value = false
  lastEdit.value = null
  fileAction.value = ''
  destination.value = ''
  preview.value = ''
  offset.value = 0
  nextOffset.value = null
  total.value = 0
  activeDirectoryId.value = ''
  navigationOpen.value = false
  if (!space?.available) catalogOpen.value = false
  try { await load() }
  catch {
    if (!directory.value) throw new Error('Workspace unavailable')
    directory.value = ''
    await load()
  }
}

async function getSpaces() {
  const data = await bridge.invoke<{ workspaces: Space[]; active: string | null }>('workspace.list', { scope: 'active' })
  spaces.value = data.workspaces
  return data.workspaces.find(space => space.id === data.active) ?? null
}

async function chooseFolder() {
  await run(async () => {
    const result = await bridge.invoke<Space | null>(
      'workspace.choose', { action: 'open' }, { timeoutMs: 180_000 },
    )
    if (result) {
      await getSpaces()
      await show(result)
      changeView('files')
    }
  })
}

async function activate(space: Space) {
  await run(async () => {
    const result = await bridge.invoke<Space>('workspace.activate', { scope: 'active', workspaceId: space.id })
    await show(result)
  })
}

async function forget() {
  if (!active.value) return
  await run(async () => {
    await bridge.invoke('workspace.forget', { scope: 'active', workspaceId: active.value?.id })
    await show(await getSpaces())
  })
}

async function navigate(path: string, directoryId = '') {
  await run(async () => {
    directory.value = path
    activeDirectoryId.value = directoryId
    query.value = ''
    fileAction.value = ''
    offset.value = 0
    selected.value = null
    selection.value = []
    await load()
  })
}

async function selectEntry(entry: Entry) {
  if (entry.workspaceId && entry.workspaceId !== active.value?.id) {
    const origin = spaces.value.find(space => space.id === entry.workspaceId)
    if (!origin) return
    await activate(origin)
    if (origin.id !== active.value?.id) return
  }
  await run(async () => {
    selected.value = entry
    preview.value = ''
    if (!entry.directory && entry.contentState !== 'notDownloaded') {
      const result = await bridge.invoke<{ text: string | null }>('entries.preview', {
        scope: 'active', workspaceId: active.value?.id, entryId: entry.id,
      })
      preview.value = result.text ?? ''
    }
  })
}

async function openEntry(entry: Entry) {
  if (entry.workspaceId && entry.workspaceId !== active.value?.id) {
    const origin = spaces.value.find(space => space.id === entry.workspaceId)
    if (!origin) return
    await activate(origin)
    if (origin.id !== active.value?.id) return
  }
  if (entry.directory) {
    await navigate(entry.path, entry.id)
  } else {
    await run(async () => {
      await bridge.invoke('entries.open', { scope: 'active', workspaceId: active.value?.id, entryId: entry.id })
    })
  }
}

async function page(at: number) {
  await run(async () => {
    offset.value = at
    await load()
  })
}

async function operate(command: string, args: Record<string, unknown> = {}) {
  return bridge.invoke(command, { scope: 'active', workspaceId: active.value?.id, ...args }, { timeoutMs: 180_000 })
}

async function search(value: string) {
  query.value = value
  await page(0)
}

async function bulk(changes: Record<string, unknown>, target?: Entry) {
  const items = target ? [target] : selection.value.length
    ? entries.value.filter(item => selection.value.includes(item.id))
    : selected.value ? [selected.value] : []
  if (!items.length || items.some(item => item.workspaceId && item.workspaceId !== active.value?.id)) return
  await run(async () => {
    const results = await operate('entries.bulk', {
      items: items.map(item => ({ id: item.id, revision: item.revision })),
      changes, operationId: crypto.randomUUID(),
    }) as { id: string; entry?: Entry; operationId: string; error?: string }[]
    const updated = results.find(result => result.id === selected.value?.id)
    if (updated?.entry) {
      selected.value = updated.entry
      lastEdit.value = { entryId: updated.id, operationId: updated.operationId }
    }
    error.value = results.filter(result => result.error).map(result => result.error).join(' · ')
    await load()
  })
}

function saveField() {
  const type = fields.value.find(field => field.name === fieldName.value)?.type
  let value: unknown = fieldValue.value
  if (type === 'number') value = fieldValue.value.trim() ? Number(fieldValue.value) : null
  if (type === 'bool') value = ['true', '是', '1'].includes(fieldValue.value.trim().toLowerCase())
  if (type === 'multi') value = fieldValue.value.split(/[,，]/).map(item => item.trim()).filter(Boolean)
  return bulk({ field: fieldName.value, value })
}

async function manage(action: string, path = destination.value, entry = selected.value) {
  if (['create', 'copy', 'move'].includes(action) && !path.trim()) return
  await run(async () => {
    const args = { action, path, entryId: entry?.id ?? '', operationId: crypto.randomUUID() }
    await operate('entries.action', args)
    selected.value = null
    fileAction.value = ''
    destination.value = ''
    if (showTrash.value) trash.value = await operate('entries.trash') as Entry[]
    await load()
  })
}

function planFileAction(action: string, defaultPath: string) {
  fileAction.value = action
  destination.value = defaultPath
  void nextTick(() => destinationBox.value?.focus())
}

async function addLink(kind: string, rebind = false) {
  await run(async () => {
    await operate('links.choose', { kind, entryId: rebind ? selected.value?.id : '', directory: directory.value,
      operationId: crypto.randomUUID() })
    await load()
  })
}

async function showRecycled() {
  await run(async () => {
    showTrash.value = !showTrash.value
    if (showTrash.value) trash.value = await operate('entries.trash') as Entry[]
  })
}

async function dropTag(event: DragEvent, entry: Entry) {
  const value = event.dataTransfer?.getData('application/x-tagfile-tag')
  if (value) await bulk({ tag: value }, entry)
}

onMounted(async () => {
  try { setTheme(localStorage.getItem('tagfile-theme') === 'dark') } catch { /* Use the light theme. */ }
  window.addEventListener('keydown', onShortcut)
  await run(async () => show(await getSpaces()))
  try {
    removeSubscription = await bridge.listen('workspace.changed', { scope: 'active' }, payload => {
      if ((payload as { workspaceId?: string }).workspaceId === active.value?.id && !busy.value) void run(load)
    })
  } catch { /* The workspace remains available with explicit refresh. */ }
})
onUnmounted(() => {
  window.removeEventListener('keydown', onShortcut)
  void removeSubscription?.()
})
</script>

<template>
  <div class="app-shell">
    <button v-if="navigationOpen" class="navigation-shade" tabindex="-1" aria-label="关闭导航" @click="setNavigation(false)"></button>
    <aside id="main-navigation" :class="['sidebar', { 'is-open': navigationOpen }]" aria-label="导航">
      <div class="sidebar-brand">
        <span class="brand-mark"><Icon name="brand" /></span>
        <span class="wordmark">Tagfile</span>
        <button ref="closeNavigationButton" class="sidebar-close icon-button" type="button" aria-label="关闭导航" @click="setNavigation(false)"><Icon name="close" /></button>
      </div>
      <div class="sidebar-body">
        <nav class="primary-nav" aria-label="应用">
          <button :aria-current="view === 'files' && !catalogOpen ? 'page' : undefined" @click="changeView('files')">
            <Icon name="folder-open" />文件浏览
          </button>
          <button :aria-pressed="catalogOpen" aria-controls="catalog-drawer" :disabled="!active?.available" @click="toggleCatalog">
            <Icon name="tags" />标签库
          </button>
          <button v-for="item in toolViews" :key="item.id"
                  :aria-current="view === item.id ? 'page' : undefined" @click="changeView(item.id)">
            <Icon :name="item.icon" />{{ item.label }}
          </button>
        </nav>
        <section class="sidebar-section" aria-labelledby="spaces-label">
          <div class="sidebar-section-title">
            <h2 id="spaces-label">工作空间</h2>
            <button class="icon-button" type="button" title="添加工作空间" aria-label="添加工作空间"
                    :disabled="busy" @click="chooseFolder"><Icon name="plus" /></button>
          </div>
          <ul v-if="spaces.length" class="workspace-list">
            <li v-for="space in spaces" :key="space.id">
              <button class="workspace-item" :disabled="busy || !space.available" :title="space.path"
                      :aria-current="space.id === active?.id ? 'true' : undefined" @click="activate(space)">
                <span class="workspace-icon"><Icon name="folder" /></span>
                <span class="workspace-title">{{ space.name }}<small>{{ space.available ? space.path : '离线' }}</small></span>
              </button>
            </li>
          </ul>
          <p v-else class="sidebar-empty">暂无工作空间</p>
        </section>
        <section v-if="active?.available" class="sidebar-section" aria-labelledby="folders-label">
          <div class="sidebar-section-title"><h2 id="folders-label">文件夹</h2></div>
          <ul class="folder-list">
            <li><button :disabled="busy" :aria-current="!directory && !appliedQuery ? 'location' : undefined"
                        @click="changeView('files'); navigate('')"><Icon name="layers" />全部文件</button></li>
            <template v-if="!appliedQuery">
              <li v-for="folder in entries.filter(item => item.directory)" :key="folder.id">
                <button :disabled="busy" :title="folder.name" @click="changeView('files'); navigate(folder.path, folder.id)">
                  <Icon name="folder" /><span>{{ folder.name }}</span>
                </button>
              </li>
            </template>
          </ul>
        </section>
      </div>
      <div class="sidebar-footer">
        <button :aria-label="dark ? '切换为浅色外观' : '切换为深色外观'" @click="setTheme(!dark)">
          <Icon :name="dark ? 'sun' : 'moon'" />{{ dark ? '浅色外观' : '深色外观' }}
        </button>
      </div>
    </aside>

    <main class="stage" aria-label="文件管理器" :inert="navigationOpen">
      <header class="topbar">
        <button ref="navigationButton" class="mobile-menu icon-button secondary" type="button" aria-label="打开导航"
                aria-controls="main-navigation" :aria-expanded="navigationOpen" @click="setNavigation(!navigationOpen)"><Icon name="menu" /></button>
        <nav v-if="view === 'files' && active?.available" class="breadcrumb" aria-label="当前位置">
          <Icon name="folder" />
          <button class="breadcrumb-link" :title="active.name" :aria-current="crumbs.length ? undefined : 'location'"
                  :disabled="busy" @click="navigate('')">{{ active.name }}</button>
          <template v-for="(crumb, index) in crumbs" :key="crumb.path">
            <Icon name="chevron-right" />
            <button class="breadcrumb-link" :title="crumb.name" :aria-current="index === crumbs.length - 1 ? 'location' : undefined"
                    :disabled="busy" @click="navigate(crumb.path)">{{ crumb.name }}</button>
          </template>
        </nav>
        <span v-else class="topbar-title" :title="active?.path"><Icon name="layers" /><span>{{ active?.name || '工作空间' }}</span></span>
        <form v-if="view === 'files' && active?.available" class="search-bar" role="search" @submit.prevent="page(0)">
          <button class="icon-button" type="submit" aria-label="搜索" :disabled="busy"><Icon name="search" /></button>
          <input id="file-search" ref="searchBox" v-model="query" list="used-tags" aria-label="搜索文件" placeholder="搜索文件、标签或字段">
          <datalist id="used-tags"><option v-for="value in usedTags" :key="value" :value="'+' + value"></option></datalist>
          <button v-if="query" class="icon-button" type="button" aria-label="清除搜索" title="清除搜索"
                  :disabled="busy" @click="search('')"><Icon name="close" /></button>
          <kbd v-else>Ctrl F</kbd>
        </form>
        <button v-if="active?.available || view !== 'files'" id="choose-folder" class="secondary open-workspace" aria-label="打开文件夹"
                :disabled="busy" @click="chooseFolder"><Icon name="folder-plus" /><span>打开文件夹</span></button>
      </header>

      <p v-if="error && view !== 'files'" class="notice danger-notice stage-notice" role="alert"><Icon name="alert" />{{ error }}</p>
      <div class="workspace-body">
        <section v-show="view === 'files'" class="browser" aria-label="文件" :aria-busy="busy">
          <div class="browser-inner">
            <p v-if="error" class="notice danger-notice" role="alert"><Icon name="alert" />{{ error }}</p>
            <template v-if="active?.available">
              <div class="workspace-heading">
                <div class="workspace-heading-content">
                  <h1>{{ folderTitle }}</h1>
                  <p id="active-folder" :title="active.path">{{ active.path }}</p>
                </div>
                <button class="catalog-toggle secondary" :aria-pressed="catalogOpen" aria-controls="catalog-drawer"
                        :aria-label="catalogOpen ? '关闭标签库' : '打开标签库'" @click="toggleCatalog"><Icon name="tags" />标签库</button>
              </div>

              <div class="command-bar">
                <div class="command-group">
                  <button v-if="directory" class="icon-button secondary" title="上一级" aria-label="上一级"
                          :disabled="busy" @click="navigate(directory.split('/').slice(0, -1).join('/'))"><Icon name="arrow-left" /></button>
                  <button :disabled="busy" @click="planFileAction('create', directory && directory + '/')">
                    <Icon name="plus" />新建文件夹
                  </button>
                  <details ref="fileMenu" class="command-menu">
                    <summary class="secondary"><Icon name="link" />添加链接<Icon name="chevron-down" /></summary>
                    <div class="command-menu-items">
                      <button class="ghost" type="button" :disabled="busy" @click="fileMenu?.removeAttribute('open'); addLink('file')">
                        <Icon name="file" />链接文件
                      </button>
                      <button class="ghost" type="button" :disabled="busy" @click="fileMenu?.removeAttribute('open'); addLink('directory')">
                        <Icon name="folder" />链接文件夹
                      </button>
                    </div>
                  </details>
                  <details class="command-menu">
                    <summary class="secondary icon-button" aria-label="更多空间操作" title="更多空间操作"><Icon name="more" /></summary>
                    <div class="command-menu-items" @click="($event.currentTarget as HTMLElement).parentElement?.removeAttribute('open')">
                      <button class="ghost" type="button" :disabled="busy" @click="showRecycled"><Icon name="trash" />{{ showTrash ? '关闭回收区' : '回收区' }}</button>
                      <button class="ghost" type="button" :disabled="busy" @click="run(async () => { await operate('entries.scan') })"><Icon name="refresh" />重扫空间</button>
                      <button class="ghost" type="button" :disabled="busy" @click="forget"><Icon name="close" />从列表移除</button>
                    </div>
                  </details>
                </div>
                <div class="command-group">
                  <label class="search-scope" title="搜索所有已打开的工作空间"><input v-model="searchAcross" type="checkbox">跨空间搜索</label>
                  <button class="icon-button secondary" type="button" aria-label="刷新" title="刷新" :disabled="busy" @click="page(offset)"><Icon name="refresh" /></button>
                  <div class="segmented" aria-label="显示方式">
                    <button class="icon-button" type="button" title="列表视图" aria-label="列表视图" :aria-pressed="layout === 'list'" @click="layout = 'list'"><Icon name="list" /></button>
                    <button class="icon-button" type="button" title="网格视图" aria-label="网格视图" :aria-pressed="layout === 'grid'" @click="layout = 'grid'"><Icon name="grid" /></button>
                  </div>
                </div>
              </div>

              <form v-if="fileAction" class="file-operation" @submit.prevent="manage(fileAction)">
                <label for="operation-destination">空间内目标路径</label>
                <input id="operation-destination" ref="destinationBox" v-model="destination" required>
                <div class="inline-controls">
                  <button type="submit" :disabled="busy">{{ { create: '创建', move: '移动', copy: '复制' }[fileAction] }}</button>
                  <button type="button" class="secondary" @click="fileAction = ''">取消</button>
                </div>
              </form>

              <section v-if="showTrash" class="recycle-panel" aria-label="回收区">
                <div class="section-title"><h2><Icon name="trash" />回收区</h2>
                  <button class="icon-button ghost" type="button" aria-label="关闭回收区" @click="showTrash = false"><Icon name="close" /></button>
                </div>
                <p v-if="!trash.length" class="muted">回收区为空。</p>
                <ul v-else><li v-for="item in trash" :key="item.id">
                  <span class="recycled-name">{{ item.path }}</span>
                  <button class="secondary" :disabled="busy" @click="manage('restore', '', item)"><Icon name="undo" />还原</button>
                </li></ul>
              </section>

              <div class="file-surface">
                <div v-if="selection.length" class="selection-bar">
                  <span>已选 {{ selection.length }} 项</span>
                  <div class="inline-controls">
                    <button class="secondary" type="button" @click="catalogOpen = true"><Icon name="tag" />标签库</button>
                    <button class="secondary" type="button" :disabled="busy" @click="bulk({ field: '状态', value: '完成' })">标记完成</button>
                    <button class="ghost icon-button" type="button" aria-label="清除选择" title="清除选择" @click="selection = []"><Icon name="close" /></button>
                  </div>
                </div>
                <div v-if="layout === 'list' && entries.length" class="file-columns" aria-hidden="true">
                  <span>名称</span><span>类型</span><span>标签</span>
                </div>
                <ul :class="['entries', layout]" aria-label="文件列表">
                  <li v-for="entry in entries" :key="(entry.workspaceId || '') + entry.id"
                      :class="['file-row', { 'is-checked': selection.includes(entry.id), 'is-selected': selected?.id === entry.id }]"
                      @dragover.prevent @drop.prevent="dropTag($event, entry)">
                    <input v-if="!entry.workspaceId || entry.workspaceId === active.id" v-model="selection"
                           type="checkbox" :value="entry.id" :aria-label="'选择 ' + entry.name">
                    <button class="entry-button" :aria-pressed="selected?.id === entry.id" :title="entry.path"
                            @click="selectEntry(entry)" @dblclick="openEntry(entry)" @keydown.enter.prevent="openEntry(entry)">
                      <span class="entry-identity">
                        <span :class="['file-icon', 'tone-' + entryType(entry).tone]"><Icon :name="entryType(entry).icon" /></span>
                        <span class="entry-copy">
                          <span class="entry-name">{{ appliedQuery ? entry.path : entry.name }}</span>
                          <small v-if="entry.workspaceName || entry.contentState === 'notDownloaded'">
                            {{ entry.workspaceName || '未下载正文' }}
                          </small>
                        </span>
                      </span>
                      <span class="entry-type">{{ entryType(entry).label }}</span>
                      <span class="entry-tags" :title="entry.tags.join('、')">
                        <span v-for="value in entry.tags.slice(0, 2)" :key="value" class="tag-pill">{{ value }}</span>
                        <span v-if="entry.tags.length > 2" class="tag-count">+{{ entry.tags.length - 2 }}</span>
                        <span v-if="!entry.tags.length && layout === 'list'" class="empty-tags" aria-label="无标签">—</span>
                      </span>
                    </button>
                  </li>
                </ul>
                <div v-if="!entries.length" class="results-empty">
                  <span class="empty-glyph"><Icon :name="appliedQuery ? 'search' : 'folder-open'" /></span>
                  <h2>{{ busy ? '正在读取…' : appliedQuery ? '未找到匹配的文件' : '此文件夹为空' }}</h2>
                  <button v-if="appliedQuery && !busy" class="secondary" type="button" @click="search('')">清除搜索</button>
                </div>
                <footer class="pagination" aria-label="文件分页">
                  <span>{{ pageLabel }}</span>
                  <div class="inline-controls">
                    <button class="icon-button secondary" type="button" title="上一页" aria-label="上一页" :disabled="busy || !offset"
                            @click="page(Math.max(0, offset - 100))"><Icon name="arrow-left" /></button>
                    <button class="icon-button secondary" type="button" title="下一页" aria-label="下一页"
                            :disabled="busy || nextOffset === null" @click="page(nextOffset ?? 0)"><Icon name="arrow-right" /></button>
                  </div>
                </footer>
              </div>
            </template>

            <section v-else class="workspace-empty" aria-labelledby="empty-title">
              <span class="welcome-glyph"><Icon name="folder-open" /></span>
              <h1 id="empty-title">{{ active ? '工作空间暂不可用' : '打开一个工作空间' }}</h1>
              <p>{{ active ? active.path : '选择一个本地文件夹，开始整理文件、标签和自定义字段。' }}</p>
              <button v-if="view === 'files'" id="choose-folder" class="primary" :disabled="busy" @click="chooseFolder">
                <Icon name="folder-plus" />打开文件夹
              </button>
            </section>
          </div>
        </section>

        <section v-if="visited.has('devices')" v-show="view === 'devices'" class="tool-view" aria-label="设备同步">
          <DevicePanel :workspace-id="active?.id ?? ''" :directory="directory"
                       @joined="space => run(async () => { await getSpaces(); await show(space) })" />
        </section>
        <section v-if="visited.has('ai')" v-show="view === 'ai'" class="tool-view" aria-label="AI 助手">
          <AiPanel :workspace-id="active?.id ?? ''"
                   :entry-ids="selection.length ? selection : selected && !selected.directory ? [selected.id] : []"
                   :directory-id="selected?.kind === 'link' || selected?.directory ? selected.id : activeDirectoryId || (directory ? null : '')"
                   :target-label="selected?.kind === 'link' || selected?.directory ? selected.path : directory || active?.path || ''"
                   :can-bind-external="selected?.kind === 'link'" @changed="run(load)" />
        </section>
        <section v-show="view === 'jobs'" class="tool-view" aria-label="后台任务">
          <JobPanel v-if="active?.available" :workspace-id="active.id" @changed="run(load)" />
          <div v-else class="workspace-empty">
            <span class="welcome-glyph"><Icon name="activity" /></span>
            <h1>后台任务</h1><p>打开工作空间后可以查看它的任务。</p>
          </div>
        </section>

        <button v-if="view === 'files' && (catalogOpen || (selected && !fileAction))" class="drawer-shade" type="button" tabindex="-1" aria-label="关闭面板"
                @click="catalogOpen ? catalogOpen = false : selected = null"></button>
        <aside v-if="active?.available" v-show="view === 'files' && catalogOpen" id="catalog-drawer" class="catalog-drawer" aria-label="标签管理">
          <div class="drawer-heading">
            <h2><Icon name="tags" />标签库</h2>
            <button class="icon-button ghost" type="button" aria-label="关闭标签库" @click="catalogOpen = false"><Icon name="close" /></button>
          </div>
          <CatalogPanel :key="active.id" :workspace-id="active.id" :directory="directory" :used-tags="usedTags"
                        @query="search" @tag="value => bulk({ tag: value })" @fields="value => fields = value" @changed="run(load)" />
        </aside>

        <aside v-if="selected" v-show="view === 'files' && !catalogOpen && !fileAction" class="details" aria-label="条目详情">
          <div class="drawer-heading">
            <h2><Icon name="panel" />条目详情</h2>
            <button class="icon-button ghost" type="button" aria-label="关闭条目详情" @click="selected = null"><Icon name="close" /></button>
          </div>
          <div class="details-body">
            <div class="detail-identity">
              <span :class="['file-icon', 'detail-file-icon', 'tone-' + entryType(selected).tone]"><Icon :name="entryType(selected).icon" /></span>
              <div class="detail-name"><h3>{{ selected.name }}</h3><p>{{ entryType(selected).label }}</p></div>
            </div>
            <p v-if="selected.contentState === 'notDownloaded'" class="notice"><Icon name="cloud" />仅有元数据，可在设备面板下载正文。</p>
            <div class="file-actions">
              <button v-if="selected.contentState !== 'notDownloaded'" :disabled="busy" @click="openEntry(selected)"><Icon name="external" />打开</button>
              <button class="secondary icon-button" :disabled="busy" title="重命名或移动" aria-label="重命名或移动"
                      @click="planFileAction('move', selected.path)"><Icon name="pencil" /></button>
              <button class="secondary icon-button" :disabled="busy" title="复制" aria-label="复制"
                      @click="planFileAction('copy', selected.path)"><Icon name="copy" /></button>
              <button class="danger-action secondary icon-button" :disabled="busy" title="移到回收区" aria-label="移到回收区"
                      @click="manage('recycle', '')"><Icon name="trash" /></button>
            </div>

            <div v-if="selected.kind === 'link'" class="inline-controls rebind-actions">
              <button class="secondary" :disabled="busy" @click="addLink('file', true)">绑定文件</button>
              <button class="secondary" :disabled="busy" @click="addLink('directory', true)">绑定文件夹</button>
            </div>
            <ExternalLinkPanel v-if="active && selected.contentState !== 'notDownloaded'"
                               :key="active.id + selected.id + selected.kind + selected.revision" :workspace-id="active.id"
                               :entry-id="selected.id" :entry-path="selected.path" :kind="selected.kind"
                               :target-kind="selected.targetKind" :directory="directory" @changed="run(load)" />

            <section class="detail-section" aria-labelledby="entry-tags-title">
              <div class="section-title">
                <h3 id="entry-tags-title"><Icon name="tag" />标签</h3>
                <button v-if="selected.tags.length" class="ghost text-action" :disabled="busy" @click="bulk({ clear: true })">清空</button>
              </div>
              <div v-if="selected.tags.length" class="tag-list">
                <button v-for="value in selected.tags" :key="value" :aria-label="'移除标签 ' + value" class="chip"
                        :disabled="busy" draggable="true" @dragstart="$event.dataTransfer?.setData('application/x-tagfile-tag', value)"
                        @click="bulk({ tag: value, remove: true })"><span>{{ value }}</span><Icon name="close" /></button>
              </div>
              <form class="tag-form" @submit.prevent="bulk({ tags: tag.split(/[,，]/), remove: false })">
                <input v-model="tag" aria-label="新标签" placeholder="输入标签，逗号分隔" required>
                <button class="secondary" type="submit" :disabled="busy"><Icon name="plus" />添加</button>
              </form>
            </section>

            <section class="detail-section" aria-labelledby="entry-fields-title">
              <div class="section-title"><h3 id="entry-fields-title"><Icon name="layers" />自定义字段</h3></div>
              <dl v-if="Object.keys(selected.fields).length" class="field-values">
                <template v-for="(value, name) in selected.fields" :key="name"><dt>{{ name }}</dt><dd>{{ value }}</dd></template>
              </dl>
              <form class="entry-field-form" @submit.prevent="saveField">
                <label class="field-label">字段名称<input v-model="fieldName" list="field-names" aria-label="字段名称" placeholder="选择或输入" required></label>
                <datalist id="field-names"><option v-for="field in fields.filter(f => !f.archived)" :key="field.id" :value="field.name"></option></datalist>
                <label class="field-label">字段值<input v-model="fieldValue" aria-label="字段值" placeholder="输入值"></label>
                <button class="secondary" type="submit" :disabled="busy">保存字段</button>
              </form>
              <div class="inline-controls detail-quick-actions">
                <button class="ghost" :disabled="busy" @click="bulk({ field: '状态', value: '完成' })"><Icon name="check" />标记完成</button>
                <button v-if="lastEdit?.entryId === selected.id" class="ghost" :disabled="busy"
                        @click="bulk({ undo: lastEdit?.operationId }, selected); lastEdit = null"><Icon name="undo" />撤销上次修改</button>
              </div>
            </section>
            <section v-if="preview" class="detail-section" aria-labelledby="entry-preview-title">
              <h3 id="entry-preview-title"><Icon name="eye" />文本预览</h3>
              <pre class="text-preview">{{ preview }}</pre>
            </section>
          </div>
        </aside>
      </div>

      <footer class="statusbar">
        <span class="status-item">
          <span :class="['status-dot', { 'is-busy': busy, 'is-offline': active && !active.available }]"></span>
          {{ busy ? '正在处理' : active && !active.available ? '工作空间离线' : active?.name || '未打开工作空间' }}
        </span>
        <div class="status-end">
          <span v-if="view === 'files' && active?.available">{{ total }} 项</span>
          <span v-if="selection.length && view === 'files'">已选 {{ selection.length }} 项</span>
          <button class="ghost task-status" type="button" @click="changeView('jobs')"><Icon name="activity" />后台任务</button>
        </div>
      </footer>
    </main>
  </div>
</template>
