<script setup lang="ts">
import { t as tr, locale } from '@/i18n'
import { fileSize } from '@/lib/fileColumns'

import SectionPanel from '@/components/desktop/SectionPanel.vue'
import EmptyState from '@/components/desktop/EmptyState.vue'
import Notice from '@/components/desktop/Notice.vue'
import Disclosure from '@/components/desktop/Disclosure.vue'
import Pager from '@/components/desktop/Pager.vue'
import { Accordion } from '@/components/ui/accordion'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { onMounted, ref, watch } from 'vue'
import {
  ArrowUp as ArrowLeft,
  X as Close,
  File as Document,
  Folder,
  Link,
  Plus,
  RefreshCw as Refresh,
  Undo2 as RefreshLeft,
  ArrowUpRight as TopRight,
  Upload,
} from '@lucide/vue'
import { workspaceCommand } from '../services/workspace'
import { notify } from '../services/notify'

interface ExternalEntry {
  path: string
  name: string
  directory: boolean
  size: number | null
}
interface BrowsePage {
  name: string
  entries: ExternalEntry[]
  total: number
  nextOffset: number | null
  skipped: string[]
  offline: boolean
}
interface MigrationPlan {
  name: string
  files: number
  bytes: number
  directories: number
  skipped: string[]
  collision: boolean
}
interface Original {
  name: string
  state: string
  canRecover: boolean
  skipped: string[]
}
const props = defineProps<{
  workspaceId: string
  entryId: string
  entryPath: string
  kind: string
  targetKind?: string | null
  directory: string
  openRequest: number
}>()
const emit = defineEmits<{ changed: [] }>()
const folder = ref('')
const page = ref<BrowsePage | null>(null)
const offset = ref(0)
const pageSize = 40
const current = ref<ExternalEntry | null>(null)
const text = ref<string | null>(null)
const destination = ref(props.entryPath.replace(/\.taglink$/i, ''))
const plan = ref<MigrationPlan | null>(null)
const original = ref<Original | null>(null)
const confirming = ref(false)
const busy = ref(false)
const previewFailed = ref(false)
const opening = ref(false)

function request<T>(command: string, args: Record<string, unknown> = {}) {
  return workspaceCommand<T>(props.workspaceId, command, { entryId: props.entryId, ...args })
}

async function run(work: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  try {
    await work()
  } catch {
    notify('error', tr('actionFailedCheckLinkBindingFile'))
  } finally {
    busy.value = false
  }
}

function browse(path = '', start = 0) {
  return run(async () => {
    page.value = await request<BrowsePage>('links.browse', { path, offset: start, limit: pageSize })
    folder.value = path
    offset.value = start
    current.value = null
    text.value = null
  })
}

function select(row: ExternalEntry) {
  if (row.directory || page.value?.offline) return
  return run(async () => {
    current.value = row
    text.value = null
    previewFailed.value = false
    try {
      text.value = (await request<{ text: string | null }>('links.previewChild', { path: row.path })).text
    } catch (failure) {
      previewFailed.value = true
      throw failure
    }
  })
}

async function openRow(row: ExternalEntry) {
  if (row.directory) {
    if (row.path !== folder.value) await browse(row.path)
    return
  }
  if (page.value?.offline || opening.value) return
  opening.value = true
  try {
    await request('links.openChild', { path: row.path })
  } catch {
    notify('error', tr('cannotOpenExternalFileCheckThe'))
  } finally {
    opening.value = false
  }
}

function sizeLabel(bytes: number | null) {
  return fileSize(bytes, locale.value)
}

function addChild(row: ExternalEntry) {
  return run(async () => {
    await request('links.addChild', {
      path: row.path,
      directory: props.directory,
      operationId: crypto.randomUUID(),
    })
    notify('success', tr('separateLinkCreatedInThisFolder'))
    emit('changed')
  })
}

function previewMigration() {
  return run(async () => {
    plan.value = await request<MigrationPlan>('links.planMigration', { path: destination.value })
  })
}

function materialize() {
  if (!plan.value || plan.value.collision) return
  return run(async () => {
    await request('links.materialize', { path: destination.value, operationId: crypto.randomUUID() })
    plan.value = null
    notify('success', tr('importQueued'))
    emit('changed')
  })
}

function manageOriginal(action: 'move' | 'restore') {
  return run(async () => {
    original.value = await request<Original>('links.original', { action })
    confirming.value = false
    notify('success', action === 'restore' ? tr('originalRestored') : tr('originalMovedToTheRecoveryFolder'))
  })
}

onMounted(async () => {
  if (props.kind !== 'link') {
    await run(async () => {
      const result = await request<{ original: Original | null }>('links.original', { action: 'status' })
      original.value = result.original
    })
  }
})
watch(
  () => props.openRequest,
  (request) => {
    if (request && props.kind === 'link' && props.targetKind === 'directory') void browse()
  },
  { immediate: true },
)
</script>

<template>
  <section
    data-external-entry
    v-if="kind === 'link' || original"
    :aria-label="tr('externalItem')"
    :aria-busy="busy"
  >
    <SectionPanel>
      <template #header>
        <div class="flex items-center flex-wrap gap-2">
          <span class="glyph"><component :is="kind === 'link' ? Link : Upload" /></span>
          <strong>{{ kind === 'link' ? tr('externalLink') : tr('importedOriginal') }}</strong>
          <span class="text-muted-foreground" v-if="original">{{ original.name }}</span>
        </div>
      </template>

      <div class="linked-stack">
        <template v-if="kind === 'link'">
          <div v-if="targetKind === 'directory' && !page">
            <Button type="button" size="sm" variant="outline" :loading="busy" @click="browse()">
              <Folder />
              {{ tr('expandExternalFolder') }}
            </Button>
          </div>
          <section v-if="page" class="linked-stack" :aria-label="tr('externalFolderContents')">
            <Notice v-if="page.offline" :title="tr('externalFolderUnavailableViewingTheSaved')" tone="info" />
            <div class="linked-toolbar">
              <div class="flex items-center flex-wrap gap-2">
                <Button
                  type="button"
                  size="icon-sm"
                  variant="outline"
                  v-if="folder"
                  :title="tr('upOneLevel')"
                  :aria-label="tr('upOneLevel')"
                  :disabled="busy"
                  @click="browse(folder.split('/').slice(0, -1).join('/'))"
                >
                  <ArrowLeft />
                </Button>
                <strong :title="folder || page.name">{{ folder || page.name }}</strong>
                <Badge variant="secondary" data-tone="info">{{ tr('items', { count: page.total }) }}</Badge>
              </div>
              <div class="flex items-center flex-wrap gap-2">
                <Button
                  type="button"
                  size="icon-sm"
                  variant="outline"
                  :title="tr('refreshExternalFolder')"
                  :aria-label="tr('refreshExternalFolder')"
                  :disabled="busy"
                  @click="browse(folder, offset)"
                >
                  <Refresh />
                </Button>
                <Button
                  type="button"
                  size="icon-sm"
                  variant="outline"
                  :title="tr('collapseExternalFolder')"
                  :aria-label="tr('collapseExternalFolder')"
                  :disabled="busy"
                  @click="
                    page = null;
                    current = null
                  "
                >
                  <Close />
                </Button>
              </div>
            </div>
            <div class="linked-stack">
              <div class="linked-stack">
                <EmptyState v-if="!page.entries.length" :description="tr('noBrowsableItemsInThisFolder')" />
                <div v-else class="max-h-60 overflow-auto divide-y">
                  <div
                    v-for="row in page.entries"
                    :key="row.path"
                    class="flex items-center gap-2 py-1"
                    @dblclick="openRow(row)"
                  >
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      :title="row.name"
                      :aria-pressed="current?.path === row.path"
                      class="linked-entry flex-1 min-w-0"
                      @click="select(row)"
                      @keydown.enter.prevent="openRow(row)"
                    >
                      <component :is="row.directory ? Folder : Document" />
                      <span class="truncate">{{ row.name }}{{ row.directory ? '/' : '' }}</span>
                    </Button>
                    <span class="text-xs text-muted-foreground">
                      {{ row.directory ? '—' : sizeLabel(row.size) }}
                    </span>
                    <Button
                      type="button"
                      size="icon-sm"
                      variant="ghost"
                      :title="tr('addAsSeparateLink')"
                      :disabled="busy || page.offline"
                      :aria-label="tr('addAsASeparateLink', { name: row.name })"
                      @click="addChild(row)"
                    >
                      <Plus />
                    </Button>
                  </div>
                </div>
                <Pager
                  v-if="page.total > pageSize || offset > 0"
                  :aria-label="tr('externalFolderPages')"
                  :page-size="pageSize"
                  :total="page.total"
                  :disabled="busy"
                  :page="offset / pageSize + 1"
                  @go="browse(folder, ($event - 1) * pageSize)"
                />
                <Accordion type="multiple" v-if="page.skipped.length">
                  <Disclosure :title="tr('skipped', { count: page.skipped.length })">
                    <span class="text-muted-foreground">{{ page.skipped.join(tr('listSeparator')) }}</span>
                  </Disclosure>
                </Accordion>
              </div>
              <SectionPanel v-if="current" :aria-label="tr('externalFileDetails')">
                <template #header>
                  <div class="linked-toolbar">
                    <strong :title="current.name">{{ current.name }}</strong>
                    <Button
                      type="button"
                      size="icon-sm"
                      variant="outline"
                      :title="tr('openExternalFile')"
                      :aria-label="tr('openExternalFile')"
                      :disabled="busy"
                      @click="openRow(current)"
                    >
                      <TopRight />
                    </Button>
                  </div>
                </template>
                <pre v-if="text !== null" class="linked-preview">{{ text }}</pre>
                <span class="text-muted-foreground" v-else-if="busy" role="status">{{ tr('loadingPreview') }}</span>
                <span class="text-muted-foreground" v-else-if="!busy && !previewFailed">
                  {{ tr('noTextPreviewForThisFile') }}
                </span>
              </SectionPanel>
            </div>
          </section>

          <Accordion type="multiple">
            <Disclosure :title="tr('importToWorkspace')" value="migration">
              <div class="linked-stack">
                <form @submit.prevent="previewMigration">
                  <div class="field">
                    <span class="field-label">{{ tr('destinationInWorkspace') }}</span>
                    <div class="field-control">
                      <Input
                        :aria-label="tr('destinationInWorkspace')"
                        v-model="destination"
                        @input="plan = null"
                        required
                      />
                    </div>
                  </div>
                  <Button type="submit" size="sm" variant="outline" :disabled="busy || !destination.trim()">
                    {{ tr('checkContents') }}
                  </Button>
                </form>
                <section v-if="plan" class="linked-stack" :aria-label="tr('previewImport')">
                  <strong>{{ plan.name }}</strong>
                  <dl class="facts">
                    <div>
                      <dt>{{ tr('files') }}</dt>
                      <dd>{{ plan.files }}</dd>
                    </div>
                    <div>
                      <dt>{{ tr('folder') }}</dt>
                      <dd>{{ plan.directories }}</dd>
                    </div>
                    <div>
                      <dt>{{ tr('size') }}</dt>
                      <dd>
                        <span :title="plan.bytes.toLocaleString(locale) + ' ' + tr('bytes')">
                          {{ sizeLabel(plan.bytes) }}
                        </span>
                      </dd>
                    </div>
                  </dl>
                  <Accordion type="multiple" v-if="plan.skipped.length">
                    <Disclosure :title="tr('willSkip', { count: plan.skipped.length })">
                      <span class="text-muted-foreground">{{ plan.skipped.join(tr('listSeparator')) }}</span>
                    </Disclosure>
                  </Accordion>
                  <Notice
                    v-if="plan.collision"
                    :title="tr('destinationAlreadyExistsChooseAnotherPath')"
                    tone="warning"
                  />
                  <div>
                    <Button
                      type="button"
                      size="sm"
                      variant="default"
                      :disabled="busy || plan.collision"
                      @click="materialize"
                    >
                      {{ tr('importAndKeepOriginals') }}
                    </Button>
                  </div>
                </section>
              </div>
            </Disclosure>
          </Accordion>
        </template>
        <template v-else-if="original">
          <Notice v-if="original.skipped.length" :title="tr('someItemsWereSkippedOriginalsRemain')" tone="info" />
          <div v-else-if="original.state === 'retained'">
            <Button type="button" size="sm" variant="outline" :disabled="busy" @click="manageOriginal('restore')">
              <RefreshLeft />
              {{ tr('restoreToOriginalLocation') }}
            </Button>
          </div>
          <div v-else-if="!confirming">
            <Button type="button" size="sm" variant="outline" :disabled="busy" @click="confirming = true">
              {{ tr('moveToRecoveryFolder') }}
            </Button>
          </div>
          <div v-if="confirming" class="linked-stack">
            <Notice :title="tr('verifyTheOriginalAndWorkspaceCopy')" tone="warning" />
            <div class="flex items-center flex-wrap gap-2">
              <Button type="button" size="sm" variant="outline" :disabled="busy" @click="manageOriginal('move')">
                {{ tr('confirmMovingOriginal') }}
              </Button>
              <Button type="button" size="sm" variant="outline" :disabled="busy" @click="confirming = false">
                {{ tr('cancel') }}
              </Button>
            </div>
          </div>
        </template>
      </div>
    </SectionPanel>
  </section>
</template>

<style scoped>
.linked-stack {
  --section-padding: 12px;
  display: grid;
  gap: 8px;
  min-width: 0;
}
.linked-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.linked-toolbar strong {
  overflow-wrap: anywhere;
}
.linked-entry {
  max-width: 100%;
}
.linked-entry :deep(span) {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
}
.linked-preview {
  max-height: 224px;
  margin: 0;
  overflow: auto;
  color: var(--foreground);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
</style>
