<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { bridge } from './bridge'

interface ExternalEntry { path: string; name: string; directory: boolean; size: number }
interface BrowsePage { name: string; entries: ExternalEntry[]; total: number; nextOffset: number | null; skipped: string[] }
interface MigrationPlan { name: string; files: number; bytes: number; directories: number; skipped: string[]; collision: boolean }
interface Original { name: string; state: string; canRecover: boolean; skipped: string[] }
const props = defineProps<{ workspaceId: string; entryId: string; entryPath: string; kind: string;
                           targetKind?: string | null; directory: string }>()
const emit = defineEmits<{ changed: [] }>()
const folder = ref('')
const page = ref<BrowsePage | null>(null)
const offset = ref(0)
const current = ref<ExternalEntry | null>(null)
const text = ref<string | null>(null)
const destination = ref(props.entryPath.replace(/\.taglink$/i, ''))
const plan = ref<MigrationPlan | null>(null)
const original = ref<Original | null>(null)
const confirming = ref(false)
const busy = ref(false)
const error = ref('')
const notice = ref('')

function request<T>(command: string, args: Record<string, unknown> = {}) {
  return bridge.invoke<T>(command, { scope: 'active', workspaceId: props.workspaceId, entryId: props.entryId, ...args },
    { timeoutMs: 180_000 })
}

async function run(work: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try { await work() }
  catch { error.value = '无法完成操作。请核对链接绑定、文件状态及目标位置。' }
  finally { busy.value = false }
}

function browse(path = '', start = 0) {
  return run(async () => {
    page.value = await request<BrowsePage>('links.browse', { path, offset: start, limit: 40 })
    folder.value = path
    offset.value = start
    current.value = null
    text.value = null
  })
}

function select(row: ExternalEntry) {
  if (row.directory) return browse(row.path)
  return run(async () => {
    current.value = row
    text.value = (await request<{ text: string | null }>('links.previewChild', { path: row.path })).text
  })
}

function addChild(row: ExternalEntry) {
  return run(async () => {
    await request('links.addChild', { path: row.path, directory: props.directory, operationId: crypto.randomUUID() })
    notice.value = '已在当前文件夹创建独立链接。'
    emit('changed')
  })
}

function previewMigration() {
  return run(async () => {
    plan.value = await request<MigrationPlan>('links.planMigration', { path: destination.value })
  })
}

function materialize() {
  if (!plan.value || plan.value.collision) return
  return run(async () => {
    await request('links.materialize', { path: destination.value, operationId: crypto.randomUUID() })
    plan.value = null
    notice.value = '迁入任务已提交。'
    emit('changed')
  })
}

function manageOriginal(action: 'move' | 'restore') {
  return run(async () => {
    original.value = await request<Original>('links.original', { action })
    confirming.value = false
  })
}

onMounted(async () => {
  if (props.kind !== 'link') {
    await run(async () => { original.value = await request<Original | null>('links.original', { action: 'status' }) })
  }
})
</script>

<template>
  <section v-if="kind === 'link' || original" aria-label="外部条目">
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="notice" aria-live="polite">{{ notice }}</p>
    <template v-if="kind === 'link'">
      <button v-if="targetKind === 'directory' && !page" class="secondary" :disabled="busy"
              @click="browse()">展开外部目录</button>
      <section v-if="page" aria-label="外部目录内容">
        <p>{{ folder || page.name }} · {{ page.total }} 项</p>
        <div class="inline-controls">
          <button v-if="folder" class="secondary" :disabled="busy" @click="browse(folder.split('/').slice(0, -1).join('/'))">上一级</button>
          <button class="secondary" :disabled="busy" @click="browse(folder, offset)">刷新</button>
          <button class="secondary" :disabled="busy" @click="page = null; current = null">收起</button>
        </div>
        <ul><li v-for="row in page.entries" :key="row.path" class="external-item">
          <button class="secondary" :disabled="busy" @click="select(row)">{{ row.name }}{{ row.directory ? '/' : '' }}</button>
          <button class="secondary" :disabled="busy" @click="addChild(row)" :aria-label="'将 ' + row.name + ' 加为独立链接'">加为链接</button>
        </li></ul>
        <small v-if="page.skipped.length">跳过 {{ page.skipped.join('、') }}</small>
        <button v-if="offset" class="secondary" :disabled="busy" @click="browse(folder, Math.max(0, offset - 40))">上一页</button>
        <button v-if="page.nextOffset !== null" class="secondary" :disabled="busy" @click="browse(folder, page.nextOffset)">下一页</button>
        <section v-if="current" aria-label="外部文件详情">
          <p>{{ current.name }}</p>
          <button :disabled="busy" @click="run(async () => { await request('links.openChild', { path: current?.path }) })">打开外部文件</button>
          <pre v-if="text !== null">{{ text }}</pre>
        </section>
      </section>
      <details><summary>迁入空间</summary>
        <form @submit.prevent="previewMigration">
          <label>空间内目标路径 <input v-model="destination" required @input="plan = null"></label>
          <button :disabled="busy">检查迁入内容</button>
        </form>
        <div v-if="plan">
          <p>{{ plan.files }} 个文件 · {{ plan.bytes.toLocaleString() }} 字节</p>
          <p v-if="plan.skipped.length">跳过 {{ plan.skipped.join('、') }}</p>
          <p v-if="plan.collision" role="alert">目标位置已存在，请更换路径。</p>
          <button :disabled="busy || plan.collision" @click="materialize">迁入并保留原件</button>
        </div>
      </details>
    </template>
    <template v-else-if="original">
      <h3>迁入的外部原件</h3>
      <p>{{ original.name }}</p>
      <p v-if="original.skipped.length">迁入时跳过了部分内容，原件继续保留在原位。</p>
      <button v-else-if="original.state === 'retained'" class="secondary" :disabled="busy" @click="manageOriginal('restore')">恢复到原位置</button>
      <button v-else-if="!confirming" class="secondary" :disabled="busy" @click="confirming = true">移至可恢复位置</button>
      <div v-if="confirming">
        <p>核对原件和空间副本后，将外部原件移到同盘恢复位置。</p>
        <button :disabled="busy" @click="manageOriginal('move')">确认移动原件</button>
        <button class="secondary" @click="confirming = false">取消</button>
      </div>
    </template>
  </section>
</template>
