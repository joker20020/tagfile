<script setup lang="ts">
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

interface Model {
  endpoint: string
  model: string
  hasKey: boolean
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
const endpoint = ref('')
const model = ref('')
const apiKey = ref('')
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
  pending: '待确认',
  committed: '已采纳',
  rejected: '已拒绝',
  stale: '已过期',
  undone: '已撤销',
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
    return '请选择有效时间段，结束时间须晚于开始时间。'
  }
  return end - start > info.maxClipSeconds ? `分析片段最长 ${info.maxClipSeconds} 秒。` : ''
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
    notify('error', 'AI 操作未完成。请检查模型能力、凭据、文件状态及授权范围。')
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
  const config = settings.value[role.value]
  endpoint.value = config?.endpoint ?? ''
  model.value = config?.model ?? ''
  apiKey.value = ''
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
  await run(async () => {
    settings.value = await call('configure', {
      role: role.value,
      endpoint: endpoint.value,
      model: model.value,
      ...(apiKey.value ? { apiKey: apiKey.value } : {}),
    })
    showModel()
    clearPreview()
    notify('success', '模型配置已保存。')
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
    if (!result.entries.length) notify('info', '所选范围内没有可分析的文件。')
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
    notify('success', '已加入分析任务，完成后可刷新建议列表。')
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
    notify('success', '空间授权已保存。')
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
  <section class="ai-view" aria-label="AI 文件理解" :aria-busy="busy">
    <div v-if="!contextual" class="ai-heading">
      <span class="glyph text-primary large" aria-hidden="true"><MagicStick /></span>
      <div>
        <h2>AI 模型与建议</h2>
      </div>
    </div>

    <SectionPanel class="ai-model">
      <Accordion type="multiple" v-model="modelSections">
        <Disclosure value="model" title="模型配置">
          <template #title>
            <span class="collapse-title">
              <span class="glyph" aria-hidden="true"><Setting /></span>
              模型配置
              <Badge variant="secondary" :data-tone="modelCount ? 'success' : 'info'">
                {{ modelCount ? '已配置 ' + modelCount + ' 种' : '未配置' }}
              </Badge>
            </span>
          </template>
          <form class="ai-config-form" @submit.prevent="configure">
            <div class="field">
              <span class="field-label">模型用途</span>
              <div class="field-control">
                <Choice aria-label="模型用途" v-model="role" :disabled="busy">
                  <SelectItem value="text">文本</SelectItem>
                  <SelectItem value="vision">多模态</SelectItem>
                </Choice>
              </div>
            </div>
            <div class="field">
              <span class="field-label">模型名称</span>
              <div class="field-control"><Input aria-label="模型名称" v-model="model" required /></div>
            </div>
            <div class="field ai-span">
              <span class="field-label">API 端点</span>
              <div class="field-control">
                <Input aria-label="API 端点" v-model="endpoint" type="url" required placeholder="http://127.0.0.1:8000/v1" />
              </div>
            </div>
            <div class="field ai-span">
              <span class="field-label">密钥</span>
              <div class="field-control">
                <Input aria-label="密钥"
                  v-model="apiKey"
                  type="password"
                  autocomplete="off"
                  :placeholder="settings[role]?.hasKey ? '已保存' : ''"
                />
              </div>
            </div>
            <div class="flex items-center flex-wrap gap-2 ai-span">
              <Button type="submit" size="sm" variant="default" :disabled="busy">保存配置</Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                :disabled="busy || !settings[role]"
                @click="
                  run(async () => {
                    const capabilities = await call<Record<string, boolean>>('test', { role })
                    notify(
                      'info',
                      '模型能力：' +
                        Object.entries(capabilities)
                          .filter(([, value]) => value)
                          .map(([key]) => key)
                          .join('、'),
                    )
                  })
                "
              >
                <Connection />
                测试连接
              </Button>
            </div>
          </form>
        </Disclosure>
      </Accordion>
    </SectionPanel>

    <template v-if="workspaceId">
      <SectionPanel v-if="contextual" aria-label="分析范围">
        <template #header>
          <div class="ai-card-heading analysis-heading">
            <span class="glyph" aria-hidden="true">
              <component :is="videoInfo ? VideoCamera : entryIds.length ? Document : FolderOpened" />
            </span>
            <div>
              <h3>分析范围</h3>
              <span class="text-muted-foreground analysis-target" :title="targetLabel">
                {{ targetLabel || '当前工作空间' }}
              </span>
            </div>
            <Button type="button" size="sm" variant="default" :disabled="!canPreview" @click="preview">
              <View />
              {{ videoInfo ? '预览视频帧' : '预览分析输入' }}
            </Button>
          </div>
        </template>
        <span class="text-muted-foreground" v-if="videoProbeBusy" role="status">正在检查文件…</span>
        <div class="flex items-center flex-wrap gap-2" v-else-if="videoProbeError">
          <span class="text-destructive" role="status">无法读取文件的视频信息。</span>
          <Button type="button" size="sm" variant="outline" :disabled="busy" @click="probeVideo">重试</Button>
        </div>
        <section v-else-if="videoInfo" class="video-range" aria-label="视频片段">
          <div class="video-range-heading">
            <strong>视频片段</strong>
            <span class="text-muted-foreground">
              总时长 {{ formatTime(videoInfo.duration) }} · 最多预览 {{ videoInfo.maxFrames }} 帧
            </span>
          </div>
          <Slider
            :model-value="rangeValue"
            :max="videoInfo.duration"
            :step="0.1"
            :disabled="busy"
            :labels="['片段起点', '片段终点']"
            :format="formatTime"
            @update:model-value="(value) => value && setSliderRange(value)"
          />
          <form class="video-clock" @submit.prevent="preview">
            <div class="field">
              <span class="field-label">开始（秒）</span>
              <div class="field-control">
                <Input
                  type="number"
                  :model-value="clipStart ?? undefined"
                  @update:model-value="clipStart = $event === '' ? null : Number($event)"
                  :min="0"
                  :max="videoInfo.duration"
                  :step="0.1"
                  :disabled="busy"
                  aria-label="视频开始秒数"
                />
              </div>
            </div>
            <div class="field">
              <span class="field-label">结束（秒）</span>
              <div class="field-control">
                <Input
                  type="number"
                  :model-value="clipEnd ?? undefined"
                  @update:model-value="clipEnd = $event === '' ? null : Number($event)"
                  :min="0"
                  :max="videoInfo.duration"
                  :step="0.1"
                  :disabled="busy"
                  aria-label="视频结束秒数"
                />
              </div>
            </div>
          </form>
          <span class="text-destructive" v-if="clipError" role="status">{{ clipError }}</span>
          <span class="text-muted-foreground" v-else>最长可选 {{ videoInfo.maxClipSeconds }} 秒。</span>
          <Notice v-if="!settings.vision" tone="info" title="请先配置支持图像输入的多模态模型。" />
        </section>
        <Accordion type="multiple" v-if="directoryId !== null" v-model="permissionSections">
          <Disclosure value="permission" title="目录或链接授权">
            <template #title>
              <span class="collapse-title">
                <span class="glyph" aria-hidden="true"><Lock /></span>
                目录或链接授权
              </span>
            </template>
            <div class="ai-stack">
              <span v-if="targetLabel" :title="targetLabel" class="text-muted-foreground analysis-target">
                {{ targetLabel }}
              </span>
              <div class="ai-options">
                <CheckField v-model="background">后台分析</CheckField>
                <CheckField v-model="autoWrite">自动填写缺失值</CheckField>
                <CheckField v-if="canBindExternal" v-model="allowExternal">允许分析此链接的外部内容</CheckField>
              </div>
              <div>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  :disabled="busy || directoryId === null"
                  @click="savePermission"
                >
                  保存当前授权
                </Button>
              </div>
            </div>
          </Disclosure>
        </Accordion>
      </SectionPanel>

      <SectionPanel v-if="contextual && previews.length" aria-label="将发送的文件内容">
        <template #header>
          <div class="ai-card-heading">
            <span class="glyph" aria-hidden="true"><View /></span>
            <h3>将发送的文件内容</h3>
            <Badge variant="secondary" data-tone="info">
              {{ previewClip ? `${frameCount} 帧` : `${previews.length} 个文件` }}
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
                发送至
                <code>{{ item.endpoint }}</code>
              </span>
              <span class="text-muted-foreground" v-if="item.coverage?.clip">
                时间范围 {{ formatTime(item.coverage.clip.start) }}–{{ formatTime(item.coverage.clip.end) }}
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
                        ? `视频帧 ${formatTime(image.timeSeconds)}`
                        : '待分析图像 ' + (image.page ?? index + 1)
                    "
                  />
                  <figcaption v-if="image.timeSeconds != null">
                    <strong>{{ formatTime(image.timeSeconds) }}</strong>
                    · {{ image.width }} × {{ image.height }}
                  </figcaption>
                  <figcaption v-else>
                    {{ image.width }} × {{ image.height }}
                    <span v-if="image.page">· 页 {{ image.page }}</span>
                  </figcaption>
                </figure>
              </div>
            </div>
          </Disclosure>
        </Accordion>
        <div v-if="previewToken" class="ai-approval">
          <CheckField v-model="approved">
            {{ previewClip ? '将上述视频帧发送到所列模型' : '将上述内容发送到所列模型' }}
          </CheckField>
          <Button type="button" size="sm" variant="default" :disabled="busy || !approved" @click="analyze">
            <MagicStick />
            开始分析
          </Button>
        </div>
      </SectionPanel>

      <SectionPanel v-if="!contextual || entryIds.length || previewedIds.length" aria-label="分析建议">
        <template #header>
          <div class="ai-card-heading">
            <span class="glyph" aria-hidden="true"><List /></span>
            <h3>分析建议</h3>
            <Badge variant="secondary" v-if="pendingCount" data-tone="success">{{ pendingCount }} 项待确认</Badge>
            <Button
              type="button"
              size="sm"
              variant="outline"
              class="ai-refresh"
              :disabled="busy"
              @click="run(refresh)"
            >
              <Refresh />
              刷新建议
            </Button>
          </div>
        </template>
        <EmptyState v-if="!scopedSuggestions.length" description="暂无建议" />
        <ul v-else class="suggestions">
          <li v-for="suggestion in scopedSuggestions" :key="suggestion.id">
            <SectionPanel class="suggestion-card">
              <div class="ai-stack">
                <div class="suggestion-heading">
                  <Badge variant="secondary" data-tone="info">
                    {{ suggestion.kind === 'tag' ? '标签' : '字段' }}
                  </Badge>
                  <strong>{{ suggestion.key }}</strong>
                  <span v-if="suggestion.kind !== 'tag' || suggestion.value !== suggestion.key">
                    {{ suggestion.value ?? '空值' }}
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
                      视频帧 {{ formatTime(suggestion.evidence.timeSeconds) }}
                    </span>
                    <span class="text-muted-foreground" v-else-if="suggestion.evidence?.page != null">
                      第 {{ suggestion.evidence.page }} 页
                    </span>
                    <span class="text-muted-foreground" v-if="suggestion.evidence?.segment != null">
                      第 {{ suggestion.evidence.segment }} 段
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
                    <div class="field-control"><Input v-model="editedValue" aria-label="修改建议值" /></div>
                  </div>
                  <div class="flex items-center flex-wrap gap-2">
                    <Button type="submit" size="sm" variant="default" :disabled="busy">采纳修改</Button>
                    <Button type="button" size="sm" variant="outline" :disabled="busy" @click="editing = ''">
                      取消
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
                    采纳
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
                    编辑
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    :disabled="busy"
                    @click="review(suggestion, 'reject')"
                  >
                    拒绝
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
                    撤销
                  </Button>
                </div>
              </div>
            </SectionPanel>
          </li>
        </ul>
      </SectionPanel>
    </template>
    <EmptyState v-else description="尚未选择工作空间">
      <span class="text-muted-foreground">打开工作空间后可以分析文件。</span>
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
