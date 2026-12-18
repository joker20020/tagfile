<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { FileCode, Plus, RefreshCw, Upload } from '@lucide/vue'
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
const props = defineProps<{ workspaceId: string; rules: CleanupRule[]; edit: number; locked: boolean }>()
const emit = defineEmits<{ add: [rules: CleanupRule[], index: number] }>()
const category = ref('all')
const search = ref('')
const active = ref(props.edit >= 0)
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
  } else await request('library')
})
</script>

<template>
  <div class="grid min-w-0 gap-3">
    <div class="flex gap-2 items-center flex-wrap">
      <template v-if="!active">
        <Input v-model="search" :placeholder="tr('crSearch')" :aria-label="tr('crSearch')" class="flex-1 min-w-36" />
        <Choice v-model="category" :aria-label="tr('crCategory')" class="w-auto">
          <SelectItem v-for="(label, key) in groups" :key="key" :value="key">{{ label }}</SelectItem>
        </Choice>
        <Button variant="outline" size="icon-sm" :loading="busy" :aria-label="tr('refresh')" @click="request('library')">
          <RefreshCw v-if="!busy" />
        </Button>
      </template>
      <Button v-if="edit < 0" size="sm" variant="outline" :disabled="busy" class="cr-editor"
        @click="active = !active; error = ''">
        <FileCode />{{ active ? tr('crLibrary') : tr('crYaml') }}
      </Button>
      <template v-if="active">
        <input ref="upload" type="file" hidden accept=".yaml,.yml" @change="readFile" />
        <Button variant="outline" size="sm" :disabled="busy" @click="upload?.click()"><Upload />{{ tr('crFile') }}</Button>
        <Button size="sm" :loading="busy" class="cr-check" :disabled="!draft.trim()"
          @click="verified = []; request('validate', { text: draft })">{{ tr('crValidate') }}</Button>
      </template>
    </div>
    <template v-if="active">
      <p class="text-xs leading-relaxed text-muted-foreground">{{ tr('crImportHint') }}</p>
      <Textarea :model-value="draft" :disabled="busy" class="font-mono text-xs min-h-48 max-h-72 cr-text"
        aria-label="YAML" spellcheck="false" @update:model-value="value => editText(String(value))" />
    </template>
    <p v-else class="text-xs text-muted-foreground leading-relaxed">{{ tr('crHint') }}</p>
    <p v-if="error" role="alert" class="text-destructive break-words text-xs">{{ error }}</p>
    <p v-if="!busy && !active && !visible.length && !error" class="text-sm text-muted-foreground">{{ tr('crNone') }}</p>
    <div class="grid gap-2 max-h-[46vh] overflow-y-auto min-w-0">
      <article v-for="item in active ? verified : visible" :key="item.rule.id"
        :data-clean-id="item.rule.id" class="grid rounded-lg border p-3 gap-2 min-w-0">
        <div class="flex items-center gap-2 flex-wrap">
          <strong class="text-sm break-all">{{ ruleText(item.rule) }}</strong>
          <Badge variant="secondary">{{ name(item.rule.category) }}</Badge>
          <Badge variant="outline">{{ item.rule.risk }} · {{ item.rule.report ? tr('crReport') : tr('moveToTrash') }}</Badge>
          <Button v-if="!active" variant="outline" size="sm" class="ml-auto"
            :disabled="locked || used(item.rule) || rules.length >= 32 || !item.directories.length"
            @click="emit('add', [item.rule], -1)">
            <Plus v-if="!used(item.rule)" />{{ used(item.rule) ? tr('crAdded') : tr('add') }}
          </Button>
        </div>
        <p v-if="item.rule.description" class="text-xs leading-relaxed">{{ ruleText(item.rule, true) }}</p>
        <p v-if="active && used(item.rule)" class="text-destructive text-xs">{{ tr('crConflict') }} {{ item.rule.id }}</p>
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
    <Button v-if="active && verified.length" class="cr-import" :disabled="blocked || locked || busy"
      @click="emit('add', verified.map(item => item.rule), edit)">
      {{ edit >= 0 ? tr('crReplace') : tr('crAddRules', { count: verified.length }) }}
    </Button>
  </div>
</template>
