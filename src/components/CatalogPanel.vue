<script setup lang="ts">
import { t as tr } from '@/i18n'
import SectionPanel from '@/components/desktop/SectionPanel.vue'
import Choice from '@/components/desktop/Choice.vue'
import CheckField from '@/components/desktop/CheckField.vue'
import EmptyState from '@/components/desktop/EmptyState.vue'
import Disclosure from '@/components/desktop/Disclosure.vue'
import { Accordion } from '@/components/ui/accordion'
import { SelectItem } from '@/components/ui/select'
import { Tabs, TabsList, TabsTrigger, TabsContent } from '@/components/ui/tabs'
import { Skeleton } from '@/components/ui/skeleton'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { computed, onUnmounted, ref, watch } from 'vue'
import {
  Check,
  Tags as CollectionTag,
  Trash2 as Delete,
  Download,
  Pencil as Edit,
  GripVertical as Operation,
  Plus,
  Redo2 as RefreshRight,
  Search,
  Settings2 as Setting,
  ArrowDownUp as Sort,
  Upload,
} from '@lucide/vue'
import { workspaceCommand } from '../services/workspace'
import { notify } from '../services/notify'
import FieldEditor, { type Field } from './FieldEditor.vue'
import GeoPicker from './GeoPicker.vue'

interface Tag {
  title: string
  color?: string
  textcolor?: string
  description?: string
}
interface Group {
  uuid?: string
  title: string
  color?: string
  textcolor?: string
  children: Tag[]
}
export type { Field } from './FieldEditor.vue'
interface Catalog {
  mode: string
  delimiter: string
  prefix: string
  groups: Group[]
  fields: Field[]
  personalGroups: Group[]
  locationGroups: Group[]
  collectMax?: number
  defaultColor?: string
  defaultTextColor?: string
  dragOrder?: boolean
}

const props = defineProps<{
  workspaceId: string
  directory: string
  usedTags: string[]
  revision: number
  linked: boolean
  filter: string
  folderScope: 'tree' | 'direct' | null
}>()
const emit = defineEmits<{
  query: [value: string, recursive?: boolean]
  tag: [value: string]
  fields: [value: Field[]]
  changed: []
}>()
const catalog = ref<Catalog | null>(null)
const groupName = ref('')
const tagNames = ref('')
const editing = ref(false)
const filters = ref<string[]>([])
let filterTimer: number | undefined
function scheduleFilter(name: string, event: MouseEvent) {
  // Defer pointer filtering until a double click can apply to the original selection.
  const additive = event.ctrlKey || event.metaKey
  if (!event.detail || additive) return filterTag(name, additive)
  window.clearTimeout(filterTimer)
  if (event.detail === 1) filterTimer = window.setTimeout(() => filterTag(name, false), 280)
}
onUnmounted(() => window.clearTimeout(filterTimer))
watch(
  () => props.directory,
  () => {
    window.clearTimeout(filterTimer)
    filters.value = []
  },
)
function filterTag(name: string, additive: boolean) {
  const items = filters.value
  filters.value = !additive ? [name] : items.includes(name) ? items.filter((t) => t !== name) : [...items, name]
  emit('query', filters.value.map((item) => JSON.stringify('+' + item)).join(' '))
}
const activeTab = ref('groups')
const smart = ref('today')
const smartValue = ref('')
const loadFailed = ref(false)
const exported = ref('')
const busy = ref(false)
const personal = ref(false)
const locationFormat = ref(false)
const upload = ref<HTMLInputElement>()
const groups = computed(() => (personal.value ? catalog.value?.personalGroups : catalog.value?.groups) ?? [])
interface TagCounts {
  tags: { title: string; count: number }[]
  indexing: boolean
  failed: boolean
}
const counts = ref<TagCounts>()
const countError = ref(false)
const counting = ref(false)
const recursive = ref(props.folderScope === 'tree')
watch(() => props.folderScope, (scope) => {
  if (scope) recursive.value = scope === 'tree'
})
const tagFilter = ref('')
const visibleCounts = computed(() => counts.value?.tags.filter((item) =>
  item.title.toLowerCase().includes(tagFilter.value.trim().toLowerCase()),
) ?? [])
let countRequest = 0
async function countTags() {
  const version = ++countRequest
  if (activeTab.value !== 'directory' || props.linked) return
  counting.value = true
  countError.value = false
  try {
    const result = await request<TagCounts>('catalog.directoryTags', {
      directory: props.directory, recursive: recursive.value,
    })
    if (version === countRequest) counts.value = result
  } catch {
    if (version === countRequest) countError.value = true
  } finally {
    if (version === countRequest) counting.value = false
  }
}
watch([() => props.directory, () => props.linked, recursive], () => {
  counts.value = undefined
  tagFilter.value = ''
})
function changeScope(value: boolean) {
  recursive.value = value
  if (props.filter) emit('query', props.filter, value)
}
watch([activeTab, recursive, () => props.directory, () => props.linked, () => props.usedTags, () => props.revision], countTags)
function folderQuery(title: string) {
  return JSON.stringify('+' + title)
}
const expandedGroups = ref<string[]>([])
const defaultColor = ref('#dbe7fb')
const defaultTextColor = ref('#202638')
const dragOrder = ref(true)
const reorderType = 'application/x-tagfile-library-position'

function groupKey(group: Group, index: number) {
  return group.uuid ?? String(index)
}

watch(
  () => groups.value.map(groupKey),
  (next, previous = []) => {
    const open = Array.isArray(expandedGroups.value) ? expandedGroups.value : []
    expandedGroups.value = next.filter((key) => !previous.includes(key) || open.includes(key))
  },
  { immediate: true },
)
watch(personal, () => {
  exported.value = ''
})

async function request<T>(command: string, args: Record<string, unknown> = {}) {
  return workspaceCommand<T>(props.workspaceId, command, args)
}

async function evaluate(work: () => Promise<void>, failure: string, success?: string) {
  busy.value = true
  try {
    await work()
    if (success) notify('success', success)
    return true
  } catch {
    notify('error', failure)
    return false
  } finally {
    busy.value = false
  }
}

function apply(data: Catalog) {
  catalog.value = data
  defaultColor.value = data.defaultColor ?? '#dbe7fb'
  defaultTextColor.value = data.defaultTextColor ?? '#202638'
  dragOrder.value = data.dragOrder ?? true
  emit('fields', data.fields)
}

async function refresh(manual = false) {
  loadFailed.value = false
  const path = props.directory
  const loaded = await evaluate(async () => {
    const data = await request<Catalog>('catalog.read', { directory: path })
    if (path !== props.directory) return
    apply(data)
    if (manual) notify('success', tr('folderTagsRefreshed'))
  }, tr('cannotLoadTheTagLibraryTry'))
  if (path === props.directory) loadFailed.value = !loaded && !catalog.value
}

watch(
  () => [props.workspaceId, props.directory, props.revision],
  () => refresh(),
  { immediate: true },
)

async function save(action: string, values: Record<string, unknown>) {
  await evaluate(
    async () => apply(await request<Catalog>('catalog.update', { action, values })),
    tr('cannotSaveTheTagLibraryCheck'),
    tr('tagLibrarySaved'),
  )
}

function saveGroups() {
  if (catalog.value) void save(personal.value ? 'personal' : 'groups', { groups: groups.value })
}

function addGroup() {
  if (!groupName.value.trim() || !catalog.value) return
  groups.value.push({ title: groupName.value.trim(), children: [] })
  groupName.value = ''
  saveGroups()
}

function addTags(group: Group, names = tagNames.value.split(/[,，]/)) {
  const titles = new Set(group.children.map((item) => item.title))
  for (const title of names.map((name) => name.trim()).filter(Boolean)) {
    if (!titles.has(title)) {
      group.children.push({
        title,
        color: group.color || defaultColor.value,
        textcolor: group.textcolor || defaultTextColor.value,
        description: '',
      })
      titles.add(title)
    }
  }
  tagNames.value = ''
  saveGroups()
}

function move<T>(rows: T[], from: number, by: number) {
  const target = from + by
  if (target < 0 || target >= rows.length) return
  const [row] = rows.splice(from, 1)
  rows.splice(target, 0, row)
  saveGroups()
}

function dragLibrary(event: DragEvent, group: number, tag?: number) {
  if (tag !== undefined)
    event.dataTransfer?.setData('application/x-tagfile-tag', groups.value[group].children[tag].title)
  if (editing.value && dragOrder.value) {
    event.dataTransfer?.setData(reorderType, JSON.stringify({ group, tag, personal: personal.value }))
  }
}

function dropLibrary(event: DragEvent, group: number, tag?: number) {
  const raw = event.dataTransfer?.getData(reorderType)
  if (!raw || !editing.value || !dragOrder.value) return
  let source: { group: number; tag?: number; personal: boolean }
  try {
    source = JSON.parse(raw)
  } catch {
    return
  }
  if (source.personal !== personal.value || !Number.isInteger(source.group)) return
  const from = groups.value[source.group]
  const into = groups.value[group]
  if (!from || !into) return
  if (source.tag === undefined) {
    if (group === source.group) return
    groups.value.splice(source.group, 1)
    groups.value.splice(group, 0, from)
  } else {
    const moving = from.children[source.tag]
    if (
      !moving ||
      (from === into && source.tag === tag) ||
      (from !== into && into.children.some((item) => item.title === moving.title))
    )
      return
    from.children.splice(source.tag, 1)
    into.children.splice(tag ?? into.children.length, 0, moving)
  }
  saveGroups()
}

function savePreferences() {
  return save('tagPreferences', {
    defaultColor: defaultColor.value,
    defaultTextColor: defaultTextColor.value,
    dragOrder: dragOrder.value,
  })
}

async function importFolderGroups() {
  const directory = props.directory
  const destination = personal.value
  await evaluate(async () => {
    const data = await request<Catalog>('catalog.folderGroups', { directory })
    if (directory !== props.directory) return
    if (!data.locationGroups.length) return notify('info', tr('noTagspacesGroupsInThisFolder'))
    const current = destination ? data.personalGroups : data.groups
    const incoming = data.locationGroups.filter((g) =>
      !current.some((item) => g.uuid ? item.uuid === g.uuid : item.title === g.title),
    )
    if (!incoming.length) return notify('info', tr('folderGroupsImported'))
    apply(await request<Catalog>('catalog.update', {
      action: destination ? 'personal' : 'groups', values: { groups: [...current, ...incoming] },
    }))
    notify('success', tr('tagLibraryImported'))
  }, tr('cannotImportTheTagLibraryCheck'))
}

async function importLibrary() {
  const rawFile = upload.value?.files?.[0]
  if (!rawFile) return
  await evaluate(
    async () => {
      const raw = JSON.parse(await rawFile.text())
      const incoming = Array.isArray(raw) ? raw : (raw.tagGroups ?? raw.groups)
      apply(
        await request<Catalog>('catalog.update', {
          action: personal.value ? 'personal' : 'groups',
          values: { groups: [...groups.value, ...incoming] },
        }),
      )
    },
    tr('cannotImportTheTagLibraryCheck'),
    tr('tagLibraryImported'),
  )
  if (upload.value) upload.value.value = ''
}

async function addSmart(kind = smart.value, value = smartValue.value) {
  await evaluate(async () => {
    const result = await request<{ tag: string }>('catalog.smart', { kind, value })
    emit('tag', result.tag)
  }, tr('cannotCreateSmartTagCheckYour'))
}

function searchAny(group: Group) {
  filters.value = []
  emit('query', group.children.map((item) => JSON.stringify('|' + item.title)).join(' '))
}

function presets() {
  const sets = [
    [tr('favorites'), 'book', 'paper'],
    ['GTD', 'done', 'next', 'maybe', 'waiting'],
    [tr('priority'), 'high', 'medium', 'low'],
    [tr('rating'), '1star', '2star', '3star', '4star', '5star'],
  ]
  for (const [title, ...tags] of sets) {
    if (!groups.value.some((group) => group.title === title)) {
      groups.value.push({
        title,
        children: tags.map((title, i) => ({
          title,
          color: ['#ffd9b3', '#fff0a8', '#d7efc3', '#cee3ff', '#e1d4ff'][i],
        })),
      })
    }
  }
  saveGroups()
}
</script>

<template>
  <section v-if="catalog" class="catalog" :aria-label="tr('tagLibrary')" :aria-busy="busy">
    <Tabs v-model="activeTab" class="catalog-tabs">
      <TabsList class="w-full sticky top-0 z-10" :aria-label="tr('tagLibraryTools')">
        <TabsTrigger value="groups">{{ tr('tagGroups') }}</TabsTrigger>
        <TabsTrigger value="directory">{{ tr('folderTags') }}</TabsTrigger>
        <TabsTrigger value="smart">{{ tr('smartTags') }}</TabsTrigger>
        <TabsTrigger value="settings">{{ tr('fieldsSettings') }}</TabsTrigger>
      </TabsList>
      <TabsContent value="groups">
        <div class="catalog-tab-content">
          <div class="catalog-toolbar">
            <div class="segments" role="group" :aria-label="tr('libraryScope')">
              <button :aria-pressed="!personal" @click="personal = false">{{ tr('workspaces') }}</button>
              <button :aria-pressed="personal" @click="personal = true">{{ tr('personalTags') }}</button>
            </div>
            <Button
              type="button"
              size="sm"
              :variant="editing ? 'default' : 'outline'"
              :aria-pressed="editing"
              @click="editing = !editing"
            >
              <component :is="editing ? Check : Setting" />
              {{ editing ? tr('done') : tr('manageGroups') }}
            </Button>
          </div>
          <Button
            type="button"
            size="sm"
            variant="ghost"
            class="text-primary catalog-filter"
            @click="
              filters = [];
              emit('query', 'tag:untagged')
            "
          >
            <Search />
            {{ tr('showUntaggedFiles') }}
          </Button>
          <div class="rounded-lg bg-muted p-3 grid gap-2">
            <p class="text-xs text-muted-foreground">{{ tr('clickToFilterCtrlClickTo') }}</p>
            <div v-if="filters.length" class="flex flex-wrap gap-1">
              <Button
                class="text-primary"
                type="button"
                size="sm"
                variant="ghost"
                v-for="name in filters"
                :key="name"
                @click="filterTag(name, true)"
              >
                {{ name }} ×
              </Button>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                @click="
                  filters = [];
                  emit('query', '')
                "
              >
                {{ tr('clearAllFilters') }}
              </Button>
            </div>
          </div>
          <SectionPanel v-if="editing">
            <div class="library-card-body">
              <form class="catalog-inline-form" @submit.prevent="addGroup">
                <Input
                  v-model="groupName"
                  :aria-label="tr('newTagGroup')"
                  :placeholder="tr('tagGroupName')"
                  required
                />
                <Button type="submit" size="sm" variant="default" :disabled="busy || !groupName.trim()">
                  <Plus />
                  {{ tr('createGroup') }}
                </Button>
              </form>
              <div class="flex items-center flex-wrap gap-2">
                <Button type="button" size="sm" variant="outline" @click="presets">
                  <CollectionTag />
                  {{ tr('addPresetGroup') }}
                </Button>
              </div>
            </div>
          </SectionPanel>
          <EmptyState v-if="!groups.length" class="catalog-empty" :description="tr('noGroupsInThisLibrary')" />
          <Accordion type="multiple" v-else v-model="expandedGroups" class="library-groups">
            <Disclosure v-for="(group, i) in groups" :key="groupKey(group, i)" :value="groupKey(group, i)">
              <template #title>
                <span
                  class="catalog-summary"
                  :draggable="editing && dragOrder"
                  @dragstart="dragLibrary($event, i)"
                  @dragover.prevent
                  @drop.stop.prevent="dropLibrary($event, i)"
                >
                  <span class="glyph"><component :is="editing && dragOrder ? Operation : CollectionTag" /></span>
                  <span>{{ group.title }}</span>
                  <Badge variant="secondary" data-tone="info">{{ group.children.length }}</Badge>
                </span>
              </template>
              <div class="library-card-body">
                <div v-if="group.children.length" class="flex items-center flex-wrap gap-2 catalog-tags">
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    v-for="(item, index) in group.children"
                    :key="item.title"
                    class="catalog-tag"
                    :title="[item.description || item.title, tr('doubleClickToApplyToSelected')].join('\n')"
                    draggable="true"
                    :style="{
                      backgroundColor: item.color || group.color || defaultColor,
                      color: item.textcolor || group.textcolor || defaultTextColor,
                    }"
                    aria-keyshortcuts="Shift+Enter"
                    @dragstart="dragLibrary($event, i, index)"
                    @dragover.prevent
                    @drop.stop.prevent="dropLibrary($event, i, index)"
                    @keydown.shift.enter.prevent="emit('tag', item.title)"
                    @click="scheduleFilter(item.title, $event)"
                    @dblclick="emit('tag', item.title)"
                  >
                    {{ item.title }}
                  </Button>
                </div>
                <span class="text-muted-foreground text-xs" v-else>{{ tr('noTagsInThisGroup') }}</span>
                <Button
                  class="text-primary"
                  type="button"
                  size="sm"
                  variant="ghost"
                  v-if="group.children.length"
                  @click="searchAny(group)"
                >
                  <Search />
                  {{ tr('matchTagsInThisGroup') }}
                </Button>

                <div v-if="editing" class="group-editor">
                  <form @submit.prevent class="catalog-form">
                    <div class="field">
                      <span class="field-label">{{ tr('groupName') }}</span>
                      <div class="field-control">
                        <Input v-model="group.title" :aria-label="tr('tagGroupName')" @change="saveGroups" />
                      </div>
                    </div>
                    <div class="flex items-center flex-wrap gap-2">
                      <div class="field">
                        <span class="field-label">{{ tr('groupBackground') }}</span>
                        <div class="field-control">
                          <input
                            type="color"
                            :value="group.color || defaultColor"
                            :aria-label="tr('groupBackground')"
                            @change="
                              group.color = ($event.target as HTMLInputElement).value;
                              saveGroups()
                            "
                          />
                        </div>
                      </div>
                      <div class="field">
                        <span class="field-label">{{ tr('groupTextColor') }}</span>
                        <div class="field-control">
                          <input
                            type="color"
                            :value="group.textcolor || defaultTextColor"
                            :aria-label="tr('groupTextColor')"
                            @change="
                              group.textcolor = ($event.target as HTMLInputElement).value;
                              saveGroups()
                            "
                          />
                        </div>
                      </div>
                    </div>
                  </form>
                  <div class="flex items-center flex-wrap gap-2">
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      :disabled="i === 0"
                      @click="move(groups, i, -1)"
                    >
                      {{ tr('moveUp') }}
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      :disabled="i === groups.length - 1"
                      @click="move(groups, i, 1)"
                    >
                      {{ tr('moveDown') }}
                    </Button>
                    <Button
                      class="text-destructive"
                      type="button"
                      size="sm"
                      variant="ghost"
                      @click="
                        groups.splice(i, 1);
                        saveGroups()
                      "
                    >
                      <Delete />
                      {{ tr('deleteGroup') }}
                    </Button>
                  </div>
                  <Accordion type="multiple" v-if="group.children.length" class="tag-editors">
                    <Disclosure v-for="(item, position) in group.children" :key="position" :value="position">
                      <template #title>
                        <span class="catalog-summary">
                          <span class="glyph"><Edit /></span>
                          {{ item.title }}
                        </span>
                      </template>
                      <div class="library-card-body">
                        <form @submit.prevent class="catalog-form">
                          <div class="field">
                            <span class="field-label">{{ tr('tagName') }}</span>
                            <div class="field-control">
                              <Input v-model="item.title" :aria-label="tr('tagName')" @change="saveGroups" />
                            </div>
                          </div>
                          <div class="field">
                            <span class="field-label">{{ tr('notes') }}</span>
                            <div class="field-control">
                              <Input
                                v-model="item.description"
                                :aria-label="tr('tagDescription')"
                                @change="saveGroups"
                              />
                            </div>
                          </div>
                          <div class="flex items-center flex-wrap gap-2">
                            <div class="field">
                              <span class="field-label">{{ tr('background') }}</span>
                              <div class="field-control">
                                <input
                                  type="color"
                                  :value="item.color || group.color || defaultColor"
                                  :aria-label="tr('tagBackground')"
                                  @change="
                                    item.color = ($event.target as HTMLInputElement).value;
                                    saveGroups()
                                  "
                                />
                              </div>
                            </div>
                            <div class="field">
                              <span class="field-label">{{ tr('textColor') }}</span>
                              <div class="field-control">
                                <input
                                  type="color"
                                  :value="item.textcolor || group.textcolor || defaultTextColor"
                                  :aria-label="tr('tagText')"
                                  @change="
                                    item.textcolor = ($event.target as HTMLInputElement).value;
                                    saveGroups()
                                  "
                                />
                              </div>
                            </div>
                          </div>
                        </form>
                        <div class="flex items-center flex-wrap gap-2">
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            :disabled="position === 0"
                            @click="move(group.children, position, -1)"
                          >
                            {{ tr('moveUp') }}
                          </Button>
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            :disabled="position === group.children.length - 1"
                            @click="move(group.children, position, 1)"
                          >
                            {{ tr('moveDown') }}
                          </Button>
                          <Button
                            class="text-destructive"
                            type="button"
                            size="sm"
                            variant="ghost"
                            @click="
                              group.children.splice(position, 1);
                              saveGroups()
                            "
                          >
                            {{ tr('remove') }}
                          </Button>
                        </div>
                      </div>
                    </Disclosure>
                  </Accordion>
                  <form class="catalog-inline-form" @submit.prevent="addTags(group)">
                    <Input
                      v-model="tagNames"
                      :placeholder="tr('separateTagsWithCommas')"
                      :aria-label="tr('addTags')"
                    />
                    <Button type="submit" size="sm" variant="default" :disabled="busy || !tagNames.trim()">
                      <Plus />
                      {{ tr('addTags') }}
                    </Button>
                  </form>
                  <div class="flex items-center flex-wrap gap-2">
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      :disabled="!usedTags.length"
                      @click="addTags(group, usedTags)"
                    >
                      {{ tr('collectTagsFromResults') }}
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      @click="
                        group.children.sort((a, b) => a.title.localeCompare(b.title));
                        saveGroups()
                      "
                    >
                      <Sort />
                      {{ tr('sortByName') }}
                    </Button>
                  </div>
                </div>
              </div>
            </Disclosure>
          </Accordion>
        </div>
      </TabsContent>

      <TabsContent value="directory">
        <EmptyState v-if="linked" :description="tr('folderLinkHint')" />
        <div v-else class="catalog-tab-content">
          <div class="catalog-toolbar">
            <strong class="truncate flex-1" :title="directory || tr('workspaceRoot')">
              {{ directory || tr('workspaceRoot') }}
            </strong>
            <Button size="icon-sm" variant="ghost" :loading="counting" :aria-label="tr('refreshFolderTags')"
              :title="tr('refreshFolderTags')" @click="countTags">
              <RefreshRight v-if="!counting" />
            </Button>
          </div>
          <CheckField :model-value="recursive" class="directory-recursive" @change="changeScope">{{ tr('folderRecursive') }}</CheckField>
          <p class="text-muted-foreground text-xs" role="status">
            {{ countError || counts?.failed ? tr('indexFailed') : counts?.indexing ? tr('buildingSearchIndex') : tr('folderTagHint') }}
          </p>
          <Input v-if="(counts?.tags.length ?? 0) > 12 || tagFilter" v-model="tagFilter"
            :placeholder="tr('filterTagNames')" :aria-label="tr('filterTagNames')" />
          <Skeleton v-if="counting && !counts" class="h-16" />
          <EmptyState v-else-if="!visibleCounts.length && !counts?.indexing && !counts?.failed && !countError"
            class="catalog-empty" :description="tagFilter ? tr('noTagMatches') : tr('noFolderTags')" />
          <div class="flex flex-wrap items-center gap-2">
            <Button v-for="item in visibleCounts" :key="item.title" size="sm"
              class="directory-tag max-w-full gap-2" :data-folder-tag="item.title" :title="item.title"
              :variant="filter === folderQuery(item.title) ? 'default' : 'outline'"
              :aria-pressed="filter === folderQuery(item.title)"
              @click="emit('query', filter === folderQuery(item.title) ? '' : folderQuery(item.title), recursive)">
              <span class="truncate">{{ item.title }}</span>
              <span class="tabular-nums text-xs opacity-75">{{ item.count }}</span>
            </Button>
          </div>
        </div>
      </TabsContent>

      <TabsContent value="smart">
        <div class="catalog-tab-content">
          <form class="catalog-form" @submit.prevent="addSmart()">
            <div class="field">
              <span class="field-label">{{ tr('tagType') }}</span>
              <div class="field-control">
                <Choice v-model="smart" :aria-label="tr('smartTagType')">
                  <SelectItem value="today">{{ tr('today') }}</SelectItem>
                  <SelectItem value="now">{{ tr('now') }}</SelectItem>
                  <SelectItem value="yesterday">{{ tr('yesterday') }}</SelectItem>
                  <SelectItem value="tomorrow">{{ tr('tomorrow') }}</SelectItem>
                  <SelectItem value="month">{{ tr('thisMonth') }}</SelectItem>
                  <SelectItem value="year">{{ tr('thisYear') }}</SelectItem>
                  <SelectItem value="custom">{{ tr('dateOrTime') }}</SelectItem>
                  <SelectItem value="range">{{ tr('dateRange') }}</SelectItem>
                  <SelectItem value="geo">{{ tr('coordinates') }}</SelectItem>
                </Choice>
              </div>
            </div>
            <div class="field" v-if="smart === 'custom'">
              <span class="field-label">{{ tr('dateOrTime') }}</span>
              <div class="field-control">
                <Input v-model="smartValue" :aria-label="tr('dateOrTime')" placeholder="2026-12-12" />
              </div>
            </div>
            <div class="field" v-if="smart === 'range'">
              <span class="field-label">{{ tr('dateRange') }}</span>
              <div class="field-control">
                <Input v-model="smartValue" :aria-label="tr('dateRange')" placeholder="2026-01/2026-12" />
              </div>
            </div>
            <Button type="submit" size="sm" variant="default" v-if="smart !== 'geo'" :disabled="busy">
              <Check />
              {{ tr('applyToSelection') }}
            </Button>
          </form>
          <GeoPicker v-if="smart === 'geo'" :disabled="busy" @select="(value) => addSmart('geo', value)" />
        </div>
      </TabsContent>

      <TabsContent value="settings">
        <div class="catalog-tab-content">
          <FieldEditor
            :workspace-id="workspaceId"
            :fields="catalog.fields"
            @saved="
              refresh();
              emit('changed')
            "
          />
          <Accordion type="multiple">
            <Disclosure value="preferences">
              <template #title>
                <span class="catalog-summary">
                  <span class="glyph"><Setting /></span>
                  {{ tr('tagStoragePreferences') }}
                </span>
              </template>
              <div class="library-card-body">
                <form
                  class="catalog-form"
                  @submit.prevent="
                    save('settings', {
                      mode: catalog.mode,
                      prefix: catalog.prefix,
                      delimiter: catalog.delimiter,
                      directory: locationFormat ? directory : '',
                    })
                  "
                >
                  <div class="field">
                    <span class="field-label">{{ tr('storageFormat') }}</span>
                    <div class="field-control">
                      <Choice v-model="catalog.mode" :aria-label="tr('storageFormat')">
                        <SelectItem value="native">Tagfile</SelectItem>
                        <SelectItem value="sidecar">{{ tr('sidecar') }}</SelectItem>
                        <SelectItem value="filename">{{ tr('filename') }}</SelectItem>
                      </Choice>
                    </div>
                  </div>
                  <div class="catalog-form-grid">
                    <div class="field">
                      <span class="field-label">{{ tr('containerPrefix') }}</span>
                      <div class="field-control">
                        <Input v-model="catalog.prefix" :aria-label="tr('tagContainerPrefix')" />
                      </div>
                    </div>
                    <div class="field">
                      <span class="field-label">{{ tr('separator') }}</span>
                      <div class="field-control">
                        <Input v-model="catalog.delimiter" maxlength="1" :aria-label="tr('tagSeparator')" />
                      </div>
                    </div>
                  </div>
                  <div class="field" v-if="directory">
                    <div class="field-control">
                      <CheckField v-model="locationFormat">{{ tr('applyOnlyToThisFolder') }}</CheckField>
                    </div>
                  </div>
                  <Button type="submit" size="sm" variant="default">{{ tr('saveFormat') }}</Button>
                </form>
                <form @submit.prevent class="catalog-form">
                  <div class="field">
                    <span class="field-label">{{ tr('autoCollectionLimit') }}</span>
                    <div class="field-control">
                      <Input
                        :aria-label="tr('autoCollectionLimit')"
                        type="number"
                        v-model="catalog.collectMax"
                        :min="0"
                        :max="1000"
                        @change="save('collect', { maximum: Number(($event.target as HTMLInputElement).value) })"
                      />
                    </div>
                  </div>
                  <div class="field">
                    <div class="field-control">
                      <CheckField v-model="dragOrder" @change="savePreferences">
                        {{ tr('dragToReorder') }}
                      </CheckField>
                    </div>
                  </div>
                  <div class="flex items-center flex-wrap gap-2">
                    <div class="field">
                      <span class="field-label">{{ tr('defaultBackground') }}</span>
                      <div class="field-control">
                        <input
                          type="color"
                          :value="defaultColor"
                          :aria-label="tr('defaultBackground')"
                          @change="
                            defaultColor = ($event.target as HTMLInputElement).value;
                            savePreferences()
                          "
                        />
                      </div>
                    </div>
                    <div class="field">
                      <span class="field-label">{{ tr('defaultTextColor') }}</span>
                      <div class="field-control">
                        <input
                          type="color"
                          :value="defaultTextColor"
                          :aria-label="tr('defaultTextColor')"
                          @change="
                            defaultTextColor = ($event.target as HTMLInputElement).value;
                            savePreferences()
                          "
                        />
                      </div>
                    </div>
                  </div>
                </form>
              </div>
            </Disclosure>
            <Disclosure value="import-export">
              <template #title>
                <span class="catalog-summary">
                  <span class="glyph"><Upload /></span>
                  {{ tr('importExport') }}
                </span>
              </template>
              <div class="library-card-body">
                <div class="segments" role="group" :aria-label="tr('libraryToImportOrExport')">
                  <button :aria-pressed="!personal" @click="personal = false">{{ tr('workspaces') }}</button>
                  <button :aria-pressed="personal" @click="personal = true">{{ tr('personalTags') }}</button>
                </div>
                <div class="flex items-center flex-wrap gap-2">
                  <Button type="button" size="sm" variant="outline" :disabled="busy || linked"
                    class="import-folder-groups" @click="importFolderGroups">
                    <Upload /> {{ tr('importFolderGroups') }}
                  </Button>
                  <span class="text-xs text-muted-foreground w-full">{{ tr('folderGroupsSource') }} <code>.ts/tsl.json</code></span>
                  <input ref="upload" type="file" hidden accept=".json,application/json" @change="importLibrary" />
                  <Button type="button" size="sm" variant="outline" :disabled="busy" @click="upload?.click()">
                    <Upload />
                    {{ tr('importTagLibrary') }}
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    @click="
                      exported = JSON.stringify(
                        { appName: 'Tagfile', appVersion: '0.3.1', settingsVersion: 3, tagGroups: groups },
                        null,
                        2,
                      )
                    "
                  >
                    <Download />
                    {{ tr('exportLibraryJson') }}
                  </Button>
                </div>
                <Textarea
                  v-if="exported"
                  :model-value="exported"
                  :rows="6"
                  readonly
                  :aria-label="tr('tagLibraryJson')"
                />
              </div>
            </Disclosure>
          </Accordion>
        </div>
      </TabsContent>
    </Tabs>
  </section>
  <EmptyState v-else-if="loadFailed" class="catalog-empty" :description="tr('cannotLoadTagLibrary')">
    <Button type="button" size="sm" variant="outline" @click="refresh(true)">{{ tr('retry') }}</Button>
  </EmptyState>
  <Skeleton class="h-24 w-full" v-else role="status" :aria-label="tr('loadingTagLibrary')" />
</template>

<style scoped>
.catalog {
  --section-padding: 12px;
  min-width: 0;
}
.catalog-tab-content {
  display: grid;
  gap: 10px;
  min-width: 0;
}
.catalog-filter {
  justify-self: start;
}
.catalog :deep([data-slot='accordion-content']) {
  padding-block-end: 10px;
}
.catalog-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.catalog-summary {
  display: flex;
  flex: 1;
  align-items: center;
  gap: 8px;
  min-width: 0;
  overflow-wrap: anywhere;
  text-align: start;
}
.catalog-summary > .glyph {
  color: var(--primary);
}
.catalog-summary[draggable='true'] {
  cursor: grab;
}
.library-card-body,
.group-editor {
  display: grid;
  align-content: start;
  gap: 8px;
  min-width: 0;
}
.library-card-body > button {
  justify-self: start;
}
.catalog-tag {
  max-inline-size: 100%;
  overflow: hidden;
}
.catalog-tag :deep(span) {
  overflow: hidden;
  text-overflow: ellipsis;
}
.group-editor {
  padding-block-start: 10px;
  border-top: 1px solid var(--border);
}
.tag-editors {
  margin-block: 2px;
}
.catalog-inline-form,
.catalog-form-grid {
  display: grid;
  gap: 8px;
  min-width: 0;
}
.catalog-inline-form {
  display: flex;
  flex-wrap: wrap;
  align-items: end;
}
.catalog-inline-form > input {
  flex: 1 1 140px;
  min-width: 0;
}
.catalog-inline-form > button {
  flex: 0 0 auto;
}
.catalog-form-grid {
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 120px), 1fr));
}
.catalog-form {
  margin: 0;
}
.catalog-form :deep(.field) {
  margin-block-end: 8px;
}
</style>
