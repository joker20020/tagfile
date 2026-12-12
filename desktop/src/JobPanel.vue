<script setup lang="ts">
import { onMounted, onUnmounted, ref, watch } from 'vue'
import { bridge } from './bridge'

interface Job {
  id: string
  kind: string
  status: string
  completed: number
  total: number
  error?: string
}
const props = defineProps<{ workspaceId: string }>()
const emit = defineEmits<{ changed: [] }>()
const list = ref<Job[]>([])
const statuses: Record<string, string> = {
  queued: '排队中', running: '进行中', completed: '已完成', failed: '失败', cancelled: '已取消', interrupted: '已中断',
}
const kinds: Record<string, string> = { scan: '目录扫描', copy: '复制', materialize: '迁入', sync: '设备同步', ai: 'AI 分析' }
let timer: ReturnType<typeof setInterval> | undefined

async function refresh() {
  const workspaceId = props.workspaceId
  try {
    const jobs = await bridge.invoke<Job[]>('jobs.list', { scope: 'active', workspaceId })
    if (workspaceId !== props.workspaceId) return
    if (jobs.some(job => job.status === 'completed' && list.value.some(old => old.id === job.id && old.status !== 'completed'))) emit('changed')
    list.value = jobs
  } catch { /* The workspace may have switched during the poll. */ }
}

async function cancel(id: string) {
  await bridge.invoke('jobs.cancel', { scope: 'active', workspaceId: props.workspaceId, jobId: id })
  await refresh()
}

watch(() => props.workspaceId, refresh)
onMounted(() => { void refresh(); timer = setInterval(refresh, 1250) })
onUnmounted(() => clearInterval(timer))
</script>

<template>
  <details v-if="list.length"><summary>后台任务（{{ list.length }}）</summary>
    <ul class="jobs">
      <li v-for="job in list.slice(0, 12)" :key="job.id">
        {{ kinds[job.kind] ?? job.kind }} · {{ statuses[job.status] ?? job.status }}
        <progress v-if="job.total" :value="job.completed" :max="job.total"></progress>
        <button v-if="['queued', 'running'].includes(job.status)" @click="cancel(job.id)">取消</button>
        <small v-if="job.error">{{ job.error }}</small>
      </li>
    </ul>
  </details>
</template>
