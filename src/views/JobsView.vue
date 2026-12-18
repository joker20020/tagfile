<script setup lang="ts">
import { t as tr, locale } from '@/i18n'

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
import { fileSize } from '@/lib/fileColumns'
import { ruleText, type CleanupReport } from '@/lib/cleanup'
import { notify } from '../services/notify'

interface Job {
  id: string
  kind: string
  status: string
  completed: number
  total: number
  created: number
  error?: string
  result?: {
    reclaimed?: number
    resumedDirectories?: number
    skippedNames?: number
    matched?: number
    bytes?: number
    deleted?: number
    recycled?: number
    deletedBytes?: number
    skipped?: number
    reports?: CleanupReport[]
  }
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
  get queued() {
    return tr('queued')
  },
  get running() {
    return tr('running')
  },
  get completed() {
    return tr('completed')
  },
  get failed() {
    return tr('taskFailed')
  },
  get cancelled() {
    return tr('canceled')
  },
  get interrupted() {
    return tr('interrupted')
  },
}
const kinds = {
  cleanup: {
    get label() { return tr('cleanTitle') },
    icon: Box,
  },
  'cleanup.scan': {
    get label() { return tr('cleanScan') },
    icon: Search,
  },
  'index.compact': {
    get label() { return tr('indexCompact') },
    icon: Refresh,
  },
  scan: {
    get label() {
      return tr('folderScan')
    },
    icon: Search,
  },
  copy: {
    get label() {
      return tr('copy')
    },
    icon: CopyDocument,
  },
  materialize: {
    get label() {
      return tr('externalImport')
    },
    icon: Box,
  },
  sync: {
    get label() {
      return tr('devices')
    },
    icon: Connection,
  },
  'ai.analyze': {
    get label() {
      return tr('aiAnalysis')
    },
    icon: MagicStick,
  },
}
const statusTypes: Record<string, 'primary' | 'success' | 'danger' | 'warning' | 'info'> = {
  running: 'primary',
  completed: 'success',
  failed: 'danger',
  interrupted: 'warning',
}
const dateTime = computed(() => new Intl.DateTimeFormat(locale.value, { dateStyle: 'medium', timeStyle: 'short' }))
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
          dateTime.value.format(job.created * 1000),
        ]
          .join(' ')
          .toLowerCase()
          .includes(term))
    )
  })
})
const emptyText = computed(() => {
  if (!props.workspaceId) return tr('noOpenWorkspace')
  if (refreshError.value) return tr('cannotLoadTasks')
  return list.value.length ? tr('noMatchingTasks') : tr('noTasksYet')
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
      refreshError.value = tr('tasksUnavailable')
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
    if (version === generation) notify('error', tr('couldNotCancelTaskTryAgain'))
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
      notify('success', tr('taskRecordDeleted'))
    } else {
      notify('info', tr('recordChangedRefreshAndTryAgain'))
    }
  } catch {
    if (version === generation) notify('error', tr('couldNotDeleteRecordTryAgain'))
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
          <h1 id="job-heading">{{ tr('tasks') }}</h1>
          <Button
            type="button"
            size="sm"
            variant="outline"
            :aria-busy="polling"
            :disabled="!workspaceId"
            @click="refresh"
          >
            <Refresh />
            {{ tr('refresh') }}
          </Button>
        </div>
      </template>
      <div class="jobs-filters" role="group" :aria-label="tr('filterTasks')">
        <SearchField
          v-model="search"
          class="jobs-search"
          :placeholder="tr('searchTaskIdOrError')"
          :aria-label="tr('searchTasks')"
        />
        <Choice v-model="statusFilter" :aria-label="tr('filterByStatus')">
          <SelectItem value="all">{{ tr('allStatuses') }}</SelectItem>
          <SelectItem value="active">{{ tr('activeTasks') }}</SelectItem>
          <SelectItem value="finished">{{ tr('finished') }}</SelectItem>
          <SelectItem v-for="(label, value) in statuses" :key="value" :value="value">{{ label }}</SelectItem>
        </Choice>
        <Choice v-model="kindFilter" :aria-label="tr('filterByType')">
          <SelectItem value="all">{{ tr('allTypes') }}</SelectItem>
          <SelectItem v-for="kind in jobKinds" :key="kind" :value="kind">{{ kindLabel(kind) }}</SelectItem>
        </Choice>
      </div>
      <p v-if="list.length === 100 || visible.length !== list.length" class="jobs-count">
        <span class="text-muted-foreground text-xs">
          {{ tr('showing', { count: visible.length }) }}
          <span v-if="list.length === 100">{{ tr('lastRecords') }}</span>
        </span>
      </p>
      <Skeleton class="h-24 w-full" v-if="loading && workspaceId" />
      <EmptyState v-else-if="!visible.length" :description="emptyText" />
      <ul v-else :aria-label="tr('taskList')" class="divide-y">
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
            <p v-if="row.kind === 'index.compact' && row.result" class="text-muted-foreground text-xs">
              {{ tr('indexFreed', { size: fileSize(row.result.reclaimed, locale) }) }}
            </p>
            <p v-if="row.result?.resumedDirectories" class="text-muted-foreground text-xs">
              {{ tr('indexResumed', { count: row.result.resumedDirectories }) }}
            </p>
            <p v-if="row.kind === 'scan' && row.result?.skippedNames" class="text-muted-foreground text-xs">
              {{ tr('indexSkippedNames', { count: row.result.skippedNames.toLocaleString(locale) }) }}
            </p>
            <details v-if="row.result?.reports?.length" class="text-muted-foreground text-xs">
              <summary class="cursor-pointer">{{ tr('crReport') }} · {{ tr('cleanMatches', {
                count: row.result.reports.reduce((sum, r) => sum + r.count, 0),
                size: fileSize(row.result.reports.reduce((sum, r) => sum + r.bytes, 0), locale),
              }) }}</summary>
              <p v-for="r in row.result.reports" :key="r.id + r.directory" class="break-all">
                {{ ruleText(r) }} · {{ r.directory || tr('workspaceRoot') }} ·
                {{ tr('cleanMatches', { count: r.count, size: fileSize(r.bytes, locale) }) }}
              </p>
            </details>
            <p v-if="row.kind === 'cleanup.scan' && row.result && (row.result.matched || !row.result.reports?.length)" class="text-muted-foreground text-xs">
              {{ tr('cleanMatches', { count: row.result.matched, size: fileSize(row.result.bytes, locale) }) }}
            </p>
            <p v-if="row.kind === 'cleanup' && row.result" class="text-muted-foreground text-xs">
              {{ tr('cleanReport', { trash: row.result.recycled, deleted: row.result.deleted, size: fileSize(row.result.deletedBytes, locale), skipped: row.result.skipped }) }}
            </p>
          </div>
          <div>
            <Progress
              v-if="row.total > 0 || row.status === 'running'"
              :model-value="progress(row as Job)"
              :data-pending="row.total === 0"
              :aria-label="kindLabel(row.kind) + tr('progress')"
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
              {{ tr('cancel') }}
            </Button>
            <Button
              class="text-destructive px-1.5 h-7"
              type="button"
              size="sm"
              variant="ghost"
              v-else-if="deletable(row)"
              :loading="action?.type === 'delete' && action.id === row.id"
              :disabled="action !== null"
              :aria-label="tr('deleteTaskRecord', { kind: kindLabel(row.kind) })"
              @click="
                confirmAction(
                  tr('relatedFilesWillBeKept'),
                  tr('deleteThisTaskRecord'),
                  tr('delete'),
                  tr('keep'),
                ).then(
                  () => deleteRecord(row.id),
                  () => {},
                )
              "
            >
              {{ tr('delete') }}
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
