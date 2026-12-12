<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Check, Document, Plus, Search } from '@element-plus/icons-vue'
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
  <el-collapse class="field-editor">
    <el-collapse-item name="fields">
      <template #title><span class="field-heading"><el-icon><Document /></el-icon>自定义字段定义</span></template>
      <div class="field-editor-body">
        <el-space wrap role="group" aria-label="字段定义列表">
          <el-button v-for="field in fields" :key="field.id ?? field.name" :disabled="busy"
                     :type="original?.name === field.name ? 'primary' : 'default'" :plain="original?.name === field.name"
                     :aria-pressed="original?.name === field.name" @click="selectField(field)">
            {{ field.name }}{{ field.archived ? '（已归档）' : '' }}
          </el-button>
          <el-button :icon="Plus" :disabled="busy" :type="original === null ? 'primary' : 'default'"
                     :plain="original === null" :aria-pressed="original === null" @click="selectField()">新建字段</el-button>
        </el-space>
        <el-card shadow="never">
          <el-form label-position="top" class="field-form" :disabled="busy" @submit.prevent="submit">
            <div class="field-form-grid">
              <el-form-item label="字段名称">
                <el-input v-model="draft.name" aria-label="字段名" placeholder="例如：项目状态" maxlength="128" required />
              </el-form-item>
              <el-form-item label="字段类型">
                <el-select v-model="draft.type" aria-label="字段类型">
                  <el-option v-for="(label, kind) in typeLabels" :key="kind" :label="label" :value="kind" />
                </el-select>
              </el-form-item>
            </div>
            <el-form-item v-if="usesOptions" label="字段选项">
              <el-input v-model="options" type="textarea" :rows="3" placeholder="每行填写一个选项" />
            </el-form-item>
            <el-form-item><el-checkbox v-model="draft.archived">归档</el-checkbox></el-form-item>
            <el-space wrap>
              <el-button type="primary" native-type="submit" :disabled="!definition.name" :icon="requiresReview ? Search : Check">
                {{ requiresReview ? '预览字段变更' : '保存字段' }}
              </el-button>
              <el-button v-if="original && !requiresReview" @click="showPreview">预览现有值</el-button>
            </el-space>
          </el-form>
        </el-card>

        <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" />
        <section v-if="preview" class="field-review" aria-label="字段变更预览">
          <el-card shadow="never">
            <div class="field-editor-body">
              <el-alert :type="committed ? 'success' : 'info'" :closable="false" show-icon
                        :title="committed ? '字段已保存' : '字段变更预览'">
                <template #default>
                  <span v-if="committed">已转换 {{ preview.converted }} 项，保留 {{ preview.failed }} 项原值。</span>
                  <span v-else>
                    <template v-if="preview.oldType !== preview.newType">由{{ typeLabels[preview.oldType] }}改为{{ typeLabels[preview.newType] }}，</template>
                    共 {{ preview.total }} 项
                  </span>
                </template>
              </el-alert>
              <el-space v-if="!committed" wrap>
                <el-tag type="success" effect="plain">可转换 {{ preview.converted }}</el-tag>
                <el-tag type="info" effect="plain">无需转换 {{ preview.unchanged }}</el-tag>
                <el-tag type="warning" effect="plain">无法转换 {{ preview.failed }}</el-tag>
              </el-space>
              <el-alert v-if="preview.failed && !committed" type="warning" show-icon :closable="false"
                        title="确认后，无法转换的条目会保留原值。" />
              <el-table v-if="reviewEntries.length" :data="reviewEntries" row-key="entryId" max-height="232" size="small">
                <el-table-column prop="path" label="条目" min-width="90" />
                <el-table-column label="变更" min-width="108">
                  <template #default="{ row }">
                    <div>原值 <code>{{ showValue(row.oldValue) }}</code></div>
                    <div v-if="row.status === 'converted'">转换为 <code>{{ showValue(row.newValue) }}</code></div>
                    <div v-else>{{ row.reason }}</div>
                  </template>
                </el-table-column>
              </el-table>
              <el-space v-if="!committed" wrap>
                <el-button v-if="requiresReview || preview.converted" type="primary" :icon="Check" :disabled="busy" @click="saveField(preview)">
                  确认字段迁移
                </el-button>
                <el-button :disabled="busy" @click="clearPreview">关闭预览</el-button>
              </el-space>
            </div>
          </el-card>
        </section>
      </div>
    </el-collapse-item>
  </el-collapse>
</template>

<style scoped>
.field-heading { display: flex; align-items: center; gap: 8px; }
.field-heading .el-icon { color: var(--el-color-primary); }
.field-editor-body { display: grid; align-content: start; gap: 10px; min-width: 0; }
.field-form { margin: 0; }
.field-form-grid { display: grid; gap: 8px; grid-template-columns: minmax(0, 1.3fr) minmax(0, 1fr); }
.field-form :deep(.el-form-item) { margin-block-end: 9px; }
.field-review { min-width: 0; overflow-wrap: anywhere; }
.field-review code { color: var(--el-color-primary); white-space: pre-wrap; }
@media (max-width: 360px) { .field-form-grid { grid-template-columns: 1fr; } }
</style>
