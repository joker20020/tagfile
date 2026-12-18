<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import { invoke } from '@serpens-app/api/core'
import { CalendarClock, ChevronDown, FolderOpen, Plus, ScanSearch, X } from '@lucide/vue'
import { locale, t as tr } from '@/i18n'
import { fileSize } from '@/lib/fileColumns'
import { workspaceCommand } from '@/services/workspace'
import { confirmAction, notify } from '@/services/notify'
import Modal from '@/components/desktop/Modal.vue'
import Choice from '@/components/desktop/Choice.vue'
import CheckField from '@/components/desktop/CheckField.vue'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { SelectItem } from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsList, TabsTrigger, TabsContent } from '@/components/ui/tabs'

import CleanupLibrary from '@/components/CleanupLibrary.vue'
import { ruleText, type CleanupReport, type CleanupRule as Rule } from '@/lib/cleanup'

interface Plan {
  mode: string
  hours: number
  rules: Rule[]
}
interface Item {
  path: string
  name: string
  modified: number
  size: number
  permanent: boolean
}
interface Report {
  reports?: CleanupReport[]
  matched?: number
  bytes?: number
  limited?: boolean
  scanSkipped?: number
  recycled?: number
  deleted?: number
  deletedBytes?: number
  skipped?: number
  errors?: string[]
}
interface State {
  plan: Plan
  next: number | null
  locations: { drive: boolean; temp?: string; downloads?: string }
  job: { status: string; kind: string; completed: number; result?: Report; error?: string } | null
  limit: number
  token: string | null
  items: Item[]
}

const props = defineProps<{ workspaceId: string; name: string; path: string }>()
const emit = defineEmits<{ close: []; changed: [] }>()
const state = ref<State>()
const plan = ref<Plan>()
const tab = ref('rules')
const expanded = ref(-1)
const editing = ref(-1)
const rulesPanel = ref<HTMLElement>()
const libraryOpened = ref(false)
function changeTab(value: string | number) {
  if (value === 'library') libraryOpened.value = true
  if (value === 'rules' || value === 'preview') editing.value = -1
}
function revealRule(index: number) {
  expanded.value = index
  nextTick(() => rulesPanel.value?.querySelectorAll('section')[index]?.scrollIntoView({ block: 'nearest' }))
}
function addRules(rules: Rule[], index: number) {
  if (!plan.value || locked.value) return
  const start = index < 0 ? plan.value.rules.length : index
  plan.value.rules.splice(start, index < 0 ? 0 : 1, ...rules)
  editing.value = -1
  tab.value = 'rules'
  revealRule(start)
}
function editRule(index: number) {
  editing.value = index
  tab.value = 'yaml'
}
const busy = ref(false)
const selected = ref<number[]>([])
const dirty = computed(() => JSON.stringify(state.value?.plan) !== JSON.stringify(plan.value))
const active = computed(() => ['queued', 'running'].includes(state.value?.job?.status ?? ''))
const locked = computed(() => busy.value || active.value)
const result = computed(() => state.value?.job?.result)
const enabled = computed(() => plan.value?.rules.some(rule => rule.enabled))
const invalid = computed(() => plan.value?.rules.some(rule =>
  !rule.name.trim() || rule.name.length > 80 || (!rule.targets && (
    (!rule.directory && state.value?.locations.drive) || !rule.patterns || rule.patterns.length > 32
    || !rule.patterns.some(part => part.trim()) || rule.patterns.some(part => /[\\/:]/.test(part) || part.length > 255)))
  || !Number.isInteger(rule.days) || rule.days < (rule.report ? 0 : 1) || rule.days > 36500
  || !Number.isInteger(rule.minMiB) || rule.minMiB < 0 || rule.minMiB > 10000000,
) || (plan.value?.mode !== 'off' && !enabled.value))
const chosen = computed(() => selected.value.map(i => state.value!.items[i]).filter(Boolean))
const permanent = computed(() => chosen.value.filter(item => item.permanent))
const bytes = (items: Item[]) => fileSize(items.reduce((total, item) => total + item.size, 0), locale.value)
const date = (value: number) => new Date(value).toLocaleString(locale.value, { dateStyle: 'short', timeStyle: 'short' })
const types = ['cleanTemp', 'cleanLog', 'cleanDownload', 'cleanUserTemp', 'cleanCustom'] as const
let timer: ReturnType<typeof setTimeout>
let disposed = false

function add(type: typeof types[number]) {
  if (!plan.value || !state.value) return
  const locations = state.value.locations
  const temp = type === 'cleanUserTemp'
  const log = type === 'cleanLog'
  const download = type === 'cleanDownload'
  const directory = temp ? locations.temp : download ? locations.downloads : locations.drive && !log && type !== 'cleanCustom' ? locations.temp : undefined
  plan.value.rules.push({
    name: tr(type), directory: directory ?? '', enabled: true, permanent: false, recursive: true, minMiB: 0,
    days: log ? 30 : download ? 14 : 7,
    patterns: temp ? ['*'] : log ? ['*.log', '*.log.*'] : download ? ['*.part', '*.crdownload', '*.download']
      : type === 'cleanCustom' ? [''] : ['*.tmp', '*.temp'],
  })
  revealRule(plan.value.rules.length - 1)
}

async function pick(rule: Rule) {
  busy.value = true
  try {
    const directory = await invoke<string | null>('workspace.chooseExclusion',
      { action: 'open', workspaceId: props.workspaceId }, { timeoutMs: 180_000 })
    if (directory) rule.directory = directory
  } catch {
    notify('error', tr('rulesChooseError'))
  } finally {
    busy.value = false
  }
}

async function request(action: string, values: Record<string, unknown> = {}) {
  clearTimeout(timer)
  const previous = state.value
  busy.value = true
  try {
    const data = await workspaceCommand<State>(props.workspaceId, 'workspace.cleanup', { action, values })
    if (disposed) return
    state.value = data
    if (!plan.value || action === 'save') plan.value = JSON.parse(JSON.stringify(data.plan))
    if (previous?.token !== data.token) selected.value = []
    if (action === 'scan' || action === 'apply' || (!previous && active.value)) tab.value = 'preview'
    if (action === 'save' || (!active.value && data.job?.kind === 'cleanup')) emit('changed')
    if (action === 'save') notify('success', tr('cleanSaved'))
  } catch {
    notify('error', tr('cleanError'))
    if (!previous) emit('close')
  } finally {
    busy.value = false
    if (!disposed && (active.value || state.value?.next || state.value?.token)) {
      timer = setTimeout(() => request('get'), active.value ? 1000 : 30000)
    }
  }
}

async function save() {
  if (!plan.value || invalid.value || locked.value) return
  const data = JSON.parse(JSON.stringify(plan.value)) as Plan
  for (const rule of data.rules) if (rule.patterns) rule.patterns = rule.patterns.map(part => part.trim()).filter(Boolean)
  const risky = data.rules.filter(rule => rule.permanent)
  if (risky.length || data.mode === 'clean') {
    const message = [data.mode === 'clean' ? tr('cleanAutomaticWarning') : '',
      risky.length ? tr('cleanDeleteWarning', { names: risky.map(rule => ruleText(rule)).join(' · ') }) : '',
      tr('cleanSyncWarning')].filter(Boolean).join(' ')
    try {
      await confirmAction(message, tr('cleanConfirmPlan'), tr('cleanSave'))
    } catch { return }
  }
  await request('save', { plan: data, confirmed: true })
}

async function apply() {
  if (!state.value?.token || !chosen.value.length || locked.value || dirty.value) return
  const token = state.value.token
  const indexes = [...selected.value]
  const message = tr('cleanConfirmItems', { total: chosen.value.length, count: permanent.value.length,
    size: bytes(permanent.value) }) + ' ' + tr('cleanSyncWarning')
  try {
    await confirmAction(message, tr('cleanApply'), tr('confirm'))
  } catch { return }
  await request('apply', { token, indexes, confirmed: true })
}

onMounted(() => request('get'))
onUnmounted(() => {
  disposed = true
  clearTimeout(timer)
})
</script>

<template>
  <Modal :model-value="true" :title="tr('cleanTitle')" width="min(94vw, 860px)" height="min(88vh, 720px)"
    @update:model-value="value => { if (!value && !busy) emit('close') }">
    <Skeleton v-if="!plan || !state" class="h-full" />
    <div v-else class="flex flex-col min-h-0 min-w-0 gap-3 cleanup-dialog">
      <div class="shrink-0 text-xs text-muted-foreground truncate" :title="path">{{ path }}</div>
      <Tabs v-model="tab" class="min-h-0 flex-1 gap-3" @update:model-value="changeTab">
        <TabsList class="w-full shrink-0 max-sm:h-auto max-sm:grid max-sm:grid-cols-2">
          <TabsTrigger value="rules">{{ tr('cleanPlan') }}</TabsTrigger>
          <TabsTrigger value="library" class="cr-library">{{ tr('crLibrary') }}</TabsTrigger>
          <TabsTrigger value="yaml" class="cr-editor">{{ tr('crYaml') }}</TabsTrigger>
          <TabsTrigger value="preview">{{ tr('cleanPreview') }} {{ state.items.length || '' }}</TabsTrigger>
        </TabsList>
        <TabsContent value="library" force-mount class="min-h-0 min-w-0 data-[state=inactive]:hidden">
          <CleanupLibrary v-if="libraryOpened" :workspace-id="workspaceId" :rules="plan.rules" :edit="-1"
            :locked="locked" @add="addRules" />
        </TabsContent>
        <TabsContent value="yaml" force-mount class="min-h-0 min-w-0 data-[state=inactive]:hidden">
          <CleanupLibrary yaml :key="editing" :workspace-id="workspaceId" :rules="plan.rules" :edit="editing"
            :locked="locked" @add="addRules" />
        </TabsContent>
        <TabsContent value="rules" class="min-h-0 min-w-0 overflow-y-auto">
          <div ref="rulesPanel" class="grid gap-3 min-w-0 pr-1">
            <div class="grid gap-2 rounded-lg bg-muted/50 p-3">
              <div class="flex items-center gap-2 flex-wrap">
                <CalendarClock class="size-4 text-primary" />
                <Choice v-model="plan.mode" class="flex-1" :aria-label="tr('cleanSchedule')" :disabled="locked">
                  <SelectItem value="off">{{ tr('cleanOff') }}</SelectItem>
                  <SelectItem value="scan">{{ tr('cleanScanOnly') }}</SelectItem>
                  <SelectItem value="clean">{{ tr('cleanAuto') }}</SelectItem>
                </Choice>
                <Choice v-if="plan.mode !== 'off'" :model-value="String(plan.hours)" :disabled="locked"
                  class="flex-1" :aria-label="tr('cleanFrequency')" @update:model-value="value => plan!.hours = Number(value)">
                  <SelectItem v-for="hours in [1, 24, 168]" :key="hours" :value="String(hours)">
                    {{ tr('cleanHours', { count: hours }) }}
                  </SelectItem>
                </Choice>
              </div>
              <p class="text-xs text-muted-foreground leading-relaxed">{{ tr('cleanHelp', { limit: state.limit }) }}</p>
              <p v-if="state.next && !dirty" class="text-xs">{{ tr('cleanNext', { time: date(state.next * 1000) }) }}</p>
            </div>
            <div class="flex flex-wrap gap-1.5">
              <template v-for="type in types" :key="type">
                <Button v-if="type !== 'cleanUserTemp' || state.locations.temp !== undefined" :data-template="type"
                  type="button" variant="outline" size="sm" :disabled="locked || plan.rules.length >= 32" @click="add(type)">
                  <Plus />{{ tr(type) }}
                </Button>
              </template>
            </div>
            <p v-if="!plan.rules.length" class="text-sm py-3 text-muted-foreground">{{ tr('cleanEmpty') }}</p>
            <section v-for="(rule, i) in plan.rules" :key="i" class="grid gap-2 min-w-0 rounded-lg border p-3">
              <div class="flex gap-2 items-center min-w-0">
                <CheckField v-model="rule.enabled" :disabled="locked"><span class="sr-only">{{ tr('cleanEnable') }}</span></CheckField>
                <Button type="button" variant="ghost" size="sm" class="flex-1 min-w-0 justify-start"
                  :aria-expanded="expanded === i" @click="expanded = expanded === i ? -1 : i">
                  <ChevronDown :class="{ 'rotate-180': expanded === i }" />
                  <span class="truncate">{{ ruleText(rule) || tr('cleanCustom') }}</span>
                </Button>
                <span class="text-xs" :class="rule.permanent ? 'text-destructive' : 'text-muted-foreground'">
                  {{ rule.report ? tr('crReport') : rule.permanent ? tr('deletePermanently') : tr('moveToTrash') }}
                </span>
                <Button type="button" variant="ghost" size="icon-sm" :aria-label="tr('remove') + ' ' + rule.name"
                  :disabled="locked" @click="plan.rules.splice(i, 1); expanded = -1"><X /></Button>
              </div>
              <div v-if="expanded === i" class="grid gap-3 min-w-0">
                <div v-if="rule.targets" class="grid gap-2 text-xs min-w-0">
                  <div class="flex gap-2 items-center justify-between">
                    <strong class="break-all">{{ rule.risk }} · {{ rule.id }}</strong>
                    <Button size="xs" variant="outline" class="cr-edit" :disabled="locked" @click="editRule(i)">{{ tr('crEdit') }}</Button>
                  </div>
                  <span v-if="rule.description">{{ ruleText(rule, true) }}</span>
                  <code v-for="target in rule.targets" :key="target.paths.join()" class="text-muted-foreground break-all">
                    {{ target.paths.join(' · ') }}
                    <span v-if="target.include.length"> + {{ target.include.join(', ') }}</span>
                    <span v-if="target.exclude.length"> − {{ target.exclude.join(', ') }}</span>
                  </code>
                </div>
                <template v-else>
                <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <label class="grid gap-1 text-xs">{{ tr('name') }}
                    <Input v-model="rule.name" :disabled="locked" maxlength="80" />
                  </label>
                  <label class="grid gap-1 text-xs">{{ tr('cleanPatterns') }}
                    <Input :model-value="rule.patterns?.join(',')" :disabled="locked" placeholder="*.tmp,*.temp"
                      @update:model-value="value => rule.patterns = String(value).split(/[,，]/)" />
                  </label>
                </div>
                <div class="flex items-center gap-2 min-w-0">
                  <Button type="button" variant="outline" size="sm" class="clean-pick" :disabled="locked" @click="pick(rule)">
                    <FolderOpen />{{ tr('chooseDirectory') }}
                  </Button>
                  <span class="truncate text-xs flex-1" :title="rule.directory">
                    {{ rule.directory || (state.locations.drive ? tr('cleanPickRequired') : tr('workspaceRoot')) }}
                  </span>
                  <Button v-if="rule.directory && !state.locations.drive" type="button" size="xs" variant="ghost"
                    :disabled="locked" @click="rule.directory = ''">{{ tr('reset') }}</Button>
                </div>
                </template>
                <div class="grid grid-cols-2 gap-3">
                  <label class="text-xs grid gap-1">{{ tr('cleanDays') }}
                    <Input type="number" :min="rule.report ? 0 : 1" max="36500" :model-value="rule.days" :disabled="locked"
                      @update:model-value="value => rule.days = Number(value)" />
                  </label>
                  <label class="text-xs grid gap-1">{{ tr('cleanSize') }}
                    <Input type="number" min="0" max="10000000" :model-value="rule.minMiB" :disabled="locked"
                      @update:model-value="value => rule.minMiB = Number(value)" />
                  </label>
                </div>
                <div class="flex flex-wrap gap-4">
                  <CheckField v-model="rule.recursive" :disabled="locked">{{ tr('folderRecursive') }}</CheckField>
                  <CheckField v-if="!rule.report" v-model="rule.permanent" class="text-destructive clean-permanent" :disabled="locked">
                    {{ tr('deletePermanently') }}
                  </CheckField>
                </div>
                <p v-if="rule.permanent" role="alert" class="text-xs text-destructive">{{ tr('cleanPermanentNote') }}</p>
              </div>
              <span v-else class="text-xs truncate text-muted-foreground">
                {{ rule.id || rule.directory || tr('workspaceRoot') }} · {{ rule.patterns?.join(', ') || rule.risk }} · {{ tr('cleanAge', { count: rule.days }) }}
              </span>
            </section>
            <p class="text-xs text-muted-foreground leading-relaxed">{{ tr('cleanProtection') }}</p>
            <p v-if="invalid" role="alert" class="text-xs text-destructive">{{ tr('cleanInvalid') }}</p>
          </div>
        </TabsContent>
        <TabsContent value="preview" class="grid content-start gap-3 min-h-0 min-w-0 overflow-y-auto pr-1">
          <p v-if="active" role="status" class="text-sm">{{ tr('running') }} · {{ state.job?.completed }}</p>
          <p v-else-if="state.job?.error" class="text-destructive text-sm">{{ state.job.error }}</p>
          <p v-else-if="state.job?.status === 'cancelled'" class="text-sm">{{ tr('canceled') }}</p>
          <div v-else-if="result" class="grid gap-1 text-sm bg-muted/50 rounded-lg p-3">
            <div v-for="report in result.reports" :key="report.id + report.directory"
              class="cr-report grid gap-1 border-b pb-2 mb-1">
              <strong class="text-xs">{{ tr('crReport') }} · {{ ruleText(report) }}</strong>
              <span class="break-all text-xs text-muted-foreground">{{ report.directory || tr('workspaceRoot') }}</span>
              {{ tr('cleanMatches', { count: report.count, size: fileSize(report.bytes, locale) }) }}
            </div>
            <span v-if="result.matched !== undefined && (result.matched || !result.reports?.length)">
              {{ tr('cleanMatches', { count: result.matched, size: fileSize(result.bytes, locale) }) }}
            </span>
            <span v-if="result.deleted !== undefined">
              {{ tr('cleanReport', { trash: result.recycled, deleted: result.deleted, size: fileSize(result.deletedBytes, locale), skipped: result.skipped }) }}
            </span>
            <span v-if="result.scanSkipped">{{ tr('cleanSkipped', { count: result.scanSkipped }) }}</span>
            <span v-if="result.limited" class="text-xs">{{ tr('cleanLimit', { count: state.limit }) }}</span>
            <span v-for="path in result.errors" :key="path" class="text-xs truncate" :title="path">{{ path }}</span>
          </div>
          <p v-if="!state.items.length && !active && !result" class="text-sm text-muted-foreground">{{ tr('cleanNoPreview') }}</p>
          <p v-if="!state.items.length && result?.matched && result.deleted === undefined" class="text-xs">{{ tr('cleanExpired') }}</p>
          <template v-if="state.items.length && !active">
            <CheckField :model-value="selected.length === state.items.length"
              @change="value => selected = value ? state!.items.map((_, i) => i) : []">
              {{ tr('cleanSelect', { count: selected.length, size: bytes(chosen) }) }}
            </CheckField>
            <ul class="divide-y border rounded-lg min-w-0">
              <li v-for="(item, i) in state.items" :key="item.path" class="flex items-center gap-3 px-3 py-2">
                <CheckField class="flex-1 min-w-0 clean-item" :model-value="selected.includes(i)"
                  @change="value => selected = value ? [...selected, i] : selected.filter(index => index !== i)">
                  <span class="min-w-0 grid gap-1">
                    <span class="truncate" :title="item.path">{{ item.path }}</span>
                    <span class="text-xs text-muted-foreground truncate">{{ item.name }} · {{ date(item.modified) }}</span>
                  </span>
                </CheckField>
                <span class="text-xs tabular-nums">{{ fileSize(item.size, locale) }}</span>
                <span class="text-xs" :class="{ 'text-destructive': item.permanent }">
                  {{ item.permanent ? tr('deletePermanently') : tr('moveToTrash') }}
                </span>
              </li>
            </ul>
          </template>
        </TabsContent>
      </Tabs>
      <div v-if="tab === 'rules' || tab === 'preview'" class="flex shrink-0 justify-end flex-wrap gap-2 border-t pt-3">
        <Button v-if="active" size="sm" variant="outline" :disabled="busy" @click="request('cancel')">{{ tr('cancel') }}</Button>
        <template v-else>
          <Button size="sm" variant="outline" class="clean-scan" :disabled="busy || dirty || !enabled" @click="request('scan')">
            <ScanSearch />{{ tr('cleanScan') }}
          </Button>
          <Button v-if="tab === 'rules' || dirty" size="sm" class="clean-save" :disabled="busy || invalid || !dirty" @click="save">
            {{ tr('cleanSave') }}
          </Button>
          <Button v-else-if="state.items.length" size="sm" class="clean-apply" :variant="permanent.length ? 'destructive' : 'default'"
            :disabled="busy || !selected.length" @click="apply">{{ tr('cleanApply') }}</Button>
        </template>
      </div>
    </div>
  </Modal>
</template>
