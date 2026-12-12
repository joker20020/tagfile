<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { bridge } from './bridge'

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
  <details>
    <summary>自定义字段定义</summary>
    <div class="inline-controls">
      <button v-for="field in fields" :key="field.id" type="button" class="secondary" :disabled="busy"
              :aria-pressed="draft.id === field.id" @click="selectField(field)">
        {{ field.name }}{{ field.archived ? '（已归档）' : '' }}
      </button>
      <button type="button" class="secondary" :disabled="busy" @click="selectField()">新建字段</button>
    </div>
    <form @submit.prevent="submit">
      <fieldset class="field-inputs" :disabled="busy">
        <input v-model="draft.name" aria-label="字段名" placeholder="字段名" maxlength="128" required>
        <select v-model="draft.type" aria-label="字段类型">
          <option v-for="(label, kind) in typeLabels" :key="kind" :value="kind">{{ label }}</option>
        </select>
        <label v-if="usesOptions">字段选项，每行一个<textarea v-model="options" rows="2"></textarea></label>
        <label><input v-model="draft.archived" type="checkbox">归档</label>
        <div class="inline-controls">
          <button type="submit">{{ requiresReview ? '预览字段变更' : '保存字段' }}</button>
          <button v-if="original && !requiresReview" type="button" class="secondary" @click="showPreview">预览现有值</button>
        </div>
      </fieldset>
    </form>

    <p v-if="error" role="alert">{{ error }}</p>
    <section v-if="preview" class="field-review" aria-label="字段变更预览">
      <p role="status">
        <template v-if="committed">字段已保存。已转换 {{ preview.converted }} 项，保留 {{ preview.failed }} 项原值。</template>
        <template v-else>
          <template v-if="preview.oldType !== preview.newType">{{ typeLabels[preview.oldType] }} → {{ typeLabels[preview.newType] }}。 </template>
          共 {{ preview.total }} 项。可转换 {{ preview.converted }} 项，无需转换 {{ preview.unchanged }} 项，无法转换 {{ preview.failed }} 项。
        </template>
      </p>
      <p v-if="preview.failed && !committed">确认后，无法转换的条目会保留原值。</p>
      <ul v-if="reviewEntries.length" class="field-review-entries">
        <li v-for="row in reviewEntries" :key="row.entryId">
          <strong>{{ row.path }}</strong>
          <div>原值 <code>{{ showValue(row.oldValue) }}</code></div>
          <div v-if="row.status === 'converted'">转换为 <code>{{ showValue(row.newValue) }}</code></div>
          <div v-else>{{ row.reason }}</div>
        </li>
      </ul>
      <div v-if="!committed" class="inline-controls">
        <button v-if="requiresReview || preview.converted" type="button" :disabled="busy" @click="saveField(preview)">
          确认字段迁移
        </button>
        <button type="button" class="secondary" :disabled="busy" @click="clearPreview">关闭预览</button>
      </div>
    </section>
  </details>
</template>

<style scoped>
.field-inputs { border: 0; padding: 0; margin: 0; min-inline-size: 0; }
.field-inputs textarea { display: block; }
.field-review-entries { max-block-size: 16rem; overflow: auto; padding-inline-start: 1.5rem; overflow-wrap: anywhere; }
.field-review-entries li + li { margin-block-start: .5rem; }
</style>
