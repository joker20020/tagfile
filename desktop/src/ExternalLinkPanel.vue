<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { bridge } from './bridge'
import Icon from './Icon.vue'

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
    text.value = null
    text.value = (await request<{ text: string | null }>('links.previewChild', { path: row.path })).text
  })
}

function sizeLabel(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toLocaleString(undefined, { maximumFractionDigits: 1 })} KB`
  return `${(bytes / 1024 ** 2).toLocaleString(undefined, { maximumFractionDigits: 1 })} MB`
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
  <section v-if="kind === 'link' || original" class="linked-panel" aria-label="外部条目" :aria-busy="busy">
    <div class="linked-heading">
      <span class="linked-symbol"><Icon :name="kind === 'link' ? 'link' : 'upload'" /></span>
      <div>
        <h3>{{ kind === 'link' ? '外部链接' : '迁入的外部原件' }}</h3>
        <p v-if="kind === 'link'">{{ targetKind === 'directory' ? '指向工作空间外的文件夹' : '指向工作空间外的文件' }}</p>
        <p v-else-if="original">{{ original.name }}</p>
      </div>
    </div>
    <p v-if="error" class="link-message link-error" role="alert"><Icon name="alert" />{{ error }}</p>
    <p v-if="notice" class="link-message link-notice" role="status"><Icon name="check" />{{ notice }}</p>
    <template v-if="kind === 'link'">
      <button v-if="targetKind === 'directory' && !page" class="secondary browse-link" :disabled="busy"
              @click="browse()"><Icon name="folder" /><span>展开外部目录</span><Icon name="chevron-right" /></button>
      <section v-if="page" class="link-browser" aria-label="外部目录内容">
        <div class="link-browser-header">
          <button v-if="folder" class="secondary link-icon-button" title="上一级" aria-label="上一级" :disabled="busy"
                  @click="browse(folder.split('/').slice(0, -1).join('/'))"><Icon name="arrow-left" /></button>
          <div class="link-location">
            <strong :title="folder || page.name">{{ folder || page.name }}</strong>
            <span>{{ page.total }} 项</span>
          </div>
          <button class="secondary link-icon-button" title="刷新外部目录" aria-label="刷新外部目录" :disabled="busy"
                  @click="browse(folder, offset)"><Icon name="refresh" /></button>
          <button class="secondary link-icon-button" title="收起外部目录" aria-label="收起外部目录" :disabled="busy"
                  @click="page = null; current = null"><Icon name="close" /></button>
        </div>
        <ul v-if="page.entries.length" class="link-entries">
          <li v-for="row in page.entries" :key="row.path" class="external-item">
            <button class="secondary external-item-open" :disabled="busy" :title="row.name"
                    :aria-pressed="row.directory ? undefined : current?.path === row.path" @click="select(row)">
              <Icon :name="row.directory ? 'folder' : 'file'" /><span>{{ row.name }}{{ row.directory ? '/' : '' }}</span>
            </button>
            <button class="secondary link-icon-button" title="加为独立链接" :disabled="busy" @click="addChild(row)"
                    :aria-label="'将 ' + row.name + ' 加为独立链接'"><Icon name="plus" /></button>
          </li>
        </ul>
        <p v-else class="link-empty">此外部文件夹中没有可浏览的条目。</p>
        <details v-if="page.skipped.length" class="skip-list">
          <summary>已跳过 {{ page.skipped.length }} 项</summary>
          <p>{{ page.skipped.join('、') }}</p>
        </details>
        <div v-if="offset || page.nextOffset !== null" class="link-pagination">
          <button v-if="offset" class="secondary" :disabled="busy" @click="browse(folder, Math.max(0, offset - 40))"><Icon name="arrow-left" />上一页</button>
          <button v-if="page.nextOffset !== null" class="secondary" :disabled="busy" @click="browse(folder, page.nextOffset)">下一页<Icon name="arrow-right" /></button>
        </div>
        <section v-if="current" class="linked-preview" aria-label="外部文件详情">
          <div class="linked-preview-heading">
            <div class="link-location"><strong :title="current.name">{{ current.name }}</strong><span>{{ sizeLabel(current.size) }}</span></div>
            <button class="secondary link-icon-button" title="打开外部文件" aria-label="打开外部文件" :disabled="busy"
                    @click="run(async () => { await request('links.openChild', { path: current?.path }) })"><Icon name="external" /></button>
          </div>
          <pre v-if="text !== null">{{ text }}</pre>
          <p v-else-if="!busy && !error" class="link-empty">此文件未提供文本预览。</p>
        </section>
      </section>
      <details class="migration-panel">
        <summary><Icon name="upload" /><span>迁入空间</span><Icon name="chevron-down" /></summary>
        <div class="migration-body">
          <form class="migration-form" @submit.prevent="previewMigration">
            <label>空间内目标路径<input v-model="destination" required @input="plan = null"></label>
            <button class="secondary" :disabled="busy">检查迁入内容</button>
          </form>
          <section v-if="plan" class="migration-review" aria-label="迁入预览">
            <h4>{{ plan.name }}</h4>
            <dl class="migration-facts">
              <div><dt>文件</dt><dd>{{ plan.files }}</dd></div>
              <div><dt>文件夹</dt><dd>{{ plan.directories }}</dd></div>
              <div><dt>大小</dt><dd :title="`${plan.bytes.toLocaleString()} 字节`">{{ sizeLabel(plan.bytes) }}</dd></div>
            </dl>
            <details v-if="plan.skipped.length" class="skip-list">
              <summary>将跳过 {{ plan.skipped.length }} 项</summary>
              <p>{{ plan.skipped.join('、') }}</p>
            </details>
            <p v-if="plan.collision" class="link-message link-error" role="alert"><Icon name="alert" />目标位置已存在，请更换路径。</p>
            <button :disabled="busy || plan.collision" @click="materialize">迁入并保留原件</button>
          </section>
        </div>
      </details>
    </template>
    <template v-else-if="original">
      <p v-if="original.skipped.length" class="link-message"><Icon name="info" />迁入时跳过了部分内容，原件继续保留在原位。</p>
      <button v-else-if="original.state === 'retained'" class="secondary" :disabled="busy" @click="manageOriginal('restore')"><Icon name="undo" />恢复到原位置</button>
      <button v-else-if="!confirming" class="secondary" :disabled="busy" @click="confirming = true">移至可恢复位置</button>
      <div v-if="confirming" class="migration-review">
        <p>核对原件和空间副本后，将外部原件移到同盘恢复位置。</p>
        <div class="link-actions">
          <button :disabled="busy" @click="manageOriginal('move')">确认移动原件</button>
          <button class="secondary" :disabled="busy" @click="confirming = false">取消</button>
        </div>
      </div>
    </template>
  </section>
</template>

<style scoped>
.linked-panel {
  display: grid;
  gap: 8px;
  min-width: 0;
}

.linked-heading, .link-browser-header, .linked-preview-heading, .external-item {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.linked-heading > div { min-width: 0; }
.linked-symbol {
  display: grid;
  flex: 0 0 34px;
  height: 34px;
  place-items: center;
  border-radius: 9px;
  color: var(--accent-ink);
  background: var(--accent-soft);
}

.linked-heading h3, .migration-review h4 { margin: 0; color: var(--ink); font-size: .875rem; }
.linked-heading p { margin: 1px 0 0; color: var(--muted); font-size: .75rem; overflow-wrap: anywhere; }
.linked-panel button, .link-location { min-width: 0; }
.linked-panel button { display: inline-flex; align-items: center; justify-content: center; gap: 6px; }
.linked-panel button :deep(svg), .migration-panel summary :deep(svg) { flex: 0 0 auto; width: 15px; height: 15px; }
.linked-panel > button { justify-self: start; }
.linked-panel .browse-link { justify-self: stretch; }
.browse-link span, .migration-panel summary span { flex: 1; text-align: start; }

.link-browser, .migration-panel {
  min-width: 0;
  overflow: hidden;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--surface);
}

.link-browser-header { padding: 7px; background: var(--tint); border-bottom: 1px solid var(--line); }
.link-location { display: grid; flex: 1; gap: 1px; }
.link-location strong { overflow: hidden; color: var(--ink); font-size: .8125rem; text-overflow: ellipsis; white-space: nowrap; }
.link-location > span { color: var(--muted); font-size: .6875rem; }

.linked-panel .link-icon-button {
  flex: 0 0 30px;
  width: 30px;
  min-height: 30px;
  padding: 0;
  border-color: transparent;
  background: transparent;
  color: var(--muted);
}
.linked-panel .link-icon-button:not(:disabled):hover { background: var(--accent-soft); color: var(--accent-ink); }
.link-entries { max-height: min(240px, 38vh); margin: 0; padding: 4px; overflow: auto; list-style: none; }
.external-item { gap: 2px; margin: 0; }
.linked-panel .external-item-open {
  justify-content: start;
  flex: 1;
  min-height: 32px;
  padding: 4px 7px;
  border-color: transparent;
  background: transparent;
  color: var(--ink);
  font-size: .75rem;
}
.external-item-open span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.external-item-open :deep(svg) { color: var(--accent); }
.linked-panel .external-item-open[aria-pressed="true"], .linked-panel .external-item-open:not(:disabled):hover {
  color: var(--accent-ink);
  background: var(--accent-soft);
}

.link-empty { margin: 0; padding: 9px 10px; color: var(--muted); font-size: .75rem; }
.link-pagination, .link-actions { display: flex; flex-wrap: wrap; gap: 6px; }
.link-pagination { padding: 5px 7px; border-top: 1px solid var(--line); }
.link-pagination button { min-height: 30px; padding-block: 3px; font-size: .75rem; }
.linked-preview { margin: 0; padding: 8px; border-top: 1px solid var(--line); background: var(--tint); }
.linked-preview pre { max-height: 128px; margin: 6px 0 0; padding: 8px; border: 1px solid var(--line); border-radius: 6px; background: var(--surface); color: var(--ink); font-size: .75rem; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; }
.linked-preview .link-empty { padding: 5px 0 2px; }

.migration-panel > summary {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 8px 9px;
  color: var(--ink);
  font-size: .8125rem;
  font-weight: 600;
  cursor: pointer;
  list-style: none;
}
.migration-panel > summary::-webkit-details-marker { display: none; }
.migration-panel > summary > :deep(svg) { color: var(--accent); }
.migration-panel[open] > summary > :deep(svg:last-child) { transform: rotate(180deg); }
.migration-body { display: grid; gap: 8px; padding: 9px; border-top: 1px solid var(--line); }
.migration-form, .migration-form label { display: grid; gap: 6px; min-width: 0; margin: 0; }
.migration-form label { color: var(--muted); font-size: .75rem; }
.migration-form input { width: 100%; font-size: .8125rem; }
.migration-form button { justify-self: start; }
.migration-review { display: grid; gap: 8px; padding: 9px; border: 1px solid var(--line); border-radius: 8px; background: var(--tint); overflow-wrap: anywhere; }
.migration-review > p { margin: 0; font-size: .75rem; }
.migration-facts { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px; margin: 0; }
.migration-facts > div { padding: 5px; border-radius: 6px; background: var(--surface); }
.migration-facts dt { color: var(--muted); font-size: .6875rem; }
.migration-facts dd { color: var(--ink); font-size: .75rem; font-weight: 650; margin: 0; }
.skip-list { padding: 5px 8px; color: var(--muted); font-size: .75rem; overflow-wrap: anywhere; }
.skip-list p { margin: 4px 0 0; }

.link-message { display: flex; gap: 6px; align-items: flex-start; margin: 0; padding: 7px; border-radius: 7px; color: var(--muted); background: var(--tint); font-size: .75rem; }
.link-message :deep(svg) { flex: 0 0 15px; width: 15px; height: 15px; margin-top: 1px; }
.linked-panel .link-error { color: var(--danger); }
.linked-panel .link-notice { color: var(--accent-ink); background: var(--accent-soft); }
</style>
