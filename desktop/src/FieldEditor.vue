<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { bridge } from './bridge'
import Icon from './Icon.vue'

export interface Field { id?: string; name: string; type: string; options: string[]; archived?: boolean }

interface PreviewEntry {
  entryId: string
  path: string
  status: 'converted' | 'unchanged' | 'failed'
  oldValue: unknown
  newValue?: unknown
  reason?: string
}

interface Preview {
  token: string
  oldType: string
  newType: string
  total: number
  converted: number
  unchanged: number
  failed: number
  entries: PreviewEntry[]
}

const props = defineProps<{ workspaceId: string; fields: Field[] }>()
const emit = defineEmits<{ saved: [] }>()

const typeLabels: Record<string, string> = { text: '文本', number: '数字', bool: '布尔', date: '日期', enum: '枚举', multi: '多选' }
const emptyField = () => ({ name: '', type: 'text', options: [], archived: false })
const draft = ref<Field>(emptyField())
const original = ref<Field | null>(null)
const options = ref('')
const preview = ref<Preview | null>(null)
const committed = ref(false)
const busy = ref(false)
const error = ref('')
let requestGeneration = 0

const usesOptions = computed(() => ['enum', 'multi'].includes(draft.value.type))
const definition = computed<Field>(() => ({
  ...draft.value,
  name: draft.value.name.trim(),
  options: usesOptions.value
    ? (options.value === original.value?.options.join('\n')
        ? original.value.options
        : options.value.split(/\r?\n/).map(value => value.trim()).filter(Boolean))
    : [],
}))
const requiresReview = computed(() => {
  const previous = original.value
  return Boolean(previous && (previous.type !== definition.value.type ||
    (usesOptions.value && previous.options.some(option => !definition.value.options.includes(option)))))
})
const reviewEntries = computed(() => preview.value?.entries.filter(row => committed.value
  ? row.status === 'failed'
  : row.status !== 'unchanged') ?? [])

function selectField(field?: Field) {
  original.value = field ?? null
  draft.value = field ? { ...field } : emptyField()
  options.value = field?.options.join('\n') ?? ''
  clearPreview()
  error.value = ''
}

function clearPreview() {
  preview.value = null
  committed.value = false
}

watch(() => props.workspaceId, () => {
  requestGeneration++
  busy.value = false
  selectField()
}, { flush: 'sync' })
watch(definition, clearPreview, { flush: 'sync' })

async function run(work: (workspaceId: string, current: () => boolean) => Promise<void>, message: string) {
  if (busy.value) return
  const generation = ++requestGeneration
  const workspaceId = props.workspaceId
  const current = () => requestGeneration === generation && props.workspaceId === workspaceId
  busy.value = true
  error.value = ''
  try {
    await work(workspaceId, current)
  } catch {
    if (current()) error.value = message
  } finally {
    if (current()) busy.value = false
  }
}

function showPreview() {
  const values = definition.value
  clearPreview()
  return run(async (workspaceId, current) => {
    const result = await bridge.invoke<Preview>('catalog.fieldPreview', {
      scope: 'active', workspaceId, definition: values,
    })
    if (current()) preview.value = result
  }, '无法预览字段，请检查字段名称和选项。')
}

function saveField(review?: Preview) {
  const values = definition.value
  if (!values.name) return
  if (props.fields.some(field => field.name === values.name && field.id !== values.id)) {
    error.value = '字段名称已被使用。'
    return
  }
  return run(async (workspaceId, current) => {
    const scope = { scope: 'active', workspaceId }
    const result = review
      ? await bridge.invoke<{ fields: Field[] }>('catalog.fieldConfirm', {
          ...scope, definition: values, token: review.token,
        })
      : await bridge.invoke<{ fields: Field[] }>('catalog.update', { ...scope, action: 'field', values })
    if (!current()) return
    selectField(result.fields.find(field => field.name === values.name))
    if (review) {
      preview.value = review
      committed.value = true
    }
    emit('saved')
  }, review ? '无法确认字段迁移。请重新预览，查看当前值后再确认。' : '无法保存字段，请检查字段名称和选项。')
}

function submit() {
  if (requiresReview.value) return showPreview()
  return saveField()
}

function showValue(value: unknown) {
  return JSON.stringify(value)
}
</script>

<template>
  <details class="field-editor">
    <summary><Icon name="list" /><span>自定义字段定义</span><Icon name="chevron-down" class="field-chevron" /></summary>
    <div class="field-editor-body">
      <div class="field-choices" role="group" aria-label="字段定义列表">
        <button v-for="field in fields" :key="field.id" type="button" class="secondary" :disabled="busy"
                :aria-pressed="original !== null && draft.id === field.id" @click="selectField(field)">
          {{ field.name }}{{ field.archived ? '（已归档）' : '' }}
        </button>
        <button type="button" class="secondary" :aria-pressed="original === null" :disabled="busy" @click="selectField()">
          <Icon name="plus" />新建字段
        </button>
      </div>
      <form class="field-form" @submit.prevent="submit">
        <fieldset class="field-inputs" :disabled="busy">
          <div class="field-form-grid">
            <label>字段名称<input v-model="draft.name" aria-label="字段名" placeholder="例如：项目状态" maxlength="128" required></label>
            <label>字段类型<select v-model="draft.type" aria-label="字段类型">
              <option v-for="(label, kind) in typeLabels" :key="kind" :value="kind">{{ label }}</option>
            </select></label>
          </div>
          <label v-if="usesOptions">字段选项<textarea v-model="options" rows="3" placeholder="每行填写一个选项"></textarea></label>
          <label class="field-check"><input v-model="draft.archived" type="checkbox">归档</label>
          <div class="field-actions">
            <button type="submit"><Icon :name="requiresReview ? 'search' : 'check'" />{{ requiresReview ? '预览字段变更' : '保存字段' }}</button>
            <button v-if="original && !requiresReview" type="button" class="secondary" @click="showPreview">预览现有值</button>
          </div>
        </fieldset>
      </form>

      <p v-if="error" class="field-error" role="alert"><Icon name="alert" />{{ error }}</p>
      <section v-if="preview" class="field-review" aria-label="字段变更预览">
        <div class="review-title">
          <span :class="['review-glyph', { 'is-complete': committed }]"><Icon :name="committed ? 'check' : 'search'" /></span>
          <div role="status">
            <strong>{{ committed ? '字段已保存' : '字段变更预览' }}</strong>
            <p v-if="committed">已转换 {{ preview.converted }} 项，保留 {{ preview.failed }} 项原值。</p>
            <p v-else>
              <template v-if="preview.oldType !== preview.newType">由{{ typeLabels[preview.oldType] }}改为{{ typeLabels[preview.newType] }}，</template>
              共 {{ preview.total }} 项
            </p>
          </div>
        </div>
        <dl v-if="!committed" class="review-counts">
          <div><dt>可转换</dt><dd>{{ preview.converted }}</dd></div>
          <div><dt>无需转换</dt><dd>{{ preview.unchanged }}</dd></div>
          <div><dt>无法转换</dt><dd>{{ preview.failed }}</dd></div>
        </dl>
        <p v-if="preview.failed && !committed" class="review-notice"><Icon name="info" />确认后，无法转换的条目会保留原值。</p>
        <ul v-if="reviewEntries.length" class="field-review-entries">
          <li v-for="row in reviewEntries" :key="row.entryId">
            <strong>{{ row.path }}</strong>
            <div>原值 <code>{{ showValue(row.oldValue) }}</code></div>
            <div v-if="row.status === 'converted'">转换为 <code>{{ showValue(row.newValue) }}</code></div>
            <div v-else>{{ row.reason }}</div>
          </li>
        </ul>
        <div v-if="!committed" class="field-actions">
          <button v-if="requiresReview || preview.converted" type="button" :disabled="busy" @click="saveField(preview)">
            <Icon name="check" />确认字段迁移
          </button>
          <button type="button" class="secondary" :disabled="busy" @click="clearPreview">关闭预览</button>
        </div>
      </section>
    </div>
  </details>
</template>

<style scoped>
.field-editor { min-width: 0; background: var(--surface); border: 1px solid var(--line); border-radius: 9px; }
.field-editor summary { display: flex; gap: 8px; align-items: center; padding: 10px 12px; cursor: pointer; list-style: none; font-weight: 600; }
.field-editor summary:hover { background: var(--tint); border-radius: inherit; }
.field-editor summary::-webkit-details-marker { display: none; }
.field-editor summary > svg:first-child { color: var(--accent); }
.field-chevron { margin-inline-start: auto; color: var(--muted); }
.field-editor[open] .field-chevron { transform: rotate(180deg); }
.field-editor-body { display: grid; gap: 10px; padding: 11px 12px 12px; min-width: 0; border-top: 1px solid var(--line); }
.field-choices, .field-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.field-choices > button { overflow-wrap: anywhere; max-width: 100%; }
.field-choices > button[aria-pressed="true"] { border-color: var(--accent); background: var(--accent-soft); color: var(--accent-ink); }
.field-form { display: block; margin: 0; padding: 11px; border: 1px solid var(--line); border-radius: 8px; background: var(--canvas); }
.field-inputs { display: grid; justify-items: stretch; gap: 9px; border: 0; padding: 0; margin: 0; min-inline-size: 0; }
.field-form-grid { display: grid; gap: 8px; grid-template-columns: minmax(0, 1.3fr) minmax(0, 1fr); }
.field-inputs label { display: grid; gap: 4px; font-size: .79rem; color: var(--muted); min-width: 0; }
.field-inputs :is(input:not([type="checkbox"]), textarea, select) { display: block; box-sizing: border-box; width: 100%; min-width: 0; }
.field-inputs .field-check { display: flex; align-items: center; gap: 6px; }
.field-review { display: grid; gap: 9px; padding: 11px; margin: 0; min-width: 0; background: var(--surface); border: 1px solid var(--line); border-radius: 8px; }
.review-title { display: flex; align-items: center; gap: 9px; }
.review-title p { margin: 2px 0 0; font-size: .78rem; color: var(--muted); }
.review-glyph { display: grid; place-items: center; flex: 0 0 32px; height: 32px; border-radius: 7px; background: var(--tint); color: var(--muted); }
.review-glyph.is-complete { background: var(--accent-soft); color: var(--accent-ink); }
.review-counts { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px; margin: 0; }
.review-counts div { padding: 7px; background: var(--canvas); border-radius: 7px; }
.review-counts dt { color: var(--muted); font-size: .72rem; }
.review-counts dd { margin: 1px 0 0; font-weight: 650; font-variant-numeric: tabular-nums; }
.review-notice, .field-error { display: flex; align-items: start; gap: 6px; margin: 0; font-size: .78rem; }
.review-notice { border-radius: 6px; padding: 6px 7px; background: var(--tint); color: var(--muted); }
.field-error { color: var(--danger); }
.field-review-entries { list-style: none; max-height: 15rem; margin: 0; padding: 0; overflow: auto; overflow-wrap: anywhere; border: 1px solid var(--line); border-radius: 7px; }
.field-review-entries li { padding: 7px 8px; font-size: .8rem; }
.field-review-entries li + li { border-top: 1px solid var(--line); }
.field-review-entries code { color: var(--accent-ink); }
@media (max-width: 360px) { .field-form-grid { grid-template-columns: 1fr; } }
</style>
