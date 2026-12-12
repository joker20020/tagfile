<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { bridge } from './bridge'
import Icon from './Icon.vue'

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
const kinds: Record<string, { label: string; icon: string }> = {
  scan: { label: '目录扫描', icon: 'search' }, copy: { label: '复制', icon: 'file' },
  materialize: { label: '外部条目迁入', icon: 'download' }, sync: { label: '设备同步', icon: 'refresh' },
  ai: { label: 'AI 分析', icon: 'sparkles' },
}
const statusIcons: Record<string, string> = { running: 'activity', completed: 'check', failed: 'alert',
  cancelled: 'stop', interrupted: 'alert' }
const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })
const active = (job: Job) => job.status === 'queued' || job.status === 'running'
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
let timer: ReturnType<typeof setInterval> | undefined
let generation = 0

async function refresh() {
  const workspaceId = props.workspaceId
  if (!workspaceId || polling.value) return
  const version = generation
  polling.value = true
  try {
    const jobs = await bridge.invoke<Job[]>('jobs.list', { scope: 'active', workspaceId })
    if (version !== generation) return
    if (jobs.some(job => job.status === 'completed' &&
      list.value.some(old => old.id === job.id && old.status !== 'completed'))) emit('changed')
    list.value = jobs
    refreshError.value = ''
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
    <div class="job-header">
      <div>
        <h1 id="job-heading">后台任务</h1>
        <p>查看当前工作空间的同步、扫描与分析进度。</p>
      </div>
      <button class="secondary job-refresh" :aria-busy="polling" :disabled="!workspaceId" @click="refresh">
        <Icon name="refresh" />刷新
      </button>
    </div>

    <div v-if="refreshError || cancelError" class="job-message" role="alert">
      <Icon name="alert" /><span>{{ cancelError || refreshError }}</span>
    </div>

    <div class="job-card">
      <nav aria-label="任务状态筛选" class="job-filters">
        <button v-for="option in filters" :key="option.id" class="secondary" :aria-pressed="filter === option.id"
                @click="filter = option.id">
          {{ option.label }} <span>{{ option.count }}</span>
        </button>
      </nav>
      <div v-if="!workspaceId || loading || !visible.length" class="job-empty" role="status">
        <span class="job-empty-icon"><Icon :name="loading && workspaceId ? 'refresh' : 'activity'" /></span>
        <h2>{{ !workspaceId ? '尚未打开工作空间' : loading ? '正在加载任务' : !list.length ? '暂无后台任务' : '此状态暂无任务' }}</h2>
      </div>
      <ul v-else class="jobs" aria-label="后台任务列表">
        <li v-for="job in visible" :key="job.id" class="job-row">
          <div class="job-name">
            <span class="job-symbol"><Icon :name="kinds[job.kind]?.icon ?? 'activity'" /></span>
            <div>
              <h2>{{ kinds[job.kind]?.label ?? job.kind }}</h2>
              <time :datetime="new Date(job.created * 1000).toISOString()">{{ dateTime.format(job.created * 1000) }}</time>
            </div>
          </div>
          <div v-if="job.total > 0 || job.status === 'running'" class="job-progress">
            <progress :value.attr="job.total > 0 ? job.completed : undefined" :max="job.total || 1"
                      :aria-label="`${kinds[job.kind]?.label ?? job.kind}进度`"></progress>
            <span v-if="job.total > 0">{{ Math.round(Math.min(job.completed / job.total, 1) * 100) }}%</span>
          </div>
          <div class="job-controls">
            <span class="job-status" :data-state="job.status"><Icon :name="statusIcons[job.status] ?? 'clock'" />{{ statuses[job.status] ?? job.status }}</span>
            <button v-if="active(job)" class="secondary job-cancel" :disabled="cancelling !== null" @click="cancel(job.id)">
              <Icon name="stop" />{{ cancelling === job.id ? '取消中' : '取消' }}
            </button>
          </div>
          <p v-if="job.error" class="job-error"><Icon name="alert" />{{ job.error }}</p>
        </li>
      </ul>
    </div>
  </section>
</template>

<style scoped>
.job-panel { display: grid; align-content: start; gap: 16px; width: 100%; min-width: 0; }
.job-header { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.job-header h1 { color: var(--ink); margin: 0; font-size: clamp(1.35rem, 2.4vw, 1.75rem); line-height: 1.2; }
.job-header p { color: var(--muted); margin: 5px 0 0; font-size: .8125rem; }
.job-refresh, .job-controls, .job-name, .job-status, .job-cancel { display: inline-flex; align-items: center; gap: 7px; }
.job-refresh, .job-status, .job-cancel { flex-shrink: 0; }
.job-refresh :deep(svg), .job-cancel :deep(svg) { width: 15px; height: 15px; }

.job-card {
  min-width: 0;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: var(--surface);
}
.job-filters { display: flex; flex-wrap: wrap; gap: 4px; padding: 7px 10px; border-bottom: 1px solid var(--line); }
.job-filters button {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 32px;
  padding: 3px 9px;
  border-color: transparent;
  background: transparent;
  color: var(--muted);
  font-size: .8125rem;
}
.job-filters button:hover { color: var(--ink); background: var(--tint); }
.job-filters button[aria-pressed="true"] { color: var(--accent-ink); background: var(--accent-soft); font-weight: 650; }
.job-filters button span { min-width: 15px; padding: 1px 3px; font-size: .6875rem; font-variant-numeric: tabular-nums; text-align: center; }

.jobs { list-style: none; padding: 0 11px; margin: 0; }
.job-row {
  display: grid;
  grid-template-columns: minmax(0, 1.1fr) minmax(0, .8fr) auto;
  align-items: center;
  gap: 8px 16px;
  padding: 10px 1px;
  color: var(--ink);
}
.job-row + .job-row { border-top: 1px solid var(--line); }
.job-name { min-width: 0; }
.job-symbol, .job-empty-icon {
  display: grid;
  place-items: center;
  flex-shrink: 0;
  width: 34px;
  height: 34px;
  border-radius: 9px;
  background: var(--tint);
  color: var(--accent);
}
.job-symbol :deep(svg) { width: 17px; height: 17px; }
.job-name h2 { margin: 0; font-size: .875rem; overflow-wrap: anywhere; }
.job-name time { color: var(--muted); font-size: .6875rem; }

.job-progress { display: flex; align-items: center; min-width: 0; gap: 6px; color: var(--muted); font-size: .6875rem; }
.job-progress progress { width: 100%; min-width: 25px; height: 8px; border: 0; border-radius: 10px; accent-color: var(--accent); }
.job-progress span { min-width: 3.2ch; font-variant-numeric: tabular-nums; text-align: end; }
.job-controls { grid-column: 3; justify-content: end; gap: 5px; }
.job-status { min-height: 24px; padding: 2px 6px; border-radius: 6px; background: var(--tint); color: var(--muted); font-size: .6875rem; }
.job-status :deep(svg) { width: 12px; height: 12px; }
.job-status[data-state="running"], .job-status[data-state="completed"] { color: var(--accent-ink); background: var(--accent-soft); }
.job-status[data-state="failed"], .job-status[data-state="interrupted"] { color: var(--danger); }
.job-cancel { min-height: 30px; padding: 3px 6px; font-size: .75rem; }
.job-error, .job-message { display: flex; gap: 6px; align-items: start; color: var(--danger); overflow-wrap: anywhere; }
.job-error { grid-column: 1 / -1; margin: 0; padding: 5px 7px; border-radius: 6px; background: var(--tint); font-size: .75rem; }
.job-message { padding: 8px 10px; border: 1px solid var(--line); border-radius: 8px; background: var(--surface); font-size: .8125rem; }
.job-error :deep(svg), .job-message :deep(svg) { flex: 0 0 15px; height: 15px; margin-top: 1px; }

.job-empty { display: grid; justify-items: center; align-content: center; min-height: 190px; padding: 16px; color: var(--muted); }
.job-empty-icon { width: 46px; height: 46px; margin-bottom: 8px; color: var(--accent-ink); background: var(--accent-soft); }
.job-empty-icon :deep(svg) { width: 22px; height: 22px; }
.job-empty h2 { color: var(--ink); margin: 0; font-size: .875rem; font-weight: 550; text-align: center; }

@media (max-width: 730px) {
  .job-row { grid-template-columns: minmax(0, 1fr) auto; gap: 7px 8px; }
  .job-controls { grid-column: 2; grid-row: 1; }
  .job-progress { grid-column: 1 / -1; grid-row: 2; }
}
@media (max-width: 450px) {
  .job-symbol { width: 28px; height: 28px; }
  .job-cancel :deep(svg) { display: none; }
  .job-name h2 { font-size: .8125rem; }
}
</style>
