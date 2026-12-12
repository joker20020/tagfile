<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { Box, Connection, CopyDocument, MagicStick, Refresh, Search } from '@element-plus/icons-vue'
import { bridge } from './bridge'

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
const emit = defineEmits<{ changed: [] }>()
const list = ref<Job[]>([])
const filter = ref<'all' | 'active' | 'finished'>('all')
const loading = ref(true)
const polling = ref(false)
const cancelling = ref<string | null>(null)
const refreshError = ref('')
const cancelError = ref('')
const statuses: Record<string, string> = {
  queued: '排队中', running: '进行中', completed: '已完成', failed: '失败', cancelled: '已取消', interrupted: '已中断',
}
const kinds = {
  scan: { label: '目录扫描', icon: Search }, copy: { label: '复制', icon: CopyDocument },
  materialize: { label: '外部条目迁入', icon: Box }, sync: { label: '设备同步', icon: Connection },
  ai: { label: 'AI 分析', icon: MagicStick },
}
const statusTypes: Record<string, 'primary' | 'success' | 'danger' | 'warning' | 'info'> = {
  running: 'primary', completed: 'success', failed: 'danger', interrupted: 'warning',
}
const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })
const active = (job: Job) => job.status === 'queued' || job.status === 'running'
const kindLabel = (kind: string) => kinds[kind as keyof typeof kinds]?.label ?? kind
const kindIcon = (kind: string) => kinds[kind as keyof typeof kinds]?.icon ?? Box
const progress = (job: Job) => job.total > 0 ? Math.round(Math.min(job.completed / job.total, 1) * 100) : 0
const filters = computed(() => {
  const activeCount = list.value.filter(active).length
  return [
    { id: 'all', label: '全部', count: list.value.length },
    { id: 'active', label: '待处理', count: activeCount },
    { id: 'finished', label: '已结束', count: list.value.length - activeCount },
  ] as const
})
const visible = computed(() => filter.value === 'all' ? list.value :
  list.value.filter(job => active(job) === (filter.value === 'active')))
const emptyText = computed(() => {
  if (!props.workspaceId) return '尚未打开工作空间'
  if (refreshError.value) return '无法载入后台任务'
  return list.value.length ? '此状态暂无任务' : '暂无后台任务'
})
let timer: ReturnType<typeof setInterval> | undefined
let generation = 0
const completedJobs = new Set<string>()

async function refresh() {
  const workspaceId = props.workspaceId
  if (!workspaceId || polling.value) return
  const version = generation
  polling.value = true
  try {
    const jobs = await bridge.invoke<Job[]>('jobs.list', { scope: 'active', workspaceId })
    if (version !== generation) return
    const finished = jobs.filter(job => job.status === 'completed' && !completedJobs.has(job.id))
    for (const job of finished) completedJobs.add(job.id)
    list.value = jobs
    refreshError.value = ''
    if (finished.length) emit('changed')
  } catch {
    if (version === generation) refreshError.value = '任务列表暂不可用。'
  } finally {
    if (version === generation) {
      loading.value = false
      polling.value = false
    }
  }
}

async function cancel(id: string) {
  const version = generation
  cancelling.value = id
  cancelError.value = ''
  try {
    await bridge.invoke('jobs.cancel', { scope: 'active', workspaceId: props.workspaceId, jobId: id })
    if (version === generation) await refresh()
  } catch {
    if (version === generation) cancelError.value = '未能取消任务，请重试。'
  } finally {
    if (version === generation) cancelling.value = null
  }
}

watch(() => props.workspaceId, () => {
  generation += 1
  list.value = []
  polling.value = false
  loading.value = Boolean(props.workspaceId)
  cancelling.value = null
  refreshError.value = ''
  cancelError.value = ''
  void refresh()
})
onMounted(() => { void refresh(); timer = setInterval(refresh, 1250) })
onUnmounted(() => { generation += 1; clearInterval(timer) })
</script>

<template>
  <section class="job-panel" aria-labelledby="job-heading">
    <el-card shadow="never">
      <template #header>
        <div class="jobs-heading">
          <h1 id="job-heading">后台任务</h1>
          <el-button :icon="Refresh" :aria-busy="polling" :disabled="!workspaceId" @click="refresh">刷新</el-button>
        </div>
      </template>
      <el-alert v-if="refreshError || cancelError" :title="cancelError || refreshError" type="error" show-icon :closable="false" />
      <el-tabs v-model="filter" aria-label="任务状态筛选">
        <el-tab-pane v-for="option in filters" :key="option.id" :label="option.label" :name="option.id">
          <template #label>
            <el-space :size="5">{{ option.label }} <el-tag type="info" round>{{ option.count }}</el-tag></el-space>
          </template>
          <template v-if="filter === option.id">
            <el-skeleton v-if="loading && workspaceId" :rows="3" />
            <el-empty v-else-if="!visible.length" :description="emptyText" :image-size="72" />
            <el-table v-else :data="visible" row-key="id" aria-label="后台任务列表">
              <el-table-column label="任务" min-width="150">
                <template #default="{ row }">
                  <div class="jobs-kind">
                    <el-icon><component :is="kindIcon(row.kind)" /></el-icon>
                    <strong>{{ kindLabel(row.kind) }}</strong>
                  </div>
                  <el-text type="info" size="small">
                    <time :datetime="new Date(row.created * 1000).toISOString()">{{ dateTime.format(row.created * 1000) }}</time>
                  </el-text>
                  <div v-if="row.error"><el-text type="danger" size="small">{{ row.error }}</el-text></div>
                </template>
              </el-table-column>
              <el-table-column label="进度" min-width="100">
                <template #default="{ row }">
                  <el-progress v-if="row.total > 0 || row.status === 'running'" :percentage="progress(row as Job)"
                               :indeterminate="row.total === 0" :show-text="row.total > 0"
                               :aria-label="kindLabel(row.kind) + '进度'" />
                  <el-text v-else type="info">—</el-text>
                </template>
              </el-table-column>
              <el-table-column label="状态" width="80">
                <template #default="{ row }">
                  <el-tag :type="statusTypes[row.status] ?? 'info'">{{ statuses[row.status] ?? row.status }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column label="操作" width="78" align="right">
                <template #default="{ row }">
                  <el-button v-if="active(row as Job)" text type="danger" :loading="cancelling === row.id"
                             :disabled="cancelling !== null" @click="cancel(row.id)">取消</el-button>
                </template>
              </el-table-column>
            </el-table>
          </template>
        </el-tab-pane>
      </el-tabs>
    </el-card>
  </section>
</template>

<style scoped>
.job-panel { min-width: 0; }
.jobs-heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.jobs-heading h1 { margin: 0; font-size: 1rem; }
.jobs-kind { display: flex; align-items: center; gap: 6px; }
.jobs-kind .el-icon { color: var(--el-color-primary); }
</style>
