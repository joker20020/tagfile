<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { FileCheck2, FileCode, Plus, RefreshCw, Upload } from '@lucide/vue'
import { t as tr } from '@/i18n'
import { ruleText, type CleanupRule } from '@/lib/cleanup'
import { workspaceCommand } from '@/services/workspace'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Textarea } from '@/components/ui/textarea'
import { Input } from '@/components/ui/input'
import { SelectItem } from '@/components/ui/select'
import Choice from '@/components/desktop/Choice.vue'

interface Entry { rule: CleanupRule; directories: string[]; supported: boolean; error?: string }
interface Response { entries?: Entry[]; error?: string; text?: string }
const props = defineProps<{ workspaceId: string; rules: CleanupRule[]; edit: number; locked: boolean; yaml?: boolean }>()
const emit = defineEmits<{ add: [rules: CleanupRule[], index: number] }>()
const category = ref('all')
const search = ref('')
const busy = ref(false)
const library = ref<Entry[]>([])
const verified = ref<Entry[]>([])
const error = ref('')
const upload = ref<HTMLInputElement>()
const sample = `- id: custom.build_logs
  name: Build logs
  category: dev
  risk: L1
  days: 14
  targets:
    - paths: ['logs', 'build/*/logs']
      include: ['**/*.log']
      exclude: ['**/keep/**']`
const draft = ref(sample)
const groups = computed(() => ({
  all: tr('crAll'), system: tr('crSystem'), browser: tr('crBrowser'), dev: tr('crDev'),
  ai: 'AI', apps: tr('crApps'), gpu: 'GPU',
}))
const name = (key?: string) => groups.value[key as keyof typeof groups.value] ?? key
const visible = computed(() => library.value.filter(({ rule }) =>
  (category.value === 'all' || rule.category === category.value) &&
  [rule.id, rule.name, ruleText(rule), ruleText(rule, true)].join(' ').toLowerCase().includes(search.value.trim().toLowerCase()),
).sort((a, b) => Number(!!b.directories.length) - Number(!!a.directories.length)))
const used = (rule: CleanupRule) => props.rules.some((item, i) => i !== props.edit && item.id === rule.id)
const blocked = computed(() => !verified.value.length || verified.value.some(entry => used(entry.rule) || !entry.supported)
  || (props.edit >= 0 && verified.value.length !== 1) || props.rules.length + verified.value.length - Number(props.edit >= 0) > 32)

async function request(action: string, values: Record<string, unknown> = {}) {
  busy.value = true
  error.value = ''
  try {
    const data = await workspaceCommand<Response>(props.workspaceId, 'workspace.cleanupRules', { action, values })
    if (data.error) error.value = data.error
    else if (action === 'library') library.value = data.entries ?? []
    else if (action === 'validate') verified.value = data.entries ?? []
    else draft.value = data.text ?? ''
  } catch {
    error.value = tr('cleanError')
  } finally { busy.value = false }
}

function editText(text: string) {
  verified.value = []
  error.value = ''
  draft.value = text
}

async function readFile() {
  const file = upload.value?.files?.[0]
  if (!file) return
  upload.value!.value = ''
  editText('')
  if (file.size > 131072) { error.value = tr('crTooLarge'); return }
  try { editText(await file.text()) } catch { error.value = tr('cleanError') }
}

onMounted(async () => {
  if (props.edit >= 0) {
    draft.value = ''
    // Isolation mode passes the payload through postMessage, which cannot clone Vue proxies.
    const rule: CleanupRule = JSON.parse(JSON.stringify(props.rules[props.edit]))
    await request('export', { rules: [rule] })
  } else if (!props.yaml) await request('library')
})
</script>

<template>
  <div class="cr-panel flex h-full min-h-0 flex-col gap-3">
    <div v-if="!yaml" class="flex shrink-0 gap-2 items-center flex-wrap">
      <Input v-model="search" :placeholder="tr('crSearch')" :aria-label="tr('crSearch')" class="flex-1 min-w-36" />
      <Choice v-model="category" :aria-label="tr('crCategory')" class="w-auto">
        <SelectItem v-for="(label, key) in groups" :key="key" :value="key">{{ label }}</SelectItem>
      </Choice>
      <Button variant="outline" size="icon-sm" :loading="busy" :aria-label="tr('refresh')" @click="request('library')">
        <RefreshCw v-if="!busy" />
      </Button>
    </div>
    <div v-else class="flex shrink-0 items-center gap-2">
      <FileCode class="size-4 shrink-0 text-muted-foreground" />
      <strong class="flex-1 truncate text-sm">{{ edit >= 0 ? rules[edit]?.id : tr('crSource') }}</strong>
      <input ref="upload" type="file" hidden accept=".yaml,.yml" @change="readFile" />
      <Button variant="outline" size="sm" :disabled="busy" @click="upload?.click()"><Upload />{{ tr('crFile') }}</Button>
      <Button size="sm" :loading="busy" class="cr-check" :disabled="!draft.trim()"
        @click="verified = []; request('validate', { text: draft })">{{ tr('crValidate') }}</Button>
    </div>
    <div class="grid min-h-0 flex-1 gap-3" :class="yaml ? 'cr-split' : 'grid-rows-[minmax(0,1fr)]'">
      <Textarea v-if="yaml" :model-value="draft" :disabled="busy"
        class="cr-text h-full min-h-0 resize-none bg-muted/30 p-3 font-mono text-xs leading-5 md:text-[13px]"
        aria-label="YAML" spellcheck="false" @update:model-value="value => editText(String(value))" />
      <div class="cr-list flex flex-col min-w-0 min-h-0 gap-2">
        <div v-if="yaml" class="flex items-center gap-2 text-sm font-medium">
          <FileCheck2 class="size-4 text-muted-foreground" />{{ tr('crResults') }}
          <Badge v-if="verified.length" variant="secondary">{{ verified.length }}</Badge>
        </div>
        <div class="cr-scroll grid content-start gap-2 min-h-0 min-w-0 flex-1 overflow-y-auto pr-1">
          <p v-if="error" role="alert" class="text-destructive whitespace-pre-wrap break-all text-xs rounded-lg border border-destructive/30 p-3">{{ error }}</p>
          <div v-else-if="yaml && !verified.length" class="grid gap-2 rounded-lg border border-dashed bg-muted/20 p-4">
            <strong class="text-sm">{{ tr('crGuide') }}</strong>
            <p class="text-xs text-muted-foreground leading-relaxed">{{ tr('crImportHint') }}</p>
          </div>
          <p v-if="!yaml" class="text-xs text-muted-foreground leading-relaxed">{{ tr('crHint') }}</p>
          <p v-if="!busy && !yaml && !visible.length && !error" class="text-sm text-muted-foreground">{{ tr('crNone') }}</p>
          <article v-for="item in yaml ? verified : visible" :key="item.rule.id"
            :data-clean-id="item.rule.id" class="grid rounded-lg border p-3 gap-2 min-w-0">
            <div class="flex items-center gap-2 flex-wrap">
              <strong class="text-sm break-all">{{ ruleText(item.rule) }}</strong>
              <Badge variant="secondary">{{ name(item.rule.category) }}</Badge>
              <Badge variant="outline">{{ item.rule.risk }} · {{ item.rule.report ? tr('crReport') : tr('moveToTrash') }}</Badge>
              <Button v-if="!yaml" variant="outline" size="sm" class="ml-auto"
                :disabled="locked || used(item.rule) || rules.length >= 32 || !item.directories.length"
                @click="emit('add', [item.rule], -1)">
                <Plus v-if="!used(item.rule)" />{{ used(item.rule) ? tr('crAdded') : tr('add') }}
              </Button>
            </div>
            <p v-if="item.rule.description" class="text-xs leading-relaxed">{{ ruleText(item.rule, true) }}</p>
            <p v-if="yaml && used(item.rule)" class="text-destructive text-xs">{{ tr('crConflict') }} {{ item.rule.id }}</p>
            <p v-if="item.error || !item.supported" class="text-destructive text-xs">{{ item.error || tr('crUnsupported') }}</p>
            <details v-else class="text-xs text-muted-foreground">
              <summary class="cursor-pointer break-all">
                {{ item.directories.length ? tr('crLocated', { count: item.directories.length }) : tr('crMissing') }}
                · {{ item.rule.id }}
              </summary>
              <div class="grid gap-1 mt-2 break-all">
                <code v-for="path in item.directories" :key="path">{{ path || tr('workspaceRoot') }}</code>
                <span v-for="target in item.rule.targets" :key="target.paths.join()">
                  {{ target.paths.join(' · ') }}
                  <span v-if="target.include.length"> + {{ target.include.join(', ') }}</span>
                  <span v-if="target.exclude.length"> − {{ target.exclude.join(', ') }}</span>
                </span>
              </div>
            </details>
          </article>
        </div>
      </div>
    </div>
    <div v-if="yaml" class="shrink-0 flex items-center justify-between gap-2 border-t pt-3">
      <span class="text-xs text-muted-foreground">{{ tr('crSafe') }}</span>
      <Button size="sm" class="cr-import" :disabled="blocked || locked || busy"
        @click="emit('add', verified.map(item => item.rule), edit)">
        {{ edit >= 0 ? tr('crReplace') : verified.length ? tr('crAddRules', { count: verified.length }) : tr('add') }}
      </Button>
    </div>
  </div>
</template>

<style scoped>
.cr-panel {
  container-type: inline-size;
}
.cr-split {
  grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr);
  grid-template-rows: minmax(0, 1fr);
}
.cr-text {
  field-sizing: fixed;
  tab-size: 2;
}
@container (width < 520px) {
  .cr-split {
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: minmax(0, 1.2fr) minmax(0, 1fr);
  }
}
</style>
