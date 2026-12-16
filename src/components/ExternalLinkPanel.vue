<script setup lang="ts">
import SectionPanel from '@/components/desktop/SectionPanel.vue'
import EmptyState from '@/components/desktop/EmptyState.vue'
import Notice from '@/components/desktop/Notice.vue'
import Disclosure from '@/components/desktop/Disclosure.vue'
import Pager from '@/components/desktop/Pager.vue'
import { Accordion } from '@/components/ui/accordion'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { onMounted, ref, watch } from 'vue'
import {
  ArrowUp as ArrowLeft,
  X as Close,
  File as Document,
  Folder,
  Link,
  Plus,
  RefreshCw as Refresh,
  Undo2 as RefreshLeft,
  ArrowUpRight as TopRight,
  Upload,
} from '@lucide/vue'
import { workspaceCommand } from '../services/workspace'
import { notify } from '../services/notify'

interface ExternalEntry {
  path: string
  name: string
  directory: boolean
  size: number
}
interface BrowsePage {
  name: string
  entries: ExternalEntry[]
  total: number
  nextOffset: number | null
  skipped: string[]
  offline: boolean
}
interface MigrationPlan {
  name: string
  files: number
  bytes: number
  directories: number
  skipped: string[]
  collision: boolean
}
interface Original {
  name: string
  state: string
  canRecover: boolean
  skipped: string[]
}
const props = defineProps<{
  workspaceId: string
  entryId: string
  entryPath: string
  kind: string
  targetKind?: string | null
  directory: string
  openRequest: number
}>()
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
  return workspaceCommand<T>(props.workspaceId, command, { entryId: props.entryId, ...args })
}

async function run(work: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  try {
    await work()
  } catch {
    notify('error', '无法完成操作。请核对链接绑定、文件状态及目标位置。')
  } finally {
    busy.value = false
  }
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
  try {
    await request('links.openChild', { path: row.path })
  } catch {
    notify('error', '无法打开外部文件。请核对链接绑定及文件是否存在。')
  } finally {
    opening.value = false
  }
}

function sizeLabel(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toLocaleString(undefined, { maximumFractionDigits: 1 })} KB`
  return `${(bytes / 1024 ** 2).toLocaleString(undefined, { maximumFractionDigits: 1 })} MB`
}

function addChild(row: ExternalEntry) {
  return run(async () => {
    await request('links.addChild', {
      path: row.path,
      directory: props.directory,
      operationId: crypto.randomUUID(),
    })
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
watch(
  () => props.openRequest,
  (request) => {
    if (request && props.kind === 'link' && props.targetKind === 'directory') void browse()
  },
  { immediate: true },
)
</script>

<template>
  <section v-if="kind === 'link' || original" aria-label="外部条目" :aria-busy="busy">
    <SectionPanel>
      <template #header>
        <div class="flex items-center flex-wrap gap-2">
          <span class="glyph"><component :is="kind === 'link' ? Link : Upload" /></span>
          <strong>{{ kind === 'link' ? '外部链接' : '迁入的外部原件' }}</strong>
          <span class="text-muted-foreground" v-if="original">{{ original.name }}</span>
        </div>
      </template>

      <div class="linked-stack">
        <template v-if="kind === 'link'">
          <div v-if="targetKind === 'directory' && !page">
            <Button type="button" size="sm" variant="outline" :loading="busy" @click="browse()">
              <Folder />
              展开外部目录
            </Button>
          </div>
          <section v-if="page" class="linked-stack" aria-label="外部目录内容">
            <Notice
              v-if="page.offline"
              title="外部目录不可用，正在浏览保存的结构。连接原目录后可打开文件。"
              tone="info"
            />
            <div class="linked-toolbar">
              <div class="flex items-center flex-wrap gap-2">
                <Button
                  type="button"
                  size="icon-sm"
                  variant="outline"
                  v-if="folder"
                  title="上一级"
                  aria-label="上一级"
                  :disabled="busy"
                  @click="browse(folder.split('/').slice(0, -1).join('/'))"
                >
                  <ArrowLeft />
                </Button>
                <strong :title="folder || page.name">{{ folder || page.name }}</strong>
                <Badge variant="secondary" data-tone="info">{{ page.total }} 项</Badge>
              </div>
              <div class="flex items-center flex-wrap gap-2">
                <Button
                  type="button"
                  size="icon-sm"
                  variant="outline"
                  title="刷新外部目录"
                  aria-label="刷新外部目录"
                  :disabled="busy"
                  @click="browse(folder, offset)"
                >
                  <Refresh />
                </Button>
                <Button
                  type="button"
                  size="icon-sm"
                  variant="outline"
                  title="收起外部目录"
                  aria-label="收起外部目录"
                  :disabled="busy"
                  @click="
                    page = null;
                    current = null
                  "
                >
                  <Close />
                </Button>
              </div>
            </div>
            <div class="linked-stack">
              <div class="linked-stack">
                <EmptyState v-if="!page.entries.length" description="此外部文件夹中没有可浏览的条目" />
                <div v-else class="max-h-60 overflow-auto divide-y">
                  <div
                    v-for="row in page.entries"
                    :key="row.path"
                    class="flex items-center gap-2 py-1"
                    @dblclick="openRow(row)"
                  >
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      :title="row.name"
                      :aria-pressed="current?.path === row.path"
                      class="linked-entry flex-1 min-w-0"
                      @click="select(row)"
                      @keydown.enter.prevent="openRow(row)"
                    >
                      <component :is="row.directory ? Folder : Document" />
                      <span class="truncate">{{ row.name }}{{ row.directory ? '/' : '' }}</span>
                    </Button>
                    <span class="text-xs text-muted-foreground">
                      {{ row.directory ? '—' : sizeLabel(row.size) }}
                    </span>
                    <Button
                      type="button"
                      size="icon-sm"
                      variant="ghost"
                      title="加为独立链接"
                      :disabled="busy || page.offline"
                      :aria-label="'将 ' + row.name + ' 加为独立链接'"
                      @click="addChild(row)"
                    >
                      <Plus />
                    </Button>
                  </div>
                </div>
                <Pager
                  v-if="page.total > pageSize || offset > 0"
                  aria-label="外部目录分页"
                  :page-size="pageSize"
                  :total="page.total"
                  :disabled="busy"
                  :page="offset / pageSize + 1"
                  @go="browse(folder, ($event - 1) * pageSize)"
                />
                <Accordion type="multiple" v-if="page.skipped.length">
                  <Disclosure :title="'已跳过 ' + page.skipped.length + ' 项'">
                    <span class="text-muted-foreground">{{ page.skipped.join('、') }}</span>
                  </Disclosure>
                </Accordion>
              </div>
              <SectionPanel v-if="current" aria-label="外部文件详情">
                <template #header>
                  <div class="linked-toolbar">
                    <strong :title="current.name">{{ current.name }}</strong>
                    <Button
                      type="button"
                      size="icon-sm"
                      variant="outline"
                      title="打开外部文件"
                      aria-label="打开外部文件"
                      :disabled="busy"
                      @click="openRow(current)"
                    >
                      <TopRight />
                    </Button>
                  </div>
                </template>
                <pre v-if="text !== null" class="linked-preview">{{ text }}</pre>
                <span class="text-muted-foreground" v-else-if="busy" role="status">正在读取预览</span>
                <span class="text-muted-foreground" v-else-if="!busy && !previewFailed">
                  此文件未提供文本预览。
                </span>
              </SectionPanel>
            </div>
          </section>

          <Accordion type="multiple">
            <Disclosure title="迁入空间" value="migration">
              <div class="linked-stack">
                <form @submit.prevent="previewMigration">
                  <div class="field">
                    <span class="field-label">空间内目标路径</span>
                    <div class="field-control">
                      <Input aria-label="空间内目标路径" v-model="destination" @input="plan = null" required />
                    </div>
                  </div>
                  <Button type="submit" size="sm" variant="outline" :disabled="busy || !destination.trim()">
                    检查迁入内容
                  </Button>
                </form>
                <section v-if="plan" class="linked-stack" aria-label="迁入预览">
                  <strong>{{ plan.name }}</strong>
                  <dl class="facts">
                    <div>
                      <dt>文件</dt>
                      <dd>{{ plan.files }}</dd>
                    </div>
                    <div>
                      <dt>文件夹</dt>
                      <dd>{{ plan.directories }}</dd>
                    </div>
                    <div>
                      <dt>大小</dt>
                      <dd>
                        <span :title="plan.bytes.toLocaleString() + ' 字节'">{{ sizeLabel(plan.bytes) }}</span>
                      </dd>
                    </div>
                  </dl>
                  <Accordion type="multiple" v-if="plan.skipped.length">
                    <Disclosure :title="'将跳过 ' + plan.skipped.length + ' 项'">
                      <span class="text-muted-foreground">{{ plan.skipped.join('、') }}</span>
                    </Disclosure>
                  </Accordion>
                  <Notice v-if="plan.collision" title="目标位置已存在，请更换路径。" tone="warning" />
                  <div>
                    <Button
                      type="button"
                      size="sm"
                      variant="default"
                      :disabled="busy || plan.collision"
                      @click="materialize"
                    >
                      迁入并保留原件
                    </Button>
                  </div>
                </section>
              </div>
            </Disclosure>
          </Accordion>
        </template>
        <template v-else-if="original">
          <Notice v-if="original.skipped.length" title="迁入时跳过了部分内容，原件继续保留在原位。" tone="info" />
          <div v-else-if="original.state === 'retained'">
            <Button type="button" size="sm" variant="outline" :disabled="busy" @click="manageOriginal('restore')">
              <RefreshLeft />
              恢复到原位置
            </Button>
          </div>
          <div v-else-if="!confirming">
            <Button type="button" size="sm" variant="outline" :disabled="busy" @click="confirming = true">
              移至可恢复位置
            </Button>
          </div>
          <div v-if="confirming" class="linked-stack">
            <Notice title="核对原件和空间副本后，将外部原件移到同盘恢复位置。" tone="warning" />
            <div class="flex items-center flex-wrap gap-2">
              <Button type="button" size="sm" variant="outline" :disabled="busy" @click="manageOriginal('move')">
                确认移动原件
              </Button>
              <Button type="button" size="sm" variant="outline" :disabled="busy" @click="confirming = false">
                取消
              </Button>
            </div>
          </div>
        </template>
      </div>
    </SectionPanel>
  </section>
</template>

<style scoped>
.linked-stack {
  --section-padding: 12px;
  display: grid;
  gap: 8px;
  min-width: 0;
}
.linked-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.linked-toolbar strong {
  overflow-wrap: anywhere;
}
.linked-entry {
  max-width: 100%;
}
.linked-entry :deep(span) {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
}
.linked-preview {
  max-height: 224px;
  margin: 0;
  overflow: auto;
  color: var(--foreground);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
</style>
