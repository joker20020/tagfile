<script setup lang="ts">
import SectionPanel from '@/components/desktop/SectionPanel.vue'
import Choice from '@/components/desktop/Choice.vue'
import SearchField from '@/components/desktop/SearchField.vue'
import EmptyState from '@/components/desktop/EmptyState.vue'
import { SelectItem } from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Progress } from '@/components/ui/progress'
import { confirmAction } from '@/services/notify'
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import {
  Box,
  Network as Connection,
  Copy as CopyDocument,
  Sparkles as MagicStick,
  RefreshCw as Refresh,
  Search,
} from '@lucide/vue'
import { workspaceCommand } from '../services/workspace'
import { notify } from '../services/notify'

interface Job {
  id: string
  kind: string
  status: string
  completed: number
  total: number
  created: number
  error?: string
}
const props = defineProps<{ workspaceId: string }>()
const emit = defineEmits<{ changed: []; completed: [kind: string] }>()
const list = ref<Job[]>([])
const statusFilter = ref('all')
const kindFilter = ref('all')
const search = ref('')
const loading = ref(true)
const polling = ref(false)
const action = ref<{ id: string; type: 'cancel' | 'delete' } | null>(null)
const refreshError = ref('')
const statuses: Record<string, string> = {
  queued: '排队中',
  running: '进行中',
  completed: '已完成',
  failed: '失败',
  cancelled: '已取消',
  interrupted: '已中断',
}
const kinds = {
  scan: { label: '目录扫描', icon: Search },
  copy: { label: '复制', icon: CopyDocument },
  materialize: { label: '外部条目迁入', icon: Box },
  sync: { label: '设备同步', icon: Connection },
  'ai.analyze': { label: 'AI 分析', icon: MagicStick },
}
const statusTypes: Record<string, 'primary' | 'success' | 'danger' | 'warning' | 'info'> = {
  running: 'primary',
  completed: 'success',
  failed: 'danger',
  interrupted: 'warning',
}
const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })
const active = (job: Job) => job.status === 'queued' || job.status === 'running'
const deletable = (job: Job) => ['completed', 'failed', 'cancelled', 'interrupted'].includes(job.status)
const kindLabel = (kind: string) => kinds[kind as keyof typeof kinds]?.label ?? kind
const kindIcon = (kind: string) => kinds[kind as keyof typeof kinds]?.icon ?? Box
const progress = (job: Job) => (job.total > 0 ? Math.round(Math.min(job.completed / job.total, 1) * 100) : 0)
const jobKinds = computed(() => [...new Set([...Object.keys(kinds), ...list.value.map((job) => job.kind)])])
const visible = computed(() => {
  const selectedStatus = statusFilter.value
  const selectedKind = kindFilter.value
  const term = search.value.trim().toLowerCase()
  return list.value.filter((job) => {
    const matchesStatus =
      selectedStatus === 'all' ||
      selectedStatus === job.status ||
      (selectedStatus === 'active' && active(job)) ||
      (selectedStatus === 'finished' && deletable(job))
    return (
      matchesStatus &&
      (selectedKind === 'all' || selectedKind === job.kind) &&
      (!term ||
        [
          job.id,
          kindLabel(job.kind),
          job.kind,
          statuses[job.status] ?? job.status,
          job.error ?? '',
          dateTime.format(job.created * 1000),
        ]
          .join(' ')
          .toLowerCase()
          .includes(term))
    )
  })
})
const emptyText = computed(() => {
  if (!props.workspaceId) return '尚未打开工作空间'
  if (refreshError.value) return '无法载入后台任务'
  return list.value.length ? '没有符合筛选条件的任务' : '暂无后台任务'
})
let timer: ReturnType<typeof setInterval> | undefined
let generation = 0
let recordRevision = 0
const completedJobs = new Set<string>()

async function refresh() {
  const workspaceId = props.workspaceId
  if (!workspaceId || polling.value || action.value?.type === 'delete') return
  const version = generation
  const revision = recordRevision
  polling.value = true
  try {
    const jobs = await workspaceCommand<Job[]>(workspaceId, 'jobs.list')
    if (version !== generation || revision !== recordRevision) return
    const finished = jobs.filter((job) => job.status === 'completed' && !completedJobs.has(job.id))
    for (const job of finished) completedJobs.add(job.id)
    list.value = jobs
    refreshError.value = ''
    if (finished.length) {
      emit('changed')
      for (const kind of new Set(finished.map((job) => job.kind))) emit('completed', kind)
    }
  } catch {
    if (version === generation && revision === recordRevision && !refreshError.value) {
      refreshError.value = '任务列表暂不可用。'
      notify('error', refreshError.value)
    }
  } finally {
    if (version === generation) {
      loading.value = false
      polling.value = false
    }
  }
}

async function cancel(id: string) {
  if (action.value) return
  const version = generation
  action.value = { id, type: 'cancel' }
  try {
    await workspaceCommand(props.workspaceId, 'jobs.cancel', { jobId: id })
    if (version === generation) await refresh()
  } catch {
    if (version === generation) notify('error', '未能取消任务，请重试。')
  } finally {
    if (version === generation) action.value = null
  }
}

async function deleteRecord(id: string) {
  if (action.value) return
  const version = generation
  recordRevision += 1
  action.value = { id, type: 'delete' }
  try {
    const deleted = await workspaceCommand<boolean>(props.workspaceId, 'jobs.delete', { jobId: id })
    if (version !== generation) return
    if (deleted) {
      list.value = list.value.filter((job) => job.id !== id)
      notify('success', '已删除任务记录。')
    } else {
      notify('info', '任务记录已变更，请刷新后重试。')
    }
  } catch {
    if (version === generation) notify('error', '未能删除任务记录，请重试。')
  } finally {
    if (version === generation) {
      action.value = null
      await refresh()
    }
  }
}

watch(
  () => props.workspaceId,
  () => {
    generation += 1
    list.value = []
    polling.value = false
    loading.value = Boolean(props.workspaceId)
    action.value = null
    refreshError.value = ''
    void refresh()
  },
)
onMounted(() => {
  void refresh()
  timer = setInterval(refresh, 1250)
})
onUnmounted(() => {
  generation += 1
  clearInterval(timer)
})
</script>

<template>
  <section class="job-panel" aria-labelledby="job-heading">
    <SectionPanel class="jobs-card">
      <template #header>
        <div class="jobs-heading">
          <h1 id="job-heading">后台任务</h1>
          <Button
            type="button"
            size="sm"
            variant="outline"
            :aria-busy="polling"
            :disabled="!workspaceId"
            @click="refresh"
          >
            <Refresh />
            刷新
          </Button>
        </div>
      </template>
      <div class="jobs-filters" role="group" aria-label="筛选后台任务">
        <SearchField
          v-model="search"
          class="jobs-search"
          placeholder="搜索任务、编号或错误"
          aria-label="搜索任务"
        />
        <Choice v-model="statusFilter" aria-label="任务状态筛选">
          <SelectItem value="all">全部状态</SelectItem>
          <SelectItem value="active">活跃任务</SelectItem>
          <SelectItem value="finished">已结束</SelectItem>
          <SelectItem v-for="(label, value) in statuses" :key="value" :value="value">{{ label }}</SelectItem>
        </Choice>
        <Choice v-model="kindFilter" aria-label="任务类型筛选">
          <SelectItem value="all">全部类型</SelectItem>
          <SelectItem v-for="kind in jobKinds" :key="kind" :value="kind">{{ kindLabel(kind) }}</SelectItem>
        </Choice>
      </div>
      <p v-if="list.length === 100 || visible.length !== list.length" class="jobs-count">
        <span class="text-muted-foreground text-xs">
          显示 {{ visible.length }} 条
          <span v-if="list.length === 100">· 最近 100 条记录</span>
        </span>
      </p>
      <Skeleton class="h-24 w-full" v-if="loading && workspaceId" />
      <EmptyState v-else-if="!visible.length" :description="emptyText" />
      <ul v-else aria-label="后台任务列表" class="divide-y">
        <li v-for="row in visible" :key="row.id" class="job-line">
          <div>
            <div class="jobs-kind">
              <span class="glyph"><component :is="kindIcon(row.kind)" /></span>
              <strong>{{ kindLabel(row.kind) }}</strong>
            </div>
            <span class="text-muted-foreground text-xs" :title="row.id">
              <time :datetime="new Date(row.created * 1000).toISOString()">
                {{ dateTime.format(row.created * 1000) }}
              </time>
            </span>
            <div v-if="row.error">
              <span class="text-destructive text-xs">{{ row.error }}</span>
            </div>
          </div>
          <div>
            <Progress
              v-if="row.total > 0 || row.status === 'running'"
              :model-value="progress(row as Job)"
              :data-pending="row.total === 0"
              :aria-label="kindLabel(row.kind) + '进度'"
            />
            <span class="text-muted-foreground" v-else>—</span>
            <small v-if="row.total > 0">{{ progress(row) }}%</small>
          </div>
          <div>
            <Badge variant="secondary" :data-tone="statusTypes[row.status] ?? 'info'">
              {{ statuses[row.status] ?? row.status }}
            </Badge>
          </div>
          <div>
            <Button
              class="text-destructive px-1.5 h-7"
              type="button"
              size="sm"
              variant="ghost"
              v-if="active(row as Job)"
              :loading="action?.type === 'cancel' && action.id === row.id"
              :disabled="action !== null"
              @click="cancel(row.id)"
            >
              取消
            </Button>
            <Button
              class="text-destructive px-1.5 h-7"
              type="button"
              size="sm"
              variant="ghost"
              v-else-if="deletable(row)"
              :loading="action?.type === 'delete' && action.id === row.id"
              :disabled="action !== null"
              :aria-label="'删除' + kindLabel(row.kind) + '记录'"
              @click="
                confirmAction('相关文件会保留。', '删除这条任务记录？', '删除', '保留').then(
                  () => deleteRecord(row.id),
                  () => {},
                )
              "
            >
              删除
            </Button>
          </div>
        </li>
      </ul>
    </SectionPanel>
  </section>
</template>

<style scoped>
.job-panel {
  min-width: 0;
  container: job-panel / inline-size;
}
.jobs-card {
  --section-padding: 12px;
}
.jobs-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.jobs-heading h1 {
  margin: 0;
  font-size: 1rem;
}
.jobs-filters {
  display: grid;
  grid-template-columns: minmax(0, 1fr) repeat(2, minmax(7rem, 10rem));
  gap: 8px;
  margin-bottom: 8px;
}
.jobs-count {
  margin: 0 0 4px;
}
.jobs-kind {
  display: flex;
  align-items: center;
  gap: 6px;
}
.jobs-kind .glyph {
  color: var(--primary);
  flex: 0 0 auto;
}
@container job-panel (max-width: 460px) {
  .jobs-filters {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .jobs-search {
    grid-column: 1 / -1;
  }
}
</style>
