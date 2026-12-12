<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { bridge } from './bridge'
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

const spaces = ref<Space[]>([])
const active = ref<Space | null>(null)
const entries = ref<Entry[]>([])
const selected = ref<Entry | null>(null)
const preview = ref('')
const query = ref('')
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
const panel = ref<'devices' | 'ai' | null>(null)
const activeDirectoryId = ref('')
const searchAcross = ref(false)
const usedTags = computed(() => [...new Set(entries.value.flatMap(item => item.tags))])
let removeSubscription: (() => Promise<void>) | undefined
let loadVersion = 0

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
  const page = searchAcross.value && query.value.trim()
    ? await bridge.invoke<Page>('entries.searchSpaces', {
      scope: 'active', workspaceIds: spaces.value.filter(space => space.available).map(space => space.id),
      query: query.value, offset: offset.value, limit: 100,
    }, { timeoutMs: 30_000 })
    : await bridge.invoke<Page>('entries.list', {
    scope: 'active', workspaceId: active.value.id, directory: directory.value,
    query: query.value, offset: offset.value, limit: 100,
  }, { timeoutMs: 30_000 })
  if (version !== loadVersion) return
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
  searchAcross.value = false
  entries.value = []
  selected.value = null
  selection.value = []
  fields.value = []
  showTrash.value = false
  lastEdit.value = null
  preview.value = ''
  offset.value = 0
  nextOffset.value = null
  total.value = 0
  activeDirectoryId.value = ''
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
  await run(async () => show(await getSpaces()))
  try {
    removeSubscription = await bridge.listen('workspace.changed', { scope: 'active' }, payload => {
      if ((payload as { workspaceId?: string }).workspaceId === active.value?.id && !busy.value) void run(load)
    })
  } catch { /* The workspace remains available with explicit refresh. */ }
})
onUnmounted(() => { void removeSubscription?.() })
</script>

<template>
  <header>
    <h1>Tagfile</h1>
    <div class="toolbar">
      <button :aria-pressed="panel === 'devices'" @click="panel = panel === 'devices' ? null : 'devices'">设备</button>
      <button :aria-pressed="panel === 'ai'" @click="panel = panel === 'ai' ? null : 'ai'">AI</button>
      <button id="choose-folder" :disabled="busy" @click="chooseFolder">打开文件夹</button>
    </div>
  </header>
  <main aria-label="文件管理器">
    <aside class="sidebar">
      <h2>工作空间</h2>
      <ul>
        <li v-for="space in spaces" :key="space.id">
          <button :disabled="busy || !space.available" :aria-current="space.id === active?.id ? 'true' : undefined"
                  :title="space.path" @click="activate(space)">
            {{ space.name }}<small>{{ space.available ? space.path : '离线' }}</small>
          </button>
        </li>
      </ul>
      <button v-if="active" :disabled="busy" class="secondary" @click="forget">从列表移除</button>
      <template v-if="active?.available">
        <h2>文件夹</h2>
        <button class="secondary" :disabled="busy" @click="navigate('')">{{ active.name }}</button>
        <ul v-if="!query">
          <li v-for="folder in entries.filter(item => item.directory)" :key="folder.id">
            <button class="secondary" :disabled="busy" @click="navigate(folder.path, folder.id)">{{ folder.name }}</button>
          </li>
        </ul>
      </template>
      <CatalogPanel v-if="active?.available" :key="active.id" :workspace-id="active.id" :directory="directory" :used-tags="usedTags"
                    @query="search" @tag="value => bulk({ tag: value })" @fields="value => fields = value" @changed="run(load)" />
    </aside>
    <section class="browser" aria-label="文件">
      <DevicePanel v-if="panel === 'devices'" :workspace-id="active?.id ?? ''" :directory="directory"
                   @joined="space => run(async () => { await getSpaces(); await show(space) })" />
      <AiPanel v-if="panel === 'ai'" :workspace-id="active?.id ?? ''"
               :entry-ids="selection.length ? selection : selected && !selected.directory ? [selected.id] : []"
               :directory-id="selected?.kind === 'link' || selected?.directory ? selected.id : activeDirectoryId || (directory ? null : '')"
               :target-label="selected?.kind === 'link' || selected?.directory ? selected.path : directory || active?.path || ''"
               :can-bind-external="selected?.kind === 'link'" @changed="run(load)" />
      <p v-if="error" role="alert">{{ error }}</p>
      <template v-if="active?.available">
        <h2 id="active-folder">{{ active.path }}</h2>
        <p v-if="directory" class="path">{{ directory }}</p>
        <div class="toolbar">
          <button v-if="directory" :disabled="busy" @click="navigate(directory.split('/').slice(0, -1).join('/'))">上一级</button>
          <form @submit.prevent="page(0)">
            <input v-model="query" list="used-tags" aria-label="搜索文件" placeholder="搜索文件、标签或字段">
            <datalist id="used-tags"><option v-for="value in usedTags" :key="value" :value="'+' + value"></option></datalist>
            <button :disabled="busy">搜索</button>
            <label><input v-model="searchAcross" type="checkbox">所有已打开空间</label>
          </form>
          <button :disabled="busy" @click="page(offset)">刷新</button>
          <button @click="layout = layout === 'list' ? 'grid' : 'list'">{{ layout === 'list' ? '网格' : '列表' }}</button>
        </div>
        <div class="toolbar workspace-actions">
          <button class="secondary" @click="planFileAction('create', directory && directory + '/')">新建文件夹</button>
          <button class="secondary" @click="addLink('file')">链接文件</button>
          <button class="secondary" @click="addLink('directory')">链接文件夹</button>
          <button class="secondary" @click="showRecycled">{{ showTrash ? '关闭回收区' : '回收区' }}</button>
          <button class="secondary" @click="run(async () => { await operate('entries.scan') })">重扫空间</button>
        </div>
        <form v-if="fileAction" class="toolbar workspace-actions" @submit.prevent="manage(fileAction)">
          <label>空间内目标路径 <input v-model="destination" required></label>
          <button :disabled="busy">{{ { create: '创建', move: '移动', copy: '复制' }[fileAction] }}</button>
          <button type="button" class="secondary" @click="fileAction = ''">取消</button>
        </form>
        <section v-if="showTrash" aria-label="回收区">
          <h3>回收区</h3>
          <p v-if="!trash.length">回收区为空。</p>
          <ul><li v-for="item in trash" :key="item.id">{{ item.path }}
            <button class="secondary" @click="manage('restore', '', item)">还原</button>
          </li></ul>
        </section>
        <ul :class="['entries', layout]">
          <li v-for="entry in entries" :key="(entry.workspaceId || '') + entry.id" @dragover.prevent @drop.prevent="dropTag($event, entry)">
            <input v-if="!entry.workspaceId || entry.workspaceId === active.id" v-model="selection"
                   type="checkbox" :value="entry.id" :aria-label="'选择 ' + entry.name">
            <button :aria-pressed="selected?.id === entry.id" @click="selectEntry(entry)"
                    @dblclick="openEntry(entry)" @keydown.enter.prevent="openEntry(entry)">
              <span aria-hidden="true">{{ entry.directory ? '📁' : entry.kind === 'link' ? '↗' : '▤' }}</span>
              {{ query ? entry.path : entry.name }}
              <small v-if="entry.workspaceName">{{ entry.workspaceName }}</small>
              <small v-if="entry.tags.length">{{ entry.tags.join(' · ') }}</small>
            </button>
          </li>
        </ul>
        <p v-if="!entries.length && !busy">这个位置没有匹配的条目。</p>
        <footer>
          <span>{{ total }} 项</span>
          <span v-if="selection.length">已选 {{ selection.length }} 项</span>
          <button v-if="offset" :disabled="busy" @click="page(Math.max(0, offset - 100))">上一页</button>
          <button v-if="nextOffset !== null" :disabled="busy" @click="page(nextOffset)">下一页</button>
        </footer>
        <JobPanel :workspace-id="active.id" @changed="run(load)" />
      </template>
      <p v-else>{{ active ? '工作空间暂不可用。' : '打开本地文件夹开始管理。' }}</p>
    </section>
    <aside v-if="selected" class="details" aria-label="条目详情">
      <h2>{{ selected.name }}</h2>
      <p v-if="selected.contentState === 'notDownloaded'">仅有元数据。在设备面板选择下载文件内容。</p>
      <button v-else :disabled="busy" @click="openEntry(selected)">打开</button>
      <div class="inline-controls">
        <button class="secondary" @click="planFileAction('move', selected.path)">重命名或移动</button>
        <button class="secondary" @click="planFileAction('copy', selected.path)">复制</button>
        <button class="secondary" @click="manage('recycle', '')">移到回收区</button>
      </div>
      <div v-if="selected.kind === 'link'" class="inline-controls">
        <button class="secondary" @click="addLink('file', true)">绑定文件</button>
        <button class="secondary" @click="addLink('directory', true)">绑定文件夹</button>
      </div>
      <ExternalLinkPanel v-if="active && selected.contentState !== 'notDownloaded'"
                         :key="active.id + selected.id + selected.kind + selected.revision" :workspace-id="active.id"
                         :entry-id="selected.id" :entry-path="selected.path" :kind="selected.kind"
                         :target-kind="selected.targetKind" :directory="directory" @changed="run(load)" />
      <h3>标签</h3>
      <button v-for="value in selected.tags" :key="value" :aria-label="'移除标签 ' + value" class="chip"
              :disabled="busy" draggable="true" @dragstart="$event.dataTransfer?.setData('application/x-tagfile-tag', value)"
              @click="bulk({ tag: value, remove: true })">{{ value }} ×</button>
      <form @submit.prevent="bulk({ tags: tag.split(/[,，]/), remove: false })">
        <input v-model="tag" aria-label="新标签" placeholder="多个标签用逗号隔开" required>
        <button :disabled="busy">添加</button>
      </form>
      <button v-if="selected.tags.length" class="secondary" @click="bulk({ clear: true })">清空标签</button>
      <h3>自定义字段</h3>
      <dl><template v-for="(value, name) in selected.fields" :key="name"><dt>{{ name }}</dt><dd>{{ value }}</dd></template></dl>
      <form @submit.prevent="saveField">
        <input v-model="fieldName" list="field-names" aria-label="字段名称" placeholder="字段名称" required>
        <datalist id="field-names"><option v-for="field in fields.filter(f => !f.archived)" :key="field.id" :value="field.name"></option></datalist>
        <input v-model="fieldValue" aria-label="字段值" placeholder="字段值">
        <button :disabled="busy">保存</button>
      </form>
      <button class="secondary" @click="bulk({ field: '状态', value: '完成' })">标记完成</button>
      <button v-if="lastEdit?.entryId === selected.id" class="secondary"
              @click="bulk({ undo: lastEdit?.operationId }, selected); lastEdit = null">撤销上次修改</button>
      <h3 v-if="preview">预览</h3>
      <pre v-if="preview">{{ preview }}</pre>
    </aside>
  </main>
</template>
