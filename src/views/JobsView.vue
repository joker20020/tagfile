<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { Box, Connection, CopyDocument, MagicStick, Refresh, Search } from '@element-plus/icons-vue'
import { bridge } from '../services/bridge'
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
  queued: '排队中', running: '进行中', completed: '已完成', failed: '失败', cancelled: '已取消', interrupted: '已中断',
}
const kinds = {
  scan: { label: '目录扫描', icon: Search }, copy: { label: '复制', icon: CopyDocument },
  materialize: { label: '外部条目迁入', icon: Box }, sync: { label: '设备同步', icon: Connection },
  'ai.analyze': { label: 'AI 分析', icon: MagicStick },
}
const statusTypes: Record<string, 'primary' | 'success' | 'danger' | 'warning' | 'info'> = {
  running: 'primary', completed: 'success', failed: 'danger', interrupted: 'warning',
}
const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })
const active = (job: Job) => job.status === 'queued' || job.status === 'running'
const deletable = (job: Job) => ['completed', 'failed', 'cancelled', 'interrupted'].includes(job.status)
const kindLabel = (kind: string) => kinds[kind as keyof typeof kinds]?.label ?? kind
const kindIcon = (kind: string) => kinds[kind as keyof typeof kinds]?.icon ?? Box
const progress = (job: Job) => job.total > 0 ? Math.round(Math.min(job.completed / job.total, 1) * 100) : 0
const jobKinds = computed(() => [...new Set([...Object.keys(kinds), ...list.value.map(job => job.kind)])])
const visible = computed(() => {
  const selectedStatus = statusFilter.value
  const selectedKind = kindFilter.value
  const term = search.value.trim().toLowerCase()
  return list.value.filter(job => {
    const matchesStatus = selectedStatus === 'all' || selectedStatus === job.status ||
      (selectedStatus === 'active' && active(job)) || (selectedStatus === 'finished' && deletable(job))
    return matchesStatus && (selectedKind === 'all' || selectedKind === job.kind) &&
      (!term || [job.id, kindLabel(job.kind), job.kind, statuses[job.status] ?? job.status, job.error ?? '',
        dateTime.format(job.created * 1000)].join(' ').toLowerCase().includes(term))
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
    const jobs = await bridge.invoke<Job[]>('jobs.list', { scope: 'active', workspaceId })
    if (version !== generation || revision !== recordRevision) return
    const finished = jobs.filter(job => job.status === 'completed' && !completedJobs.has(job.id))
    for (const job of finished) completedJobs.add(job.id)
    list.value = jobs
    refreshError.value = ''
    if (finished.length) {
      emit('changed')
      for (const kind of new Set(finished.map(job => job.kind))) emit('completed', kind)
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
    await bridge.invoke('jobs.cancel', { scope: 'active', workspaceId: props.workspaceId, jobId: id })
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
    const deleted = await bridge.invoke<boolean>('jobs.delete', { scope: 'active', workspaceId: props.workspaceId, jobId: id })
    if (version !== generation) return
    if (deleted) {
      list.value = list.value.filter(job => job.id !== id)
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

watch(() => props.workspaceId, () => {
  generation += 1
  list.value = []
  polling.value = false
  loading.value = Boolean(props.workspaceId)
  action.value = null
  refreshError.value = ''
  void refresh()
})
onMounted(() => { void refresh(); timer = setInterval(refresh, 1250) })
onUnmounted(() => { generation += 1; clearInterval(timer) })
</script>

<template>
  <section class="job-panel" aria-labelledby="job-heading">
    <el-card shadow="never" class="jobs-card">
      <template #header>
        <div class="jobs-heading">
          <h1 id="job-heading">后台任务</h1>
          <el-button :icon="Refresh" :aria-busy="polling" :disabled="!workspaceId" @click="refresh">刷新</el-button>
        </div>
      </template>
      <div class="jobs-filters" role="group" aria-label="筛选后台任务">
        <el-input v-model="search" class="jobs-search" clearable :prefix-icon="Search"
                  placeholder="搜索任务、编号或错误" aria-label="搜索任务" />
        <el-select v-model="statusFilter" aria-label="任务状态筛选">
          <el-option label="全部状态" value="all" />
          <el-option label="活跃任务" value="active" />
          <el-option label="已结束" value="finished" />
          <el-option v-for="(label, value) in statuses" :key="value" :label="label" :value="value" />
        </el-select>
        <el-select v-model="kindFilter" aria-label="任务类型筛选">
          <el-option label="全部类型" value="all" />
          <el-option v-for="kind in jobKinds" :key="kind" :label="kindLabel(kind)" :value="kind" />
        </el-select>
      </div>
      <p v-if="list.length === 100 || visible.length !== list.length" class="jobs-count">
        <el-text type="info" size="small">
          显示 {{ visible.length }} 条<span v-if="list.length === 100"> · 最近 100 条记录</span>
        </el-text>
      </p>
      <el-skeleton v-if="loading && workspaceId" :rows="3" />
      <el-empty v-else-if="!visible.length" :description="emptyText" :image-size="38" />
      <el-table v-else :data="visible" row-key="id" aria-label="后台任务列表">
        <el-table-column label="任务" min-width="112">
          <template #default="{ row }">
            <div class="jobs-kind">
              <el-icon><component :is="kindIcon(row.kind)" /></el-icon>
              <strong>{{ kindLabel(row.kind) }}</strong>
            </div>
            <el-text type="info" size="small" :title="row.id">
              <time :datetime="new Date(row.created * 1000).toISOString()">{{ dateTime.format(row.created * 1000) }}</time>
            </el-text>
            <div v-if="row.error"><el-text type="danger" size="small">{{ row.error }}</el-text></div>
          </template>
        </el-table-column>
        <el-table-column label="进度" min-width="72">
          <template #default="{ row }">
            <el-progress v-if="row.total > 0 || row.status === 'running'" :percentage="progress(row as Job)"
                         :indeterminate="row.total === 0" :show-text="row.total > 0"
                         :aria-label="kindLabel(row.kind) + '进度'" />
            <el-text v-else type="info">—</el-text>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="68">
          <template #default="{ row }">
            <el-tag :type="statusTypes[row.status] ?? 'info'">{{ statuses[row.status] ?? row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="62" align="right">
          <template #default="{ row }">
            <el-button v-if="active(row as Job)" link type="danger" :loading="action?.type === 'cancel' && action.id === row.id"
                       :disabled="action !== null" @click="cancel(row.id)">取消</el-button>
            <el-popconfirm v-else-if="deletable(row as Job)" title="删除这条任务记录？相关文件会保留。"
                           confirm-button-text="删除" cancel-button-text="保留" confirm-button-type="danger"
                           width="220" @confirm="deleteRecord(row.id)">
              <template #reference>
                <el-button link type="danger" :loading="action?.type === 'delete' && action.id === row.id"
                           :disabled="action !== null" :aria-label="'删除' + kindLabel(row.kind) + '记录'">删除</el-button>
              </template>
            </el-popconfirm>
          </template>
        </el-table-column>
      </el-table>
    </el-card>
  </section>
</template>

<style scoped>
.job-panel { min-width: 0; container: job-panel / inline-size; }
.jobs-card { --el-card-padding: 12px; }
.jobs-heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.jobs-heading h1 { margin: 0; font-size: 1rem; }
.jobs-filters { display: grid; grid-template-columns: minmax(0, 1fr) repeat(2, minmax(7rem, 10rem)); gap: 8px; margin-bottom: 8px; }
.jobs-count { margin: 0 0 4px; }
.jobs-kind { display: flex; align-items: center; gap: 6px; }
.jobs-kind .el-icon { color: var(--el-color-primary); flex: 0 0 auto; }
.jobs-card :deep(.el-empty) { --el-empty-padding: 14px 0; --el-empty-description-margin-top: 6px; }
.jobs-card :deep(.el-progress__text) { min-width: 2.5em; margin-inline-start: 4px; }
.jobs-card :deep(.el-table .cell) { padding-inline: 7px; }
@container job-panel (max-width: 460px) {
  .jobs-filters { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .jobs-search { grid-column: 1 / -1; }
}
</style>
