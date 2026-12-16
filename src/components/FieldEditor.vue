<script setup lang="ts">
import SectionPanel from '@/components/desktop/SectionPanel.vue'
import Choice from '@/components/desktop/Choice.vue'
import CheckField from '@/components/desktop/CheckField.vue'
import Notice from '@/components/desktop/Notice.vue'
import Disclosure from '@/components/desktop/Disclosure.vue'
import { Accordion } from '@/components/ui/accordion'
import { SelectItem } from '@/components/ui/select'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { computed, ref, watch } from 'vue'
import { Check, File as Document, Plus, Search } from '@lucide/vue'
import { workspaceCommand } from '../services/workspace'
import { notify } from '../services/notify'

export interface Field {
  id?: string
  name: string
  type: string
  options: string[]
  archived?: boolean
}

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

const typeLabels: Record<string, string> = {
  text: '文本',
  number: '数字',
  bool: '布尔',
  date: '日期',
  enum: '枚举',
  multi: '多选',
}
const emptyField = () => ({ name: '', type: 'text', options: [], archived: false })
const draft = ref<Field>(emptyField())
const original = ref<Field | null>(null)
const options = ref('')
const preview = ref<Preview | null>(null)
const committed = ref(false)
const busy = ref(false)
let requestGeneration = 0

const usesOptions = computed(() => ['enum', 'multi'].includes(draft.value.type))
const definition = computed<Field>(() => ({
  ...draft.value,
  name: draft.value.name.trim(),
  options: usesOptions.value
    ? options.value === original.value?.options.join('\n')
      ? original.value.options
      : options.value
          .split(/\r?\n/)
          .map((value) => value.trim())
          .filter(Boolean)
    : [],
}))
const requiresReview = computed(() => {
  const previous = original.value
  return Boolean(
    previous &&
    (previous.type !== definition.value.type ||
      (usesOptions.value && previous.options.some((option) => !definition.value.options.includes(option)))),
  )
})
const reviewEntries = computed(
  () =>
    preview.value?.entries.filter((row) =>
      committed.value ? row.status === 'failed' : row.status !== 'unchanged',
    ) ?? [],
)

function selectField(field?: Field) {
  original.value = field ?? null
  draft.value = field ? { ...field } : emptyField()
  options.value = field?.options.join('\n') ?? ''
  clearPreview()
}

function clearPreview() {
  preview.value = null
  committed.value = false
}

watch(
  () => props.workspaceId,
  () => {
    requestGeneration++
    busy.value = false
    selectField()
  },
  { flush: 'sync' },
)
watch(definition, clearPreview, { flush: 'sync' })

async function run(work: (workspaceId: string, current: () => boolean) => Promise<void>, message: string) {
  if (busy.value) return
  const generation = ++requestGeneration
  const workspaceId = props.workspaceId
  const current = () => requestGeneration === generation && props.workspaceId === workspaceId
  busy.value = true
  try {
    await work(workspaceId, current)
  } catch {
    if (current()) notify('error', message)
  } finally {
    if (current()) busy.value = false
  }
}

function showPreview() {
  const values = definition.value
  clearPreview()
  return run(async (workspaceId, current) => {
    const result = await workspaceCommand<Preview>(workspaceId, 'catalog.fieldPreview', { definition: values })
    if (current()) preview.value = result
  }, '无法预览字段，请检查字段名称和选项。')
}

function saveField(review?: Preview) {
  const values = definition.value
  if (!values.name) return
  if (props.fields.some((field) => field.name === values.name && field.id !== values.id)) {
    notify('error', '字段名称已被使用。')
    return
  }
  return run(
    async (workspaceId, current) => {
      const result = review
        ? await workspaceCommand<{ fields: Field[] }>(workspaceId, 'catalog.fieldConfirm', {
            definition: values,
            token: review.token,
          })
        : await workspaceCommand<{ fields: Field[] }>(workspaceId, 'catalog.update', { action: 'field', values })
      if (!current()) return
      selectField(result.fields.find((field) => field.name === values.name))
      if (review) {
        preview.value = review
        committed.value = true
      }
      emit('saved')
      if (!review) notify('success', '字段已保存。')
    },
    review ? '无法确认字段迁移。请重新预览，查看当前值后再确认。' : '无法保存字段，请检查字段名称和选项。',
  )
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
  <Accordion type="multiple" class="field-editor">
    <Disclosure value="fields">
      <template #title>
        <span class="field-heading">
          <span class="glyph"><Document /></span>
          自定义字段定义
        </span>
      </template>
      <div class="field-editor-body">
        <div class="flex items-center flex-wrap gap-2" role="group" aria-label="字段定义列表">
          <Button
            type="button"
            size="sm"
            :variant="original?.name === field.name ? 'default' : 'outline'"
            v-for="field in fields"
            :key="field.id ?? field.name"
            :disabled="busy"
            :aria-pressed="original?.name === field.name"
            @click="selectField(field)"
          >
            {{ field.name }}{{ field.archived ? '（已归档）' : '' }}
          </Button>
          <Button
            type="button"
            size="sm"
            :variant="original === null ? 'default' : 'outline'"
            :disabled="busy"
            :aria-pressed="original === null"
            @click="selectField()"
          >
            <Plus />
            新建字段
          </Button>
        </div>
        <SectionPanel>
          <form class="field-form" @submit.prevent="submit">
            <fieldset :disabled="busy" class="contents">
              <div class="field-form-grid">
                <div class="field">
                  <span class="field-label">字段名称</span>
                  <div class="field-control">
                    <Input
                      v-model="draft.name"
                      aria-label="字段名"
                      placeholder="例如：项目状态"
                      maxlength="128"
                      required
                    />
                  </div>
                </div>
                <div class="field">
                  <span class="field-label">字段类型</span>
                  <div class="field-control">
                    <Choice v-model="draft.type" aria-label="字段类型">
                      <SelectItem v-for="(label, kind) in typeLabels" :key="kind" :value="kind">
                        {{ label }}
                      </SelectItem>
                    </Choice>
                  </div>
                </div>
              </div>
              <div class="field" v-if="usesOptions">
                <span class="field-label">字段选项</span>
                <div class="field-control">
                  <Textarea aria-label="字段选项" v-model="options" :rows="3" placeholder="每行填写一个选项" />
                </div>
              </div>
              <div class="field">
                <div class="field-control"><CheckField v-model="draft.archived">归档</CheckField></div>
              </div>
              <div class="flex items-center flex-wrap gap-2">
                <Button type="submit" size="sm" variant="default" :disabled="!definition.name">
                  <component :is="requiresReview ? Search : Check" />
                  {{ requiresReview ? '预览字段变更' : '保存字段' }}
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  v-if="original && !requiresReview"
                  @click="showPreview"
                >
                  预览现有值
                </Button>
              </div>
            </fieldset>
          </form>
        </SectionPanel>

        <section v-if="preview" class="field-review" aria-label="字段变更预览">
          <SectionPanel>
            <div class="field-editor-body">
              <Notice :tone="committed ? 'success' : 'info'" :title="committed ? '字段已保存' : '字段变更预览'">
                <template #default>
                  <span v-if="committed">
                    已转换 {{ preview.converted }} 项，保留 {{ preview.failed }} 项原值。
                  </span>
                  <span v-else>
                    <template v-if="preview.oldType !== preview.newType">
                      由{{ typeLabels[preview.oldType] }}改为{{ typeLabels[preview.newType] }}，
                    </template>
                    共 {{ preview.total }} 项
                  </span>
                </template>
              </Notice>
              <div class="flex items-center flex-wrap gap-2" v-if="!committed">
                <Badge variant="secondary" data-tone="success">可转换 {{ preview.converted }}</Badge>
                <Badge variant="secondary" data-tone="info">无需转换 {{ preview.unchanged }}</Badge>
                <Badge variant="secondary" data-tone="warning">无法转换 {{ preview.failed }}</Badge>
              </div>
              <Notice
                v-if="preview.failed && !committed"
                tone="warning"
                title="确认后，无法转换的条目会保留原值。"
              />
              <dl v-if="reviewEntries.length" class="max-h-56 overflow-auto divide-y">
                <div v-for="row in reviewEntries" :key="row.entryId" class="grid gap-2 py-2 grid-cols-2">
                  <dt class="break-all">{{ row.path }}</dt>
                  <dd>
                    原值
                    <code>{{ showValue(row.oldValue) }}</code>
                    <div v-if="row.status === 'converted'">
                      转换为
                      <code>{{ showValue(row.newValue) }}</code>
                    </div>
                    <div v-else>{{ row.reason }}</div>
                  </dd>
                </div>
              </dl>
              <div class="flex items-center flex-wrap gap-2" v-if="!committed">
                <Button
                  type="button"
                  size="sm"
                  variant="default"
                  v-if="requiresReview || preview.converted"
                  :disabled="busy"
                  @click="saveField(preview)"
                >
                  <Check />
                  确认字段迁移
                </Button>
                <Button type="button" size="sm" variant="outline" :disabled="busy" @click="clearPreview">
                  关闭预览
                </Button>
              </div>
            </div>
          </SectionPanel>
        </section>
      </div>
    </Disclosure>
  </Accordion>
</template>

<style scoped>
.field-heading {
  display: flex;
  align-items: center;
  gap: 8px;
}
.field-heading .glyph {
  color: var(--primary);
}
.field-editor-body {
  display: grid;
  align-content: start;
  gap: 10px;
  min-width: 0;
}
.field-form {
  margin: 0;
}
.field-form-grid {
  display: grid;
  gap: 8px;
  grid-template-columns: minmax(0, 1.3fr) minmax(0, 1fr);
}
.field-form :deep(.field) {
  margin-block-end: 9px;
}
.field-review {
  min-width: 0;
  overflow-wrap: anywhere;
}
.field-review code {
  color: var(--primary);
  white-space: pre-wrap;
}
@media (max-width: 360px) {
  .field-form-grid {
    grid-template-columns: 1fr;
  }
}
</style>
