<script setup lang="ts">
import { t as tr } from '@/i18n'
import SectionPanel from '@/components/desktop/SectionPanel.vue'
import Choice from '@/components/desktop/Choice.vue'
import CheckField from '@/components/desktop/CheckField.vue'
import EmptyState from '@/components/desktop/EmptyState.vue'
import Notice from '@/components/desktop/Notice.vue'
import Disclosure from '@/components/desktop/Disclosure.vue'
import { Accordion } from '@/components/ui/accordion'
import { SelectItem } from '@/components/ui/select'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Slider } from '@/components/ui/slider'
import { computed, ref, shallowRef, watch } from 'vue'
import {
  Check,
  Network as Connection,
  File as Document,
  FolderOpen as FolderOpened,
  List,
  Lock,
  Sparkles as MagicStick,
  RefreshCw as Refresh,
  Settings2 as Setting,
  Video as VideoCamera,
  PanelBottom as View,
  TriangleAlert as Warning,
} from '@lucide/vue'
import { integrationAction } from '../services/workspace'
import { notify } from '../services/notify'
import { modelProviders, type ModelProvider } from '@/lib/modelProviders'

interface Model {
  provider?: ModelProvider
  endpoint: string
  model: string
  hasKey: boolean
}
interface Capabilities {
  text: boolean
  image: boolean
  structured: boolean
  errors: Record<string, string>
}
interface Clip {
  start: number
  end: number
}
interface VideoInfo {
  duration: number
  maxClipSeconds: number
  maxFrames: number
}
interface Suggestion {
  id: string
  entryId: string
  kind: string
  key: string
  value: unknown
  status: string
  evidence?: { excerpt?: string; page?: number | null; segment?: number | null; timeSeconds?: number }
  source?: { model?: string }
}
interface Preview {
  entryId: string
  path?: string
  model?: string
  endpoint?: string
  error?: string
  coverage?: { clip?: Clip }
  segments?: { page?: number; segment: number; text: string }[]
  images?: { page?: number; timeSeconds?: number; width: number; height: number; data: string }[]
}
const props = withDefaults(
  defineProps<{
    workspaceId: string
    entryIds?: string[]
    directoryId?: string | null
    targetLabel?: string
    canBindExternal?: boolean
    contextual?: boolean
    resultsRevision: number
  }>(),
  { entryIds: () => [], directoryId: null, targetLabel: '', canBindExternal: false, contextual: false },
)
const emit = defineEmits<{ changed: [] }>()
const settings = ref<Record<string, Model | null>>({})
const role = ref('text')
const provider = ref<ModelProvider>('deepseek')
const preset = computed(() => modelProviders[provider.value])
const suggestedModels = computed(() => role.value === 'vision' ? preset.value.vision : preset.value.text)
const endpoint = ref('')
const model = ref('')
const apiKey = ref('')
const clearKey = ref(false)
const savedModel = computed(() => settings.value[role.value])
const sameService = computed(() => (savedModel.value?.provider ?? 'custom') === provider.value &&
  savedModel.value?.endpoint === endpoint.value.trim())
const reuseKey = computed(() => sameService.value && savedModel.value?.hasKey && !clearKey.value)
const needsKey = computed(() => !reuseKey.value && (provider.value !== 'custom' ||
  (savedModel.value?.hasKey && !clearKey.value)))
const dirty = computed(() => !sameService.value || model.value.trim() !== savedModel.value?.model ||
  !!apiKey.value || clearKey.value)
const capabilities = ref<Capabilities | null>(null)
const checks = computed(() => {
  const result = capabilities.value
  if (!result) return []
  const labels = { text: tr('text'), image: tr('testImage'), structured: tr('testTools') }
  return (['text', 'image', 'structured'] as const)
    .filter((key) => key !== 'image' || role.value === 'vision')
    .map((key) => ({ key, label: labels[key], passed: result[key], error: result.errors?.[key] }))
})
const busy = ref(false)
const background = ref(false)
const autoWrite = ref(false)
const allowExternal = ref(false)
const previews = ref<Preview[]>([])
const previewToken = ref('')
// The isolated IPC frame must be able to structured-clone the approved range.
const previewClip = shallowRef<Readonly<Clip> | null>(null)
const videoInfo = ref<VideoInfo | null>(null)
const videoProbeBusy = ref(false)
const videoProbeError = ref(false)
const clipStart = ref<number | null>(null)
const clipEnd = ref<number | null>(null)
const approved = ref(false)
const suggestions = ref<Suggestion[]>([])
const previewedIds = ref<string[]>([])
const editing = ref('')
const editedValue = ref('')
const modelSections = ref<string[]>(['model'])
const permissionSections = ref<string[]>([])
const previewSections = ref<string[]>([])
const statuses: Record<string, string> = {
  get pending() {
    return tr('pendingReview')
  },
  get committed() {
    return tr('accepted')
  },
  get rejected() {
    return tr('rejected')
  },
  get stale() {
    return tr('expired')
  },
  get undone() {
    return tr('undone')
  },
}
const modelCount = computed(() => Object.values(settings.value).filter(Boolean).length)
const scopedSuggestions = computed(() => {
  if (!props.contextual) return suggestions.value
  const ids = new Set([...props.entryIds, ...previewedIds.value])
  return suggestions.value.filter((suggestion) => ids.has(suggestion.entryId))
})
const pendingCount = computed(
  () => scopedSuggestions.value.filter((suggestion) => suggestion.status === 'pending').length,
)
const probeEntryId = computed(() => (props.contextual && props.entryIds.length === 1 ? props.entryIds[0] : ''))
const clipError = computed(() => {
  const info = videoInfo.value
  const start = clipStart.value
  const end = clipEnd.value
  if (!info) return ''
  if (
    start == null ||
    end == null ||
    !Number.isFinite(start) ||
    !Number.isFinite(end) ||
    start < 0 ||
    end > info.duration ||
    start >= end
  ) {
    return tr('chooseAValidRangeWithThe')
  }
  return end - start > info.maxClipSeconds ? tr('clipsCanBeUpToSeconds', { seconds: info.maxClipSeconds }) : ''
})
const selectedClip = computed<Clip | null>(() =>
  videoInfo.value && !clipError.value && clipStart.value != null && clipEnd.value != null
    ? { start: clipStart.value, end: clipEnd.value }
    : null,
)
const rangeValue = computed(() => [clipStart.value ?? 0, clipEnd.value ?? videoInfo.value?.duration ?? 0])
const frameCount = computed(() => previews.value.reduce((count, item) => count + (item.images?.length ?? 0), 0))
const canPreview = computed(
  () =>
    !busy.value &&
    !videoProbeBusy.value &&
    !videoProbeError.value &&
    (videoInfo.value ? Boolean(settings.value.vision && selectedClip.value) : modelCount.value > 0),
)
let videoProbeVersion = 0
let previewVersion = 0

async function call<T>(action: string, values: Record<string, unknown> = {}, workspace = false) {
  return integrationAction<T>('ai', action, values, workspace ? props.workspaceId : undefined)
}

async function run(work: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  try {
    await work()
  } catch {
    notify('error', tr('aiActionFailedCheckModelCapabilities'))
  } finally {
    busy.value = false
  }
}

function formatTime(seconds: number) {
  const milliseconds = Math.round(seconds * 1000)
  const whole = Math.floor(milliseconds / 1000)
  const hours = Math.floor(whole / 3600)
  const minutes = String(Math.floor(whole / 60) % 60).padStart(2, '0')
  const clockSeconds = String(whole % 60).padStart(2, '0')
  const fractional = milliseconds % 1000
  const fraction = fractional ? `.${String(fractional).padStart(3, '0').replace(/0+$/, '')}` : ''
  return `${hours ? `${hours}:` : ''}${minutes}:${clockSeconds}${fraction}`
}

function setSliderRange(value: number | number[]) {
  if (!Array.isArray(value) || value.length !== 2) return
  clipStart.value = value[0]
  clipEnd.value = value[1]
}

async function probeVideo() {
  const version = ++videoProbeVersion
  const entryId = probeEntryId.value
  videoInfo.value = null
  videoProbeError.value = false
  videoProbeBusy.value = Boolean(props.workspaceId && entryId)
  clipStart.value = null
  clipEnd.value = null
  if (!videoProbeBusy.value) return
  try {
    const info = await call<VideoInfo | null>('videoInfo', { entryId }, true)
    if (version !== videoProbeVersion || !info) return
    videoInfo.value = info
    clipStart.value = 0
    clipEnd.value = Math.min(info.duration, info.maxClipSeconds)
  } catch {
    if (version === videoProbeVersion) videoProbeError.value = true
  } finally {
    if (version === videoProbeVersion) videoProbeBusy.value = false
  }
}

function showModel() {
  const config = savedModel.value
  selectProvider(config ? config.provider ?? 'custom' : 'deepseek')
}

function selectProvider(id: string) {
  if (!Object.hasOwn(modelProviders, id)) return
  provider.value = id as ModelProvider
  const config = (savedModel.value?.provider ?? 'custom') === id ? savedModel.value : null
  endpoint.value = config?.endpoint ?? preset.value.endpoint
  model.value = config?.model ?? suggestedModels.value[0] ?? ''
  apiKey.value = ''
  clearKey.value = false
  capabilities.value = null
}

async function testConnection() {
  if (dirty.value || !savedModel.value) return
  await run(async () => {
    capabilities.value = null
    capabilities.value = await call<Capabilities>('test', { role: role.value })
  })
}

async function reload() {
  settings.value = await call<Record<string, Model | null>>('state')
  modelSections.value = modelCount.value ? [] : ['model']
  showModel()
  if (!props.workspaceId) return
  if (props.contextual && props.directoryId !== null) {
    const rules = await call<
      {
        directoryId: string
        background: boolean
        autoWrite: boolean
        allowExternal: boolean
      }[]
    >('rules', {}, true)
    const rule = rules.find((item) => item.directoryId === props.directoryId)
    background.value = rule?.background ?? false
    autoWrite.value = rule?.autoWrite ?? false
    allowExternal.value = rule?.allowExternal ?? false
  }
  await refresh()
}

async function refresh() {
  const id = props.workspaceId
  const rows = await call<Suggestion[]>(
    'suggestions',
    props.contextual && props.entryIds.length === 1 && props.directoryId === null
      ? { entryId: props.entryIds[0] }
      : {},
    true,
  )
  if (props.workspaceId === id) suggestions.value = rows
}

async function configure() {
  if (!model.value.trim() || !endpoint.value.trim() || (needsKey.value && !apiKey.value.trim())) return
  await run(async () => {
    settings.value = await call('configure', {
      role: role.value,
      provider: provider.value,
      endpoint: endpoint.value.trim(),
      model: model.value.trim(),
      ...(clearKey.value ? { apiKey: '' } : apiKey.value.trim() ? { apiKey: apiKey.value.trim() } : {}),
    })
    showModel()
    clearPreview()
    notify('success', tr('modelSettingsSaved'))
  })
}

async function preview() {
  if (!canPreview.value) return
  await run(async () => {
    clearPreview()
    const version = previewVersion
    const clip = selectedClip.value
    const result = await call<{ entries: Preview[]; token: string | null }>(
      'preview',
      {
        entryIds: [...props.entryIds],
        directoryId: props.directoryId,
        ...(clip && { clip }),
      },
      true,
    )
    if (version !== previewVersion) return
    previews.value = result.entries
    previewedIds.value = previews.value.filter((item) => !item.error).map((item) => item.entryId)
    previewSections.value = result.entries.map((item) => item.entryId)
    previewToken.value = result.token ?? ''
    previewClip.value = clip
    if (!result.entries.length) notify('info', tr('noSupportedFilesInTheSelected'))
  })
}

async function analyze() {
  if (!approved.value || !previewToken.value) return
  await run(async () => {
    await call(
      'analyze',
      {
        entryIds: previews.value.filter((item) => !item.error).map((item) => item.entryId),
        directoryId: props.directoryId,
        previewToken: previewToken.value,
        ...(previewClip.value && { clip: previewClip.value }),
      },
      true,
    )
    clearPreview()
    notify('success', tr('analysisQueuedRefreshSuggestionsWhenIt'))
  })
}

async function review(suggestion: Suggestion, decision: string, change = false) {
  await run(async () => {
    let value: unknown = editedValue.value
    if (change && typeof suggestion.value !== 'string') value = JSON.parse(editedValue.value)
    await call('review', { suggestionId: suggestion.id, decision, ...(change ? { value } : {}) }, true)
    editing.value = ''
    await refresh()
    emit('changed')
  })
}

async function savePermission() {
  if (props.directoryId === null) return
  await run(async () => {
    await call(
      'permission',
      {
        directoryId: props.directoryId,
        background: background.value,
        autoWrite: autoWrite.value,
        allowExternal: allowExternal.value,
      },
      true,
    )
    clearPreview()
    if (props.canBindExternal) await probeVideo()
    notify('success', tr('workspacePermissionsSaved'))
  })
}

function clearPreview() {
  previewVersion += 1
  approved.value = false
  previewToken.value = ''
  previewClip.value = null
  previews.value = []
  previewSections.value = []
}

watch(role, showModel)
watch(endpoint, () => {
  apiKey.value = ''
  clearKey.value = false
}, { flush: 'sync' })
watch([model, endpoint, apiKey, clearKey], () => { capabilities.value = null })
watch(
  () => props.workspaceId,
  () => {
    clearPreview()
    previewedIds.value = []
    suggestions.value = []
    editing.value = ''
    void run(reload)
  },
  { immediate: true },
)
watch([() => props.entryIds.join(','), () => props.directoryId, clipStart, clipEnd], clearPreview, {
  flush: 'sync',
})
watch(
  [() => props.workspaceId, probeEntryId],
  () => {
    void probeVideo()
  },
  { immediate: true },
)
watch(
  () => props.resultsRevision,
  () => {
    if (props.workspaceId)
      void refresh().catch(() => {
        /* Manual refresh remains available. */
      })
  },
)
</script>

<template>
  <section class="ai-view" :aria-label="tr('aiFileAnalysis')" :aria-busy="busy">
    <div v-if="!contextual" class="ai-heading">
      <span class="glyph text-primary large" aria-hidden="true"><MagicStick /></span>
      <div>
        <h2>{{ tr('aiModelsAndSuggestions') }}</h2>
      </div>
    </div>

    <SectionPanel class="ai-model">
      <Accordion type="multiple" v-model="modelSections">
        <Disclosure value="model" :title="tr('modelSettings')">
          <template #title>
            <span class="collapse-title">
              <span class="glyph" aria-hidden="true"><Setting /></span>
              {{ tr('modelSettings') }}
              <Badge variant="secondary" :data-tone="modelCount ? 'success' : 'info'">
                {{ modelCount ? tr('configured', { modelCount }) : tr('notConfigured') }}
              </Badge>
            </span>
          </template>
          <form class="ai-config-form" @submit.prevent="configure">
            <div class="field">
              <span class="field-label">{{ tr('modelType') }}</span>
              <div class="field-control">
                <Choice :aria-label="tr('modelType')" v-model="role" :disabled="busy">
                  <SelectItem value="text">{{ tr('text') }}</SelectItem>
                  <SelectItem value="vision">{{ tr('multimodal') }}</SelectItem>
                </Choice>
              </div>
            </div>
            <div class="field">
              <span class="field-label">{{ tr('modelProvider') }}</span>
              <div class="field-control">
                <Choice
                  :aria-label="tr('modelProvider')"
                  :model-value="provider"
                  :disabled="busy"
                  @update:model-value="selectProvider"
                >
                  <SelectItem v-for="(item, id) in modelProviders" :key="id" :value="id">
                    {{ id === 'custom' ? tr('customEndpoint') : item.name }}
                  </SelectItem>
                </Choice>
              </div>
            </div>
            <div class="field ai-span">
              <span class="field-label">{{ tr('modelName') }}</span>
              <div class="field-control">
                <Input :aria-label="tr('modelName')" v-model="model" :disabled="busy" :placeholder="tr('modelHint')" required />
                <Button
                  v-for="id in suggestedModels"
                  :key="id"
                  type="button"
                  size="xs"
                  :variant="id === model ? 'secondary' : 'outline'"
                  :aria-pressed="id === model"
                  :disabled="busy"
                  @click="model = id"
                >{{ id }}</Button>
              </div>
              <p v-if="role === 'vision'" class="mt-1 text-xs text-muted-foreground">{{ tr('visionModelHint') }}</p>
            </div>
            <div class="field ai-span">
              <span class="field-label">{{ tr('apiEndpoint') }}</span>
              <div class="field-control">
                <Input
                  :aria-label="tr('apiEndpoint')"
                  v-model="endpoint"
                  type="url"
                  :disabled="busy"
                  required
                  placeholder="http://127.0.0.1:8000/v1"
                />
              </div>
            </div>
            <div class="field ai-span">
              <span class="field-label">{{ tr('apiKey') }}</span>
              <div class="field-control">
                <Input
                  :aria-label="tr('apiKey')"
                  v-model="apiKey"
                  type="password"
                  autocomplete="off"
                  :disabled="busy || clearKey"
                  :required="!!needsKey"
                  :placeholder="reuseKey ? tr('saved') : savedModel?.hasKey && !clearKey ? tr('newModelKey') : ''"
                />
                <CheckField v-if="provider === 'custom' && savedModel?.hasKey" v-model="clearKey" :disabled="busy">
                  {{ tr('clearModelKey') }}
                </CheckField>
              </div>
            </div>
            <div class="flex items-center flex-wrap gap-2 ai-span">
              <Button type="submit" size="sm" variant="default" :disabled="busy || !dirty">{{ tr('saveSettings') }}</Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                :disabled="busy || dirty || !savedModel"
                @click="testConnection"
              >
                <Connection />
                {{ tr('testConnection') }}
              </Button>
              <span v-if="dirty" class="text-xs text-muted-foreground">{{ tr('saveBeforeTesting') }}</span>
            </div>
            <div v-if="checks.length" class="ai-span grid gap-1.5 text-xs" role="status">
              <div v-for="check in checks" :key="check.key" class="flex flex-wrap items-center gap-2">
                <Badge variant="secondary" :data-tone="check.passed ? 'success' : 'danger'">
                  {{ check.label }} · {{ check.passed ? tr('testPassed') : tr('testFailed') }}
                </Badge>
                <span v-if="!check.passed" class="text-destructive">{{ check.error }}</span>
              </div>
            </div>
          </form>
        </Disclosure>
      </Accordion>
    </SectionPanel>

    <template v-if="workspaceId">
      <SectionPanel v-if="contextual" :aria-label="tr('analysisScope')">
        <template #header>
          <div class="ai-card-heading analysis-heading">
            <span class="glyph" aria-hidden="true">
              <component :is="videoInfo ? VideoCamera : entryIds.length ? Document : FolderOpened" />
            </span>
            <div>
              <h3>{{ tr('analysisScope') }}</h3>
              <span class="text-muted-foreground analysis-target" :title="targetLabel">
                {{ targetLabel || tr('currentWorkspace') }}
              </span>
            </div>
            <Button type="button" size="sm" variant="default" :disabled="!canPreview" @click="preview">
              <View />
              {{ videoInfo ? tr('previewFrames') : tr('previewInput') }}
            </Button>
          </div>
        </template>
        <span class="text-muted-foreground" v-if="videoProbeBusy" role="status">{{ tr('checkingFiles') }}</span>
        <div class="flex items-center flex-wrap gap-2" v-else-if="videoProbeError">
          <span class="text-destructive" role="status">{{ tr('couldNotReadVideoInformation') }}</span>
          <Button type="button" size="sm" variant="outline" :disabled="busy" @click="probeVideo">
            {{ tr('retry') }}
          </Button>
        </div>
        <section v-else-if="videoInfo" class="video-range" :aria-label="tr('videoClip')">
          <div class="video-range-heading">
            <strong>{{ tr('videoClip') }}</strong>
            <span class="text-muted-foreground">
              {{
                tr('durationPreviewUpToFrames', {
                  time: formatTime(videoInfo.duration),
                  maxFrames: videoInfo.maxFrames,
                })
              }}
            </span>
          </div>
          <Slider
            :model-value="rangeValue"
            :max="videoInfo.duration"
            :step="0.1"
            :disabled="busy"
            :labels="[tr('clipStart'), tr('clipEnd')]"
            :format="formatTime"
            @update:model-value="(value) => value && setSliderRange(value)"
          />
          <form class="video-clock" @submit.prevent="preview">
            <div class="field">
              <span class="field-label">{{ tr('startS') }}</span>
              <div class="field-control">
                <Input
                  type="number"
                  :model-value="clipStart ?? undefined"
                  @update:model-value="clipStart = $event === '' ? null : Number($event)"
                  :min="0"
                  :max="videoInfo.duration"
                  :step="0.1"
                  :disabled="busy"
                  :aria-label="tr('videoStartInSeconds')"
                />
              </div>
            </div>
            <div class="field">
              <span class="field-label">{{ tr('endS') }}</span>
              <div class="field-control">
                <Input
                  type="number"
                  :model-value="clipEnd ?? undefined"
                  @update:model-value="clipEnd = $event === '' ? null : Number($event)"
                  :min="0"
                  :max="videoInfo.duration"
                  :step="0.1"
                  :disabled="busy"
                  :aria-label="tr('videoEndInSeconds')"
                />
              </div>
            </div>
          </form>
          <span class="text-destructive" v-if="clipError" role="status">{{ clipError }}</span>
          <span class="text-muted-foreground" v-else>
            {{ tr('selectUpToSeconds', { seconds: videoInfo.maxClipSeconds }) }}
          </span>
          <Notice v-if="!settings.vision" tone="info" :title="tr('setUpAMultimodalModelThat')" />
        </section>
        <Accordion type="multiple" v-if="directoryId !== null" v-model="permissionSections">
          <Disclosure value="permission" :title="tr('folderOrLinkPermissions')">
            <template #title>
              <span class="collapse-title">
                <span class="glyph" aria-hidden="true"><Lock /></span>
                {{ tr('folderOrLinkPermissions') }}
              </span>
            </template>
            <div class="ai-stack">
              <span v-if="targetLabel" :title="targetLabel" class="text-muted-foreground analysis-target">
                {{ targetLabel }}
              </span>
              <div class="ai-options">
                <CheckField v-model="background">{{ tr('backgroundAnalysis') }}</CheckField>
                <CheckField v-model="autoWrite">{{ tr('fillMissingValuesAutomatically') }}</CheckField>
                <CheckField v-if="canBindExternal" v-model="allowExternal">
                  {{ tr('allowAnalysisOfThisExternalLink') }}
                </CheckField>
              </div>
              <div>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  :disabled="busy || directoryId === null"
                  @click="savePermission"
                >
                  {{ tr('savePermissions') }}
                </Button>
              </div>
            </div>
          </Disclosure>
        </Accordion>
      </SectionPanel>

      <SectionPanel v-if="contextual && previews.length" :aria-label="tr('contentToSend')">
        <template #header>
          <div class="ai-card-heading">
            <span class="glyph" aria-hidden="true"><View /></span>
            <h3>{{ tr('contentToSend') }}</h3>
            <Badge variant="secondary" data-tone="info">
              {{ previewClip ? tr('frames', { frameCount }) : tr('fileCount', { count: previews.length }) }}
            </Badge>
          </div>
        </template>
        <Accordion type="multiple" v-model="previewSections">
          <Disclosure
            v-for="item in previews"
            :key="item.entryId"
            :value="item.entryId"
            :title="item.path || item.entryId"
          >
            <template #title>
              <span class="collapse-title preview-title">
                <span class="glyph" aria-hidden="true"><component :is="item.error ? Warning : Document" /></span>
                <span>{{ item.path || item.entryId }}</span>
                <Badge variant="secondary" v-if="item.model" data-tone="info">{{ item.model }}</Badge>
              </span>
            </template>
            <div class="ai-stack">
              <Notice v-if="item.error" :title="item.error" tone="error" />
              <span v-else-if="item.endpoint" class="text-muted-foreground preview-endpoint">
                {{ tr('sendTo') }}
                <code>{{ item.endpoint }}</code>
              </span>
              <span class="text-muted-foreground" v-if="item.coverage?.clip">
                {{ tr('timeRange') }} {{ formatTime(item.coverage.clip.start) }}–{{
                  formatTime(item.coverage.clip.end)
                }}
              </span>
              <pre v-for="segment in item.segments" :key="segment.segment" class="preview-segment">{{
                segment.text
              }}</pre>
              <div
                v-if="item.images?.length"
                class="preview-images"
                :class="{ 'preview-video': item.coverage?.clip }"
              >
                <figure v-for="(image, index) in item.images" :key="index">
                  <img
                    class="analysis-preview"
                    :src="image.data"
                    style="object-fit: contain"
                    :alt="
                      image.timeSeconds != null
                        ? tr('frameAt', { time: formatTime(image.timeSeconds) })
                        : tr('imageToAnalyze') + ' ' + (image.page ?? index + 1)
                    "
                  />
                  <figcaption v-if="image.timeSeconds != null">
                    <strong>{{ formatTime(image.timeSeconds) }}</strong>
                    · {{ image.width }} × {{ image.height }}
                  </figcaption>
                  <figcaption v-else>
                    {{ image.width }} × {{ image.height }}
                    <span v-if="image.page">{{ tr('page') }} {{ image.page }}</span>
                  </figcaption>
                </figure>
              </div>
            </div>
          </Disclosure>
        </Accordion>
        <div v-if="previewToken" class="ai-approval">
          <CheckField v-model="approved">
            {{ previewClip ? tr('sendTheFramesAboveToThe') : tr('sendTheContentAboveToThe') }}
          </CheckField>
          <Button type="button" size="sm" variant="default" :disabled="busy || !approved" @click="analyze">
            <MagicStick />
            {{ tr('startAnalysis') }}
          </Button>
        </div>
      </SectionPanel>

      <SectionPanel v-if="!contextual || entryIds.length || previewedIds.length" :aria-label="tr('suggestions')">
        <template #header>
          <div class="ai-card-heading">
            <span class="glyph" aria-hidden="true"><List /></span>
            <h3>{{ tr('suggestions') }}</h3>
            <Badge variant="secondary" v-if="pendingCount" data-tone="success">
              {{ tr('pending', { pendingCount }) }}
            </Badge>
            <Button
              type="button"
              size="sm"
              variant="outline"
              class="ai-refresh"
              :disabled="busy"
              @click="run(refresh)"
            >
              <Refresh />
              {{ tr('refreshSuggestions') }}
            </Button>
          </div>
        </template>
        <EmptyState v-if="!scopedSuggestions.length" :description="tr('noSuggestionsYet')" />
        <ul v-else class="suggestions">
          <li v-for="suggestion in scopedSuggestions" :key="suggestion.id">
            <SectionPanel class="suggestion-card">
              <div class="ai-stack">
                <div class="suggestion-heading">
                  <Badge variant="secondary" data-tone="info">
                    {{ suggestion.kind === 'tag' ? tr('tags') : tr('field') }}
                  </Badge>
                  <strong>{{ suggestion.key }}</strong>
                  <span v-if="suggestion.kind !== 'tag' || suggestion.value !== suggestion.key">
                    {{ suggestion.value ?? tr('empty') }}
                  </span>
                  <Badge
                    variant="secondary"
                    class="suggestion-status"
                    :data-tone="
                      suggestion.status === 'pending' || suggestion.status === 'committed' ? 'success' : 'info'
                    "
                  >
                    {{ statuses[suggestion.status] || suggestion.status }}
                  </Badge>
                </div>
                <div v-if="suggestion.evidence || suggestion.source?.model" class="suggestion-evidence">
                  <div class="flex items-center flex-wrap gap-2">
                    <span class="glyph" aria-hidden="true"><Document /></span>
                    <span class="text-muted-foreground" v-if="suggestion.evidence?.timeSeconds != null">
                      {{ tr('videoFrame') }} {{ formatTime(suggestion.evidence.timeSeconds) }}
                    </span>
                    <span class="text-muted-foreground" v-else-if="suggestion.evidence?.page != null">
                      {{ tr('evidencePage', { page: suggestion.evidence.page }) }}
                    </span>
                    <span class="text-muted-foreground" v-if="suggestion.evidence?.segment != null">
                      {{ tr('segment', { segment: suggestion.evidence.segment }) }}
                    </span>
                    <span class="text-muted-foreground" v-if="suggestion.source?.model">
                      {{ suggestion.source.model }}
                    </span>
                  </div>
                  <blockquote v-if="suggestion.evidence?.excerpt">{{ suggestion.evidence.excerpt }}</blockquote>
                </div>
                <form
                  v-if="editing === suggestion.id"
                  class="ai-edit"
                  @submit.prevent="review(suggestion, 'accept', true)"
                >
                  <div class="field">
                    <div class="field-control">
                      <Input v-model="editedValue" :aria-label="tr('editSuggestedValue')" />
                    </div>
                  </div>
                  <div class="flex items-center flex-wrap gap-2">
                    <Button type="submit" size="sm" variant="default" :disabled="busy">
                      {{ tr('applyChange') }}
                    </Button>
                    <Button type="button" size="sm" variant="outline" :disabled="busy" @click="editing = ''">
                      {{ tr('cancel') }}
                    </Button>
                  </div>
                </form>
                <div class="flex items-center flex-wrap gap-2" v-else-if="suggestion.status === 'pending'">
                  <Button
                    type="button"
                    size="sm"
                    variant="default"
                    :disabled="busy"
                    @click="review(suggestion, 'accept')"
                  >
                    <Check />
                    {{ tr('accept') }}
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    :disabled="busy"
                    @click="
                      editing = suggestion.id;
                      editedValue =
                        typeof suggestion.value === 'string' ? suggestion.value : JSON.stringify(suggestion.value)
                    "
                  >
                    {{ tr('edit') }}
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    :disabled="busy"
                    @click="review(suggestion, 'reject')"
                  >
                    {{ tr('reject') }}
                  </Button>
                </div>
                <div v-else-if="suggestion.status === 'committed'">
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    :disabled="busy"
                    @click="review(suggestion, 'undo')"
                  >
                    {{ tr('undo') }}
                  </Button>
                </div>
              </div>
            </SectionPanel>
          </li>
        </ul>
      </SectionPanel>
    </template>
    <EmptyState v-else :description="tr('noWorkspaceSelected')">
      <span class="text-muted-foreground">{{ tr('openAWorkspaceToAnalyzeFiles') }}</span>
    </EmptyState>
  </section>
</template>

<style scoped>
.ai-view {
  --section-padding: 14px;
}
.ai-view,
.ai-stack,
.ai-options,
.suggestions {
  display: grid;
  gap: 10px;
  min-width: 0;
}
.ai-heading,
.ai-card-heading,
.collapse-title,
.suggestion-heading,
.ai-approval,
.ai-edit {
  display: flex;
  align-items: center;
  gap: 8px;
}
.ai-heading {
  padding-block: 4px;
}
.ai-heading h2,
.ai-card-heading h3 {
  margin: 0;
}
.ai-heading h2 {
  font-size: 1.4rem;
}
.ai-card-heading {
  flex-wrap: wrap;
}
.ai-card-heading h3 {
  font-size: 1rem;
}
.ai-card-heading h3,
.analysis-heading > div {
  flex: 1;
}
.ai-card-heading > .glyph,
.collapse-title > .glyph {
  color: var(--primary);
  flex: 0 0 auto;
}
.ai-model :deep([data-slot='accordion']) {
  border: 0;
}
.ai-model :deep([data-slot='card-content']) {
  padding-block: 0;
}
.ai-model :deep([data-slot='accordion-item']),
.ai-model :deep([data-slot='accordion-trigger']) {
  border: 0;
}
.ai-model :deep([data-slot='accordion-content']) {
  padding-bottom: var(--section-padding, 20px);
}
.ai-config-form {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}
.ai-config-form :deep(.field),
.ai-edit :deep(.field) {
  margin: 0;
  min-width: 0;
}
.ai-span {
  grid-column: 1 / -1;
}
.ai-options {
  gap: 4px;
  justify-items: start;
}
.analysis-target,
.preview-endpoint,
.preview-title,
.suggestion-heading,
.suggestion-evidence,
pre {
  overflow-wrap: anywhere;
}
.analysis-heading > div,
.preview-title {
  min-width: 0;
}
.preview-title,
.suggestion-heading {
  flex-wrap: wrap;
}
.preview-segment {
  margin: 0;
  max-height: 11rem;
  overflow: auto;
  white-space: pre-wrap;
  padding: 8px;
  background: var(--muted);
  border-radius: var(--radius);
}
.preview-images {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 12rem), 1fr));
  gap: 8px;
}
.preview-images figure {
  margin: 0;
}
.analysis-preview {
  width: 100%;
  height: 9rem;
}
.preview-images figcaption {
  font-size: var(--small-size);
  color: var(--muted-foreground);
}
.video-range {
  display: grid;
  gap: 8px;
  padding: 0 3px 4px;
}
.video-range-heading {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 6px 16px;
}
.video-range > :deep([data-slot='slider']) {
  width: auto;
  margin-inline: 8px;
}
.video-clock {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}
.video-clock :deep(.field) {
  margin: 0;
}
.video-clock :deep(input) {
  width: 100%;
}
.preview-video {
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 9rem), 1fr));
}
.preview-video .analysis-preview {
  height: auto;
  aspect-ratio: 16 / 9;
  background: var(--muted);
}
.preview-video figcaption {
  margin-block-start: 3px;
  font-variant-numeric: tabular-nums;
}
.ai-approval {
  margin-top: 12px;
  flex-wrap: wrap;
  justify-content: space-between;
}
.suggestions {
  list-style: none;
  padding: 0;
  margin: 0;
}
.suggestion-status {
  margin-left: auto;
}
.suggestion-evidence blockquote {
  margin: 5px 0 0;
  padding-inline: 8px;
  border-left: 2px solid var(--border);
  color: var(--muted-foreground);
}
.ai-edit {
  flex-wrap: wrap;
}
.ai-edit :deep(.field) {
  flex: 1 1 10rem;
}
@container main (max-width:450px) {
  .ai-config-form {
    grid-template-columns: 100%;
  }
}
</style>
