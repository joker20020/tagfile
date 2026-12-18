<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { invoke } from '@serpens-app/api/core'
import { locale, t as tr } from '@/i18n'
import { fileSize, timestamp } from '@/lib/fileColumns'
import { notify } from '@/services/notify'
import { workspaceCommand } from '@/services/workspace'
import EmptyState from '@/components/desktop/EmptyState.vue'
import IndexRulesDialog from '@/components/IndexRulesDialog.vue'
import CleanupDialog from '@/components/CleanupDialog.vue'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Database, HardDrive, RefreshCw } from '@lucide/vue'

interface Workspace {
  id: string
  name: string
  path: string
  available: boolean
}

const stateLabels = {
  loading: 'indexLoading', offline: 'offline', missing: 'indexMissing', partial: 'indexPartial',
  ready: 'indexReady', error: 'indexError', failed: 'taskFailed', queued: 'queued',
  compacting: 'indexCompacting', updating: 'indexUpdating', rebuilding: 'indexRebuilding',
} as const

const journalLabels = {
  enabled: 'indexJournalEnabled', pending: 'indexJournalPending',
  unsupported: 'indexJournalUnsupported', unavailable: 'indexJournalUnavailable',
} as const

interface IndexSummary {
  workspaceId: string
  state: keyof typeof stateLabels
  count: number | null
  bytes: number | null
  updatedAt: number | null
  usn: keyof typeof journalLabels | null
  resumable?: boolean
  job: { id: string; kind: string; reclaimed: number; status: string; completed: number; skippedNames: number } | null
  cleanup?: { mode: string; next: number | null; active: boolean } | null
}

const props = defineProps<{ workspaces: Workspace[]; busy?: boolean }>()
const emit = defineEmits<{
  refresh: []
  locate: [workspaceId: string]
  forget: [workspaceId: string]
}>()
const indexes = ref<Record<string, IndexSummary>>({})
const pending = ref(new Set<string>())
const submitted = new Map<string, string>()
const readFailed = ref(false)
const dateFormat = computed(() => new Intl.DateTimeFormat(locale.value, { dateStyle: 'short', timeStyle: 'medium', hour12: false }))
const rows = computed(() => props.workspaces.map((space) => {
  const info = space.available ? indexes.value[space.id] : undefined
  const state = !space.available ? 'offline' : info?.state ?? (readFailed.value ? 'error' : 'loading')
  const running = ['queued', 'rebuilding', 'updating', 'compacting'].includes(state)
  return { ...space, info, state, running }
}))

const editing = ref('')
const cleaning = ref('')
const cleanupTarget = computed(() => rows.value.find(row => row.id === cleaning.value && row.available))
const target = computed(() => rows.value.find(row => row.id === editing.value && row.available))
function submittedRules(id: string) {
  if (!target.value) return
  submitted.set(target.value.id, id)
  notify('info', tr('indexRebuildStarted', { name: target.value.name }))
  void refreshIndexes()
}

let disposed = false
let loading = false
let requested = false
let timer: ReturnType<typeof setTimeout> | undefined

async function refreshIndexes() {
  if (disposed) return
  if (loading) {
    requested = true
    return
  }
  clearTimeout(timer)
  if (!props.workspaces.length) {
    indexes.value = {}
    return
  }
  loading = true
  try {
    const result = await invoke<IndexSummary[]>('workspace.indexes', { scope: 'active' })
    if (disposed) return
    readFailed.value = false
    indexes.value = Object.fromEntries(result.map((index) => [index.workspaceId, index]))
    for (const { workspaceId, job } of result) {
      if (!job || submitted.get(workspaceId) !== job.id || ['queued', 'running'].includes(job.status)) continue
      submitted.delete(workspaceId)
      const name = props.workspaces.find((entry) => entry.id === workspaceId)?.name
      if (!name) continue
      if (job.kind === 'index.compact') {
        if (job.status === 'completed') notify('success', tr('indexCompacted', { name, size: fileSize(job.reclaimed, locale.value) }))
        if (job.status === 'failed') notify('error', tr('indexCompactFailed', { name }))
        continue
      }
      if (job.status === 'completed') notify('success', tr('indexRebuildCompleted', { name }))
      if (job.status === 'failed') notify('error', tr('indexRebuildFailed', { name }))
    }
  } catch {
    readFailed.value = true
    indexes.value = {}
  } finally {
    loading = false
    if (requested) {
      requested = false
      void refreshIndexes()
    } else if (!disposed && rows.value.some((row) => row.running)) {
      timer = setTimeout(refreshIndexes, 1200)
    }
  }
}

async function maintain(space: Workspace, compact = false) {
  if (!space.available || pending.value.has(space.id)) return
  pending.value.add(space.id)
  try {
    const job = await workspaceCommand<{ id: string }>(space.id, compact ? 'workspace.compactIndex' : 'workspace.rebuildIndex')
    submitted.set(space.id, job.id)
    notify('info', tr(compact ? 'indexCompacting' : 'indexRebuildStarted', { name: space.name }))
  } catch {
    notify('error', tr(compact ? 'indexCompactFailed' : 'indexRebuildFailed', { name: space.name }))
  } finally {
    await refreshIndexes()
    pending.value.delete(space.id)
  }
}

// The parent refreshes the registry periodically, on reconnect and on explicit refresh.
watch(() => props.workspaces, refreshIndexes, { immediate: true })
onUnmounted(() => {
  disposed = true
  clearTimeout(timer)
})
</script>

<template>
  <section class="workspace-settings" :aria-label="tr('manageWorkspaces')">
    <h1>{{ tr('workspaces') }}</h1>
    <header class="workspace-settings-header">
      <span class="text-muted-foreground">{{ tr('removableDrivesStayRegisteredWhenDisconnected') }}</span>
      <Button type="button" size="sm" variant="outline" :disabled="busy" @click="emit('refresh')">
        <RefreshCw /> {{ tr('refreshStatus') }}
      </Button>
    </header>
    <EmptyState v-if="!workspaces.length" :description="tr('noRegisteredWorkspaces')" />
    <ul v-else class="workspace-settings-list">
      <li v-for="workspace in rows" :key="workspace.id" class="workspace-settings-row" :data-workspace="workspace.id">
        <span class="grid size-9 shrink-0 place-items-center rounded-lg bg-accent text-primary">
          <HardDrive class="size-5" />
        </span>
        <div class="workspace-settings-info">
          <div class="workspace-settings-name">
            <strong :title="workspace.name">{{ workspace.name }}</strong>
            <Badge variant="secondary" :data-tone="workspace.available ? 'success' : 'info'">
              {{ workspace.available ? tr('online') : tr('offline') }}
            </Badge>
          </div>
          <span class="text-muted-foreground text-xs truncate workspace-settings-path" :title="workspace.path">
            {{ workspace.path }}
          </span>
        </div>
        <div class="workspace-settings-actions">
          <Button v-if="workspace.available" type="button" size="sm" variant="outline" class="workspace-cleanup"
            :disabled="busy" :aria-label="tr('cleanTitle') + ' · ' + workspace.name" @click="cleaning = workspace.id">
            {{ tr('cleanTitle') }}
          </Button>
          <Button v-if="workspace.available" type="button" size="sm" variant="outline" class="index-rules"
            :disabled="busy" :aria-label="tr('indexRules') + ' · ' + workspace.name" @click="editing = workspace.id">
            {{ tr('indexRules') }}
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            v-if="!workspace.available"
            :disabled="busy"
            :aria-label="tr('locate', { name: workspace.name })"
            @click="emit('locate', workspace.id)"
          >
            {{ tr('locateFolder') }}
          </Button>
          <Button
            v-else
            type="button"
            size="sm"
            variant="outline"
            class="index-rebuild"
            :disabled="busy || workspace.running || workspace.state === 'loading'"
            :loading="workspace.running && workspace.state !== 'compacting'"
            :aria-label="workspace.info?.resumable && !workspace.running ? tr('indexResume') + ' · ' + workspace.name : tr('indexRebuildNamed', { name: workspace.name })"
            @click="maintain(workspace)"
          >
            <Database v-if="!pending.has(workspace.id) && !workspace.running" />
            {{ tr(workspace.info?.resumable && !workspace.running ? 'indexResume' : 'indexRebuild') }}
          </Button>
          <Button v-if="workspace.available && workspace.info?.bytes" type="button" size="sm" variant="outline"
            class="index-compact" :disabled="busy || workspace.running || pending.has(workspace.id) || workspace.state === 'error'"
            :aria-label="tr('indexCompact') + ' · ' + workspace.name" :title="tr('indexCompactHint')"
            :loading="workspace.state === 'compacting'" @click="maintain(workspace, true)">
            {{ tr('indexCompact') }}
          </Button>
          <Button
            class="text-destructive"
            type="button"
            size="sm"
            variant="ghost"
            :disabled="busy"
            :aria-label="tr('removeWorkspaceNamed', { name: workspace.name })"
            @click="emit('forget', workspace.id)"
          >
            {{ tr('removeFromList') }}
          </Button>
        </div>
        <dl class="index-summary" :data-state="workspace.state">
          <div>
            <dt>{{ tr('indexStatus') }}</dt>
            <dd role="status">
              <span class="index-dot" aria-hidden="true"></span>
              {{ tr(stateLabels[workspace.state]) }}
            </dd>
          </div>
          <div :title="tr('indexCountHint')">
            <dt>{{ tr('indexCount') }}</dt>
            <dd data-index-count>{{ workspace.info?.count?.toLocaleString(locale) ?? '—' }}</dd>
          </div>
          <div>
            <dt>{{ tr('indexSize') }}</dt>
            <dd data-index-size>{{ fileSize(workspace.info?.bytes, locale) }}</dd>
          </div>
          <div>
            <dt>{{ tr('indexUpdatedAt') }}</dt>
            <dd data-index-updated>{{ timestamp(workspace.info?.updatedAt, dateFormat) }}</dd>
          </div>
          <div :title="workspace.info?.usn === 'pending' ? tr('indexJournalPendingHint')
            : workspace.info?.usn && workspace.info.usn !== 'enabled' ? tr('indexJournalFallback') : undefined">
            <dt>USN Journal</dt>
            <dd :data-usn="workspace.info?.usn">
              {{ workspace.info?.usn ? tr(journalLabels[workspace.info.usn]) : '—' }}
            </dd>
          </div>
        </dl>
        <small v-if="workspace.state === 'rebuilding' && workspace.info?.job?.completed" class="text-muted-foreground">
          {{ tr('indexProgress', { count: workspace.info.job.completed.toLocaleString(locale) }) }}
        </small>
        <small v-else-if="workspace.info?.job?.kind === 'index.compact' && workspace.info.job.status === 'completed'" class="text-muted-foreground index-reclaimed">
          {{ tr('indexFreed', { size: fileSize(workspace.info.job.reclaimed, locale) }) }}
        </small>
        <small v-else-if="workspace.info?.job?.skippedNames" class="text-muted-foreground">
          {{ tr('indexSkippedNames', { count: workspace.info.job.skippedNames.toLocaleString(locale) }) }}
        </small>
        <small v-if="workspace.info?.cleanup?.active || workspace.info?.cleanup?.next"
          class="text-muted-foreground basis-full">
          {{ tr(workspace.info.cleanup.mode === 'clean' ? 'cleanAuto' : workspace.info.cleanup.mode === 'scan' ? 'cleanScanOnly' : 'cleanTitle') }}
          · {{ workspace.info.cleanup.active ? tr('running') : tr('cleanNext', { time: dateFormat.format(workspace.info.cleanup.next! * 1000) }) }}
        </small>
      </li>
    </ul>
    <IndexRulesDialog v-if="target" :key="target.id" :workspace-id="target.id" :name="target.name"
      :running="target.running || pending.has(target.id)" @close="editing = ''" @submitted="submittedRules" />
    <CleanupDialog v-if="cleanupTarget" :key="cleanupTarget.id" :workspace-id="cleanupTarget.id"
      :name="cleanupTarget.name" :path="cleanupTarget.path" @close="cleaning = ''" @changed="refreshIndexes" />
  </section>
</template>

<style scoped>
.workspace-settings {
  container: workspace-manager / inline-size;
}

.workspace-settings-header,
.workspace-settings-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
}

.workspace-settings-list {
  list-style: none;
  margin: 12px 0 0;
  padding: 0;
  background: var(--background);
  border: 1px solid var(--border);
  border-radius: var(--radius);
}

.workspace-settings-row {
  padding: 16px 18px;
  min-width: 0;
}

.workspace-settings-row + .workspace-settings-row {
  border-top: 1px solid var(--border);
}

.workspace-settings-info {
  flex: 1 1 160px;
  min-width: 0;
}

.workspace-settings-name {
  display: flex;
  align-items: center;
  gap: 8px;
}

.workspace-settings-name strong {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.workspace-settings-path {
  display: block;
  margin-top: 3px;
}

.workspace-settings-actions {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  margin-inline-start: auto;
}
.index-summary {
  flex: 1 0 100%;
  min-width: 0;
  display: grid;
  grid-template-columns: 1fr 1fr 1fr 1.55fr 1fr;
  gap: 12px;
  margin: 0;
  padding: 12px 14px;
  border-radius: calc(var(--radius) - 2px);
  background: color-mix(in srgb, var(--muted) 55%, transparent);
}
.index-summary dt {
  font-size: 12px;
  color: var(--muted-foreground);
}
.index-summary dd {
  margin: 4px 0 0;
  font-size: 13px;
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}
.index-dot {
  display: inline-block;
  width: 7px;
  height: 7px;
  margin-inline-end: 4px;
  border-radius: 50%;
  background: var(--muted-foreground);
  vertical-align: 1px;
}
[data-state='ready'] .index-dot {
  background: var(--success, #179568);
}
:is([data-state='queued'], [data-state='updating'], [data-state='rebuilding']) .index-dot {
  background: var(--primary);
}
:is([data-state='error'], [data-state='failed'], [data-state='partial']) .index-dot {
  background: var(--destructive);
}
@container workspace-manager (max-width: 680px) {
  .index-summary {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
  .index-summary > div:nth-child(4) {
    grid-column: span 2;
  }
}
@container workspace-manager (max-width: 480px) {
  .workspace-settings-actions {
    flex-basis: 100%;
  }
  .index-summary {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .index-summary > div:nth-child(4) {
    order: 1;
  }
}
</style>
