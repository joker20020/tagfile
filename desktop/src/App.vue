<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { bridge } from './bridge'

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
  fields: Record<string, string>
}
interface Page {
  entries: Entry[]
  total: number
  nextOffset: number | null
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
  const page = await bridge.invoke<Page>('entries.list', {
    scope: 'active', workspaceId: active.value.id, directory: directory.value,
    query: query.value, offset: offset.value, limit: 100,
  }, { timeoutMs: 30_000 })
  if (version !== loadVersion) return
  entries.value = page.entries
  total.value = page.total
  nextOffset.value = page.nextOffset
}

async function show(space: Space | null) {
  ++loadVersion
  active.value = space
  directory.value = space?.directory ?? ''
  query.value = ''
  entries.value = []
  selected.value = null
  preview.value = ''
  offset.value = 0
  nextOffset.value = null
  total.value = 0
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

async function navigate(path: string) {
  await run(async () => {
    directory.value = path
    query.value = ''
    offset.value = 0
    selected.value = null
    await load()
  })
}

async function selectEntry(entry: Entry) {
  await run(async () => {
    selected.value = entry
    preview.value = ''
    if (!entry.directory) {
      const result = await bridge.invoke<{ text: string | null }>('entries.preview', {
        scope: 'active', workspaceId: active.value?.id, entryId: entry.id,
      })
      preview.value = result.text ?? ''
    }
  })
}

async function openEntry(entry: Entry) {
  if (entry.directory) {
    await navigate(entry.path)
  } else {
    await run(async () => {
      await bridge.invoke('entries.open', { scope: 'active', workspaceId: active.value?.id, entryId: entry.id })
    })
  }
}

async function edit(command: string, data: Record<string, unknown>) {
  const entry = selected.value
  const workspace = active.value
  if (!entry || !workspace) return
  await run(async () => {
    const updated = await bridge.invoke<Entry>(command, {
      scope: 'active', workspaceId: workspace.id, entryId: entry.id,
      expectedRevision: entry.revision, operationId: crypto.randomUUID(), ...data,
    })
    selected.value = updated
    await load()
  })
}

async function page(at: number) {
  await run(async () => {
    offset.value = at
    await load()
  })
}

onMounted(() => run(async () => show(await getSpaces())))
</script>

<template>
  <header>
    <h1>Tagfile</h1>
    <button id="choose-folder" :disabled="busy" @click="chooseFolder">打开文件夹</button>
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
            <button class="secondary" :disabled="busy" @click="navigate(folder.path)">{{ folder.name }}</button>
          </li>
        </ul>
      </template>
    </aside>
    <section class="browser" aria-label="文件">
      <p v-if="error" role="alert">{{ error }}</p>
      <template v-if="active?.available">
        <h2 id="active-folder">{{ active.path }}</h2>
        <p v-if="directory" class="path">{{ directory }}</p>
        <div class="toolbar">
          <button v-if="directory" :disabled="busy" @click="navigate(directory.split('/').slice(0, -1).join('/'))">上一级</button>
          <form @submit.prevent="page(0)">
            <input v-model="query" aria-label="搜索文件" placeholder="搜索文件、标签或字段">
            <button :disabled="busy">搜索</button>
          </form>
          <button :disabled="busy" @click="page(offset)">刷新</button>
          <button @click="layout = layout === 'list' ? 'grid' : 'list'">{{ layout === 'list' ? '网格' : '列表' }}</button>
        </div>
        <ul :class="['entries', layout]">
          <li v-for="entry in entries" :key="entry.id">
            <button :aria-pressed="selected?.id === entry.id" @click="selectEntry(entry)"
                    @dblclick="openEntry(entry)" @keydown.enter.prevent="openEntry(entry)">
              <span aria-hidden="true">{{ entry.directory ? '📁' : '▤' }}</span>
              {{ query ? entry.path : entry.name }}
              <small v-if="entry.tags.length">{{ entry.tags.join(' · ') }}</small>
            </button>
          </li>
        </ul>
        <p v-if="!entries.length && !busy">这个位置没有匹配的条目。</p>
        <footer>
          <span>{{ total }} 项</span>
          <button v-if="offset" :disabled="busy" @click="page(Math.max(0, offset - 100))">上一页</button>
          <button v-if="nextOffset !== null" :disabled="busy" @click="page(nextOffset)">下一页</button>
        </footer>
      </template>
      <p v-else>{{ active ? '工作空间暂不可用。' : '打开本地文件夹开始管理。' }}</p>
    </section>
    <aside v-if="selected" class="details" aria-label="条目详情">
      <h2>{{ selected.name }}</h2>
      <button :disabled="busy" @click="openEntry(selected)">打开</button>
      <h3>标签</h3>
      <button v-for="value in selected.tags" :key="value" :aria-label="'移除标签 ' + value" class="chip"
              :disabled="busy" @click="edit('tags.apply', { tag: value, remove: true })">{{ value }} ×</button>
      <form @submit.prevent="edit('tags.apply', { tag, remove: false })">
        <input v-model="tag" aria-label="新标签" placeholder="新标签" required>
        <button :disabled="busy">添加</button>
      </form>
      <h3>自定义字段</h3>
      <dl><template v-for="(value, name) in selected.fields" :key="name"><dt>{{ name }}</dt><dd>{{ value }}</dd></template></dl>
      <form @submit.prevent="edit('fields.set', { name: fieldName, value: fieldValue })">
        <input v-model="fieldName" aria-label="字段名称" placeholder="字段名称" required>
        <input v-model="fieldValue" aria-label="字段值" placeholder="字段值">
        <button :disabled="busy">保存</button>
      </form>
      <h3 v-if="preview">预览</h3>
      <pre v-if="preview">{{ preview }}</pre>
    </aside>
  </main>
</template>
