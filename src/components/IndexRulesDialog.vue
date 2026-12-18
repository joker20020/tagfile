<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { invoke } from '@serpens-app/api/core'
import { FolderPlus, X } from '@lucide/vue'
import { t as tr } from '@/i18n'
import { workspaceCommand } from '@/services/workspace'
import { notify } from '@/services/notify'
import Modal from '@/components/desktop/Modal.vue'
import CheckField from '@/components/desktop/CheckField.vue'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { Skeleton } from '@/components/ui/skeleton'

interface Rules {
  system: boolean
  development: boolean
  directories: string[]
  patterns: string[]
}

const props = defineProps<{ workspaceId: string; name: string; running: boolean }>()
const emit = defineEmits<{ close: []; submitted: [id: string] }>()
const development = ref<string[]>([])
const defaults = ref<string[]>([])
const rules = ref<Rules>()
const text = ref('')
const saving = ref(false)
const picking = ref(false)
const patterns = computed(() => [...new Set(text.value.split('\n').map(line => line.trim()).filter(Boolean))])
const invalid = computed(() => patterns.value.length > 256 || patterns.value.some((line) =>
  line.length > 2048 || /[:\u0000-\u001f]/.test(line) ||
  line.replaceAll('\\', '/').replace(/\/$/, '').split('/').some(part => !part || part === '.' || part === '..'),
))

onMounted(async () => {
  try {
    const result = await workspaceCommand<{ rules: Rules; defaults: string[]; development: string[] }>(props.workspaceId, 'workspace.indexRules')
    defaults.value = result.defaults
    development.value = result.development
    rules.value = { ...result.rules, development: result.rules.development ?? false }
    text.value = result.rules.patterns.join('\n')
  } catch {
    notify('error', tr('rulesReadError'))
    emit('close')
  }
})

async function choose() {
  if (!rules.value || picking.value) return
  picking.value = true
  try {
    const path = await invoke<string | null>('workspace.chooseExclusion',
      { action: 'open', workspaceId: props.workspaceId }, { timeoutMs: 180_000 })
    if (path && !rules.value.directories.includes(path)) rules.value.directories.push(path)
  } catch {
    notify('error', tr('rulesChooseError'))
  } finally {
    picking.value = false
  }
}

function reset() {
  rules.value = { system: true, development: false, directories: [], patterns: [] }
  text.value = ''
}

async function save() {
  if (!rules.value || invalid.value || saving.value || props.running || picking.value) return
  saving.value = true
  try {
    const job = await workspaceCommand<{ id: string }>(props.workspaceId, 'workspace.setIndexRules', {
      rules: { ...rules.value, directories: [...rules.value.directories], patterns: patterns.value },
    })
    emit('submitted', job.id)
    emit('close')
  } catch {
    notify('error', tr('rulesSaveError'))
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <Modal :model-value="true" :title="tr('indexRules')" width="min(92vw, 560px)"
    @update:model-value="value => { if (!value && !saving && !picking) emit('close') }">
    <Skeleton v-if="!rules" class="h-44" />
    <form v-else class="grid gap-4 min-w-0 index-rules-form" @submit.prevent="save">
      <div class="text-sm grid gap-1">
        <strong class="break-all">{{ name }}</strong>
        <p class="text-muted-foreground text-xs">{{ tr('rulesHint') }}</p>
      </div>
      <div class="grid gap-2">
        <CheckField v-model="rules.system">{{ tr('rulesSystem') }}</CheckField>
        <p class="text-xs text-muted-foreground leading-relaxed break-words">{{ defaults.join(' · ') }}</p>
      </div>
      <div class="grid gap-2">
        <CheckField v-model="rules.development" class="index-development">{{ tr('rulesDevelopment') }}</CheckField>
        <p class="text-xs text-muted-foreground leading-relaxed break-words">{{ development.join(' · ') }}</p>
      </div>
      <div class="grid gap-2 min-w-0">
        <div class="flex items-center justify-between gap-2">
          <span class="text-sm font-medium">{{ tr('rulesDirectories') }}</span>
          <Button type="button" size="sm" variant="outline" class="choose-exclusion"
            :loading="picking" :disabled="saving || rules.directories.length >= 256" @click="choose">
            <FolderPlus v-if="!picking" />{{ tr('chooseDirectory') }}
          </Button>
        </div>
        <ul v-if="rules.directories.length" class="divide-y rounded-md border max-h-32 overflow-auto">
          <li v-for="(path, i) in rules.directories" :key="path" class="flex items-center gap-2 pl-3 pr-1 py-1">
            <span class="truncate flex-1 text-xs" :title="path">{{ path }}</span>
            <Button type="button" size="icon-sm" variant="ghost" :aria-label="tr('remove') + ' ' + path"
              @click="rules.directories.splice(i, 1)"><X /></Button>
          </li>
        </ul>
      </div>
      <div class="grid gap-2">
        <label class="text-sm font-medium" for="index-patterns">{{ tr('rulesPatterns') }}</label>
        <Textarea id="index-patterns" v-model="text" class="font-mono text-sm min-h-24 max-h-48"
          :placeholder="'*.tmp\nnode_modules\nbuild/**/cache'" :aria-invalid="invalid" />
        <p class="text-xs text-muted-foreground leading-relaxed">{{ tr('rulesPatternHint') }}</p>
        <div class="flex flex-wrap gap-1">
          <Button v-for="item in ['.git', 'node_modules', '.venv']" :key="item" type="button" size="xs"
            variant="secondary" :disabled="patterns.includes(item)" @click="text = [...patterns, item].join('\n')">
            + {{ item }}
          </Button>
        </div>
        <p v-if="invalid" role="alert" class="text-destructive text-xs">{{ tr('rulesInvalid') }}</p>
      </div>
      <p v-if="running" role="status" class="text-xs text-muted-foreground">{{ tr('rulesBusy') }}</p>
      <div class="flex gap-2 flex-wrap justify-end">
        <Button type="button" size="sm" class="mr-auto" variant="ghost" @click="reset">{{ tr('resetToDefaults') }}</Button>
        <Button type="button" size="sm" variant="outline" :disabled="saving || picking" @click="emit('close')">{{ tr('cancel') }}</Button>
        <Button type="submit" size="sm" :loading="saving" :disabled="running || picking || invalid">
          {{ tr('rulesSave') }}
        </Button>
      </div>
    </form>
  </Modal>
</template>
