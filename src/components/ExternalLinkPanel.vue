<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { ArrowLeft, Close, Document, Folder, Link, Plus, Refresh, RefreshLeft, TopRight, Upload } from '@element-plus/icons-vue'
import { bridge } from '../services/bridge'
import { notify } from '../services/notify'

interface ExternalEntry { path: string; name: string; directory: boolean; size: number }
interface BrowsePage { name: string; entries: ExternalEntry[]; total: number; nextOffset: number | null; skipped: string[]; offline: boolean }
interface MigrationPlan { name: string; files: number; bytes: number; directories: number; skipped: string[]; collision: boolean }
interface Original { name: string; state: string; canRecover: boolean; skipped: string[] }
const props = defineProps<{ workspaceId: string; entryId: string; entryPath: string; kind: string;
                           targetKind?: string | null; directory: string; openRequest: number }>()
const emit = defineEmits<{ changed: [] }>()
const folder = ref('')
const page = ref<BrowsePage | null>(null)
const offset = ref(0)
const pageSize = 40
const current = ref<ExternalEntry | null>(null)
const text = ref<string | null>(null)
const destination = ref(props.entryPath.replace(/\.taglink$/i, ''))
const plan = ref<MigrationPlan | null>(null)
const original = ref<Original | null>(null)
const confirming = ref(false)
const busy = ref(false)
const previewFailed = ref(false)
const opening = ref(false)

function request<T>(command: string, args: Record<string, unknown> = {}) {
  return bridge.invoke<T>(command, { scope: 'active', workspaceId: props.workspaceId, entryId: props.entryId, ...args },
    { timeoutMs: 180_000 })
}

async function run(work: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  try { await work() }
  catch { notify('error', '无法完成操作。请核对链接绑定、文件状态及目标位置。') }
  finally { busy.value = false }
}

function browse(path = '', start = 0) {
  return run(async () => {
    page.value = await request<BrowsePage>('links.browse', { path, offset: start, limit: pageSize })
    folder.value = path
    offset.value = start
    current.value = null
    text.value = null
  })
}

function select(row: ExternalEntry) {
  if (row.directory || page.value?.offline) return
  return run(async () => {
    current.value = row
    text.value = null
    previewFailed.value = false
    try {
      text.value = (await request<{ text: string | null }>('links.previewChild', { path: row.path })).text
    } catch (failure) {
      previewFailed.value = true
      throw failure
    }
  })
}

async function openRow(row: ExternalEntry) {
  if (row.directory) {
    if (row.path !== folder.value) await browse(row.path)
    return
  }
  if (page.value?.offline || opening.value) return
  opening.value = true
  try { await request('links.openChild', { path: row.path }) }
  catch { notify('error', '无法打开外部文件。请核对链接绑定及文件是否存在。') }
  finally { opening.value = false }
}

function sizeLabel(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toLocaleString(undefined, { maximumFractionDigits: 1 })} KB`
  return `${(bytes / 1024 ** 2).toLocaleString(undefined, { maximumFractionDigits: 1 })} MB`
}

function addChild(row: ExternalEntry) {
  return run(async () => {
    await request('links.addChild', { path: row.path, directory: props.directory, operationId: crypto.randomUUID() })
    notify('success', '已在当前文件夹创建独立链接。')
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
    notify('success', '迁入任务已提交。')
    emit('changed')
  })
}

function manageOriginal(action: 'move' | 'restore') {
  return run(async () => {
    original.value = await request<Original>('links.original', { action })
    confirming.value = false
    notify('success', action === 'restore' ? '原件已恢复。' : '原件已移至可恢复位置。')
  })
}

onMounted(async () => {
  if (props.kind !== 'link') {
    await run(async () => {
      const result = await request<{ original: Original | null }>('links.original', { action: 'status' })
      original.value = result.original
    })
  }
})
watch(() => props.openRequest, request => {
  if (request && props.kind === 'link' && props.targetKind === 'directory') void browse()
}, { immediate: true })
</script>

<template>
  <section v-if="kind === 'link' || original" aria-label="外部条目" :aria-busy="busy">
    <el-card shadow="never">
      <template #header>
        <el-space :size="8">
          <el-icon><component :is="kind === 'link' ? Link : Upload" /></el-icon>
          <strong>{{ kind === 'link' ? '外部链接' : '迁入的外部原件' }}</strong>
          <el-text v-if="original" type="info">{{ original.name }}</el-text>
        </el-space>
      </template>

      <div class="linked-stack">
        <template v-if="kind === 'link'">
          <div v-if="targetKind === 'directory' && !page">
            <el-button :icon="Folder" :loading="busy" @click="browse()">展开外部目录</el-button>
          </div>
          <section v-if="page" class="linked-stack" aria-label="外部目录内容">
            <el-alert v-if="page.offline" title="外部目录不可用，正在浏览保存的结构。连接原目录后可打开文件。"
                      type="info" :closable="false" show-icon />
            <div class="linked-toolbar">
              <el-space :size="8" wrap>
                <el-button v-if="folder" :icon="ArrowLeft" title="上一级" aria-label="上一级" :disabled="busy"
                           @click="browse(folder.split('/').slice(0, -1).join('/'))" />
                <strong :title="folder || page.name">{{ folder || page.name }}</strong>
                <el-tag type="info">{{ page.total }} 项</el-tag>
              </el-space>
              <el-space :size="4">
                <el-button :icon="Refresh" title="刷新外部目录" aria-label="刷新外部目录" :disabled="busy"
                           @click="browse(folder, offset)" />
                <el-button :icon="Close" title="收起外部目录" aria-label="收起外部目录" :disabled="busy"
                           @click="page = null; current = null" />
              </el-space>
            </div>
            <div class="linked-stack">
              <div class="linked-stack">
                <el-table :data="page.entries" row-key="path" max-height="240" empty-text="此外部文件夹中没有可浏览的条目"
                          @row-dblclick="row => openRow(row as ExternalEntry)">
                  <el-table-column label="名称" min-width="140">
                    <template #default="{ row }">
                      <el-button text :icon="row.directory ? Folder : Document" :title="row.name"
                                 :type="current?.path === row.path ? 'primary' : 'default'"
                                 :aria-pressed="row.directory ? undefined : current?.path === row.path"
                                 class="linked-entry" @click="select(row as ExternalEntry)"
                                 @keydown.enter.prevent="openRow(row as ExternalEntry)">
                        {{ row.name }}{{ row.directory ? '/' : '' }}
                      </el-button>
                    </template>
                  </el-table-column>
                  <el-table-column label="大小" width="84" align="right">
                    <template #default="{ row }">{{ row.directory ? '—' : sizeLabel(row.size) }}</template>
                  </el-table-column>
                  <el-table-column width="52" align="right">
                    <template #default="{ row }">
                      <el-button :icon="Plus" text title="加为独立链接" :disabled="busy || page.offline"
                                 :aria-label="'将 ' + row.name + ' 加为独立链接'" @click="addChild(row as ExternalEntry)" />
                    </template>
                  </el-table-column>
                </el-table>
                <el-pagination v-if="page.total > pageSize || offset > 0" aria-label="外部目录分页" layout="prev, pager, next"
                               :page-size="pageSize" :pager-count="5" :total="page.total" :disabled="busy"
                               :current-page="offset / pageSize + 1"
                               @update:current-page="browse(folder, ($event - 1) * pageSize)" />
                <el-collapse v-if="page.skipped.length">
                  <el-collapse-item :title="'已跳过 ' + page.skipped.length + ' 项'">
                    <el-text type="info">{{ page.skipped.join('、') }}</el-text>
                  </el-collapse-item>
                </el-collapse>
              </div>
              <el-card v-if="current" shadow="never" aria-label="外部文件详情">
                <template #header>
                  <div class="linked-toolbar">
                    <strong :title="current.name">{{ current.name }}</strong>
                    <el-button :icon="TopRight" title="打开外部文件" aria-label="打开外部文件" :disabled="busy"
                               @click="openRow(current)" />
                  </div>
                </template>
                <pre v-if="text !== null" class="linked-preview">{{ text }}</pre>
                <el-text v-else-if="busy" type="info" role="status">正在读取预览</el-text>
                <el-text v-else-if="!busy && !previewFailed" type="info">此文件未提供文本预览。</el-text>
              </el-card>
            </div>
          </section>

          <el-collapse>
            <el-collapse-item title="迁入空间" name="migration">
              <div class="linked-stack">
                <el-form label-position="top" @submit.prevent="previewMigration">
                  <el-form-item label="空间内目标路径" required>
                    <el-input v-model="destination" @input="plan = null" required />
                  </el-form-item>
                  <el-button native-type="submit" :disabled="busy || !destination.trim()">检查迁入内容</el-button>
                </el-form>
                <section v-if="plan" class="linked-stack" aria-label="迁入预览">
                  <el-descriptions :title="plan.name" :column="3" direction="vertical" border>
                    <el-descriptions-item label="文件">{{ plan.files }}</el-descriptions-item>
                    <el-descriptions-item label="文件夹">{{ plan.directories }}</el-descriptions-item>
                    <el-descriptions-item label="大小">
                      <el-text :title="plan.bytes.toLocaleString() + ' 字节'">{{ sizeLabel(plan.bytes) }}</el-text>
                    </el-descriptions-item>
                  </el-descriptions>
                  <el-collapse v-if="plan.skipped.length">
                    <el-collapse-item :title="'将跳过 ' + plan.skipped.length + ' 项'">
                      <el-text type="info">{{ plan.skipped.join('、') }}</el-text>
                    </el-collapse-item>
                  </el-collapse>
                  <el-alert v-if="plan.collision" title="目标位置已存在，请更换路径。" type="warning" show-icon :closable="false" />
                  <div>
                    <el-button type="primary" :disabled="busy || plan.collision" @click="materialize">迁入并保留原件</el-button>
                  </div>
                </section>
              </div>
            </el-collapse-item>
          </el-collapse>
        </template>
        <template v-else-if="original">
          <el-alert v-if="original.skipped.length" title="迁入时跳过了部分内容，原件继续保留在原位。"
                    type="info" show-icon :closable="false" />
          <div v-else-if="original.state === 'retained'">
            <el-button :icon="RefreshLeft" :disabled="busy" @click="manageOriginal('restore')">恢复到原位置</el-button>
          </div>
          <div v-else-if="!confirming">
            <el-button :disabled="busy" @click="confirming = true">移至可恢复位置</el-button>
          </div>
          <div v-if="confirming" class="linked-stack">
            <el-alert title="核对原件和空间副本后，将外部原件移到同盘恢复位置。" type="warning" show-icon :closable="false" />
            <el-space wrap>
              <el-button type="warning" :disabled="busy" @click="manageOriginal('move')">确认移动原件</el-button>
              <el-button :disabled="busy" @click="confirming = false">取消</el-button>
            </el-space>
          </div>
        </template>
      </div>
    </el-card>
  </section>
</template>

<style scoped>
.linked-stack { --el-card-padding: 12px; display: grid; gap: 8px; min-width: 0; }
.linked-toolbar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; }
.linked-toolbar strong { overflow-wrap: anywhere; }
.linked-entry { max-width: 100%; }
.linked-entry :deep(span) { min-width: 0; overflow: hidden; text-overflow: ellipsis; }
.linked-preview {
  max-height: 224px;
  margin: 0;
  overflow: auto;
  color: var(--el-text-color-primary);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
</style>
