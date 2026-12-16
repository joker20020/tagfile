<script setup lang="ts">
import { t as tr } from '@/i18n'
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
  get text() {
    return tr('text')
  },
  get number() {
    return tr('number')
  },
  get bool() {
    return tr('boolean')
  },
  get date() {
    return tr('date')
  },
  get enum() {
    return tr('enum')
  },
  get multi() {
    return tr('multipleChoice')
  },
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
  }, tr('cannotPreviewCheckTheFieldName'))
}

function saveField(review?: Preview) {
  const values = definition.value
  if (!values.name) return
  if (props.fields.some((field) => field.name === values.name && field.id !== values.id)) {
    notify('error', tr('fieldNameAlreadyInUse'))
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
      if (!review) notify('success', tr('fieldSavedNotice'))
    },
    review ? tr('cannotConfirmMigrationPreviewTheCurrent') : tr('cannotSaveCheckTheFieldName'),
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
          {{ tr('customFieldDefinitions') }}
        </span>
      </template>
      <div class="field-editor-body">
        <div class="flex items-center flex-wrap gap-2" role="group" :aria-label="tr('fieldDefinitions')">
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
            {{ field.name }}{{ field.archived ? tr('archived') : '' }}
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
            {{ tr('newField') }}
          </Button>
        </div>
        <SectionPanel>
          <form class="field-form" @submit.prevent="submit">
            <fieldset :disabled="busy" class="contents">
              <div class="field-form-grid">
                <div class="field">
                  <span class="field-label">{{ tr('fieldName') }}</span>
                  <div class="field-control">
                    <Input
                      v-model="draft.name"
                      :aria-label="tr('definitionName')"
                      :placeholder="tr('exampleProjectStatus')"
                      maxlength="128"
                      required
                    />
                  </div>
                </div>
                <div class="field">
                  <span class="field-label">{{ tr('fieldType') }}</span>
                  <div class="field-control">
                    <Choice v-model="draft.type" :aria-label="tr('fieldType')">
                      <SelectItem v-for="(label, kind) in typeLabels" :key="kind" :value="kind">
                        {{ label }}
                      </SelectItem>
                    </Choice>
                  </div>
                </div>
              </div>
              <div class="field" v-if="usesOptions">
                <span class="field-label">{{ tr('fieldOptions') }}</span>
                <div class="field-control">
                  <Textarea
                    :aria-label="tr('fieldOptions')"
                    v-model="options"
                    :rows="3"
                    :placeholder="tr('oneOptionPerLine')"
                  />
                </div>
              </div>
              <div class="field">
                <div class="field-control">
                  <CheckField v-model="draft.archived">{{ tr('archive') }}</CheckField>
                </div>
              </div>
              <div class="flex items-center flex-wrap gap-2">
                <Button type="submit" size="sm" variant="default" :disabled="!definition.name">
                  <component :is="requiresReview ? Search : Check" />
                  {{ requiresReview ? tr('previewFieldChanges') : tr('saveField') }}
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  v-if="original && !requiresReview"
                  @click="showPreview"
                >
                  {{ tr('previewExistingValues') }}
                </Button>
              </div>
            </fieldset>
          </form>
        </SectionPanel>

        <section v-if="preview" class="field-review" :aria-label="tr('fieldChangePreview')">
          <SectionPanel>
            <div class="field-editor-body">
              <Notice
                :tone="committed ? 'success' : 'info'"
                :title="committed ? tr('fieldSaved') : tr('fieldChangePreview')"
              >
                <template #default>
                  <span v-if="committed">
                    {{
                      tr('convertedOriginalValuesKept', { converted: preview.converted, failed: preview.failed })
                    }}
                  </span>
                  <span v-else>
                    <template v-if="preview.oldType !== preview.newType">
                      {{
                        tr('changeFieldType', {
                          oldType: typeLabels[preview.oldType],
                          newType: typeLabels[preview.newType],
                        })
                      }}
                    </template>
                    {{ tr('total', { total: preview.total }) }}
                  </span>
                </template>
              </Notice>
              <div class="flex items-center flex-wrap gap-2" v-if="!committed">
                <Badge variant="secondary" data-tone="success">
                  {{ tr('convertible', { converted: preview.converted }) }}
                </Badge>
                <Badge variant="secondary" data-tone="info">
                  {{ tr('unchanged', { unchanged: preview.unchanged }) }}
                </Badge>
                <Badge variant="secondary" data-tone="warning">
                  {{ tr('failed', { failed: preview.failed }) }}
                </Badge>
              </div>
              <Notice
                v-if="preview.failed && !committed"
                tone="warning"
                :title="tr('itemsThatCannotBeConvertedWill')"
              />
              <dl v-if="reviewEntries.length" class="max-h-56 overflow-auto divide-y">
                <div v-for="row in reviewEntries" :key="row.entryId" class="grid gap-2 py-2 grid-cols-2">
                  <dt class="break-all">{{ row.path }}</dt>
                  <dd>
                    {{ tr('originalValue') }}
                    <code>{{ showValue(row.oldValue) }}</code>
                    <div v-if="row.status === 'converted'">
                      {{ tr('convertTo') }}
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
                  {{ tr('confirmMigration') }}
                </Button>
                <Button type="button" size="sm" variant="outline" :disabled="busy" @click="clearPreview">
                  {{ tr('closePreview') }}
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
