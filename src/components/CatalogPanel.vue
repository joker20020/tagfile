<script setup lang="ts">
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

const props = defineProps<{ workspaceId: string; directory: string; usedTags: string[] }>()
const emit = defineEmits<{
  query: [value: string]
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
watch(() => props.directory, () => {
  window.clearTimeout(filterTimer)
  filters.value = []
})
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
const directoryCatalog = ref<{ path: string; groups: Group[] }>()
const directoryGroups = computed(() =>
  directoryCatalog.value?.path === props.directory ? directoryCatalog.value.groups : [],
)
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
    directoryCatalog.value = { path, groups: data.locationGroups ?? [] }
    if (manual) notify('success', '当前目录标签已刷新')
  }, '无法读取标签库，请重试。')
  if (path === props.directory) loadFailed.value = !loaded && !catalog.value
}

watch(
  () => [props.workspaceId, props.directory],
  () => refresh(),
  { immediate: true },
)

async function save(action: string, values: Record<string, unknown>) {
  await evaluate(
    async () => apply(await request<Catalog>('catalog.update', { action, values })),
    '无法保存标签库，请检查输入。',
    '标签库已保存',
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
    '无法导入标签库，请检查 JSON 格式。',
    '标签库已导入',
  )
  if (upload.value) upload.value.value = ''
}

async function addSmart(kind = smart.value, value = smartValue.value) {
  await evaluate(async () => {
    const result = await request<{ tag: string }>('catalog.smart', { kind, value })
    emit('tag', result.tag)
  }, '无法生成智能标签，请检查输入。')
}

function searchAny(group: Group) {
  filters.value = []
  emit('query', group.children.map((item) => JSON.stringify('|' + item.title)).join(' '))
}

function presets() {
  const sets = [
    ['常用', 'book', 'paper'],
    ['GTD', 'done', 'next', 'maybe', 'waiting'],
    ['优先级', 'high', 'medium', 'low'],
    ['评分', '1star', '2star', '3star', '4star', '5star'],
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
  <section v-if="catalog" class="catalog" aria-label="标签库" :aria-busy="busy">
    <Tabs v-model="activeTab" class="catalog-tabs">
      <TabsList class="w-full sticky top-0 z-10" aria-label="标签库功能">
        <TabsTrigger value="groups">标签分组</TabsTrigger>
        <TabsTrigger value="directory">目录标签</TabsTrigger>
        <TabsTrigger value="smart">智能标签</TabsTrigger>
        <TabsTrigger value="settings">字段与设置</TabsTrigger>
      </TabsList>
      <TabsContent value="groups">
        <div class="catalog-tab-content">
          <div class="catalog-toolbar">
            <div class="segments" role="group" aria-label="标签库范围">
              <button :aria-pressed="!personal" @click="personal = false">工作空间</button>
              <button :aria-pressed="personal" @click="personal = true">个人标签</button>
            </div>
            <Button
              type="button"
              size="sm"
              :variant="editing ? 'default' : 'outline'"
              :aria-pressed="editing"
              @click="editing = !editing"
            >
              <component :is="editing ? Check : Setting" />
              {{ editing ? '完成编辑' : '管理分组' }}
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
            查看未标记文件
          </Button>
          <div class="rounded-lg bg-muted p-3 grid gap-2">
            <p class="text-xs text-muted-foreground">单击筛选，Ctrl + 单击组合标签，双击应用到所选条目</p>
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
                清空筛选
              </Button>
            </div>
          </div>
          <SectionPanel v-if="editing">
            <div class="library-card-body">
              <form class="catalog-inline-form" @submit.prevent="addGroup">
                <Input v-model="groupName" aria-label="新标签组" placeholder="标签组名称" required />
                <Button type="submit" size="sm" variant="default" :disabled="busy || !groupName.trim()">
                  <Plus />
                  创建组
                </Button>
              </form>
              <div class="flex items-center flex-wrap gap-2">
                <Button type="button" size="sm" variant="outline" @click="presets">
                  <CollectionTag />
                  添加预设标签组
                </Button>
              </div>
            </div>
          </SectionPanel>
          <EmptyState v-if="!groups.length" class="catalog-empty" description="此标签库暂无分组" />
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
                    :title="[item.description || item.title, '双击应用到所选条目'].join('\n')"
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
                <span class="text-muted-foreground text-xs" v-else>此分组没有标签</span>
                <Button
                  class="text-primary"
                  type="button"
                  size="sm"
                  variant="ghost"
                  v-if="group.children.length"
                  @click="searchAny(group)"
                >
                  <Search />
                  匹配本组标签
                </Button>

                <div v-if="editing" class="group-editor">
                  <form @submit.prevent class="catalog-form">
                    <div class="field">
                      <span class="field-label">分组名称</span>
                      <div class="field-control">
                        <Input v-model="group.title" aria-label="标签组名称" @change="saveGroups" />
                      </div>
                    </div>
                    <div class="flex items-center flex-wrap gap-2">
                      <div class="field">
                        <span class="field-label">组默认背景</span>
                        <div class="field-control">
                          <input
                            type="color"
                            :value="group.color || defaultColor"
                            aria-label="组默认背景"
                            @change="
                              group.color = ($event.target as HTMLInputElement).value;
                              saveGroups()
                            "
                          />
                        </div>
                      </div>
                      <div class="field">
                        <span class="field-label">组默认文字</span>
                        <div class="field-control">
                          <input
                            type="color"
                            :value="group.textcolor || defaultTextColor"
                            aria-label="组默认文字"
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
                      上移
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      :disabled="i === groups.length - 1"
                      @click="move(groups, i, 1)"
                    >
                      下移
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
                      删除组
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
                            <span class="field-label">标签名称</span>
                            <div class="field-control">
                              <Input v-model="item.title" aria-label="标签名称" @change="saveGroups" />
                            </div>
                          </div>
                          <div class="field">
                            <span class="field-label">说明</span>
                            <div class="field-control">
                              <Input v-model="item.description" aria-label="标签说明" @change="saveGroups" />
                            </div>
                          </div>
                          <div class="flex items-center flex-wrap gap-2">
                            <div class="field">
                              <span class="field-label">背景</span>
                              <div class="field-control">
                                <input
                                  type="color"
                                  :value="item.color || group.color || defaultColor"
                                  aria-label="标签背景"
                                  @change="
                                    item.color = ($event.target as HTMLInputElement).value;
                                    saveGroups()
                                  "
                                />
                              </div>
                            </div>
                            <div class="field">
                              <span class="field-label">文字</span>
                              <div class="field-control">
                                <input
                                  type="color"
                                  :value="item.textcolor || group.textcolor || defaultTextColor"
                                  aria-label="标签文字"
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
                            上移
                          </Button>
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            :disabled="position === group.children.length - 1"
                            @click="move(group.children, position, 1)"
                          >
                            下移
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
                            移除
                          </Button>
                        </div>
                      </div>
                    </Disclosure>
                  </Accordion>
                  <form class="catalog-inline-form" @submit.prevent="addTags(group)">
                    <Input v-model="tagNames" placeholder="逗号隔开多个标签" aria-label="添加标签" />
                    <Button type="submit" size="sm" variant="default" :disabled="busy || !tagNames.trim()">
                      <Plus />
                      添加标签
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
                      收集当前结果标签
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
                      按名称排序
                    </Button>
                  </div>
                </div>
              </div>
            </Disclosure>
          </Accordion>
        </div>
      </TabsContent>

      <TabsContent value="directory">
        <div class="catalog-tab-content">
          <SectionPanel>
            <div class="library-card-body">
              <span class="truncate catalog-directory" :title="directory || '工作空间根目录'">
                {{ directory || '工作空间根目录' }}
              </span>
              <span class="text-muted-foreground text-xs">
                从当前目录的 TagSpaces 标签组文件
                <code>.ts/tsl.json</code>
                读取。单击标签可筛选文件。
              </span>
              <Button type="button" size="sm" variant="outline" :loading="busy" @click="refresh(true)">
                <RefreshRight />
                刷新当前目录标签
              </Button>
            </div>
          </SectionPanel>
          <EmptyState
            v-if="!busy && !directoryGroups.length"
            class="catalog-empty"
            description="当前目录没有可用的 TagSpaces 标签组"
          />
          <SectionPanel v-for="(group, index) in directoryGroups" :key="groupKey(group, index)">
            <div class="location-group">
              <strong>{{ group.title }}</strong>
              <div class="flex items-center flex-wrap gap-2 catalog-tags">
                <Button
                  type="button"
                  size="sm"
                  variant="default"
                  v-for="item in group.children"
                  :key="item.title"
                  class="catalog-tag"
                  @click="emit('query', JSON.stringify('+' + item.title))"
                >
                  {{ item.title }}
                </Button>
              </div>
            </div>
          </SectionPanel>
        </div>
      </TabsContent>

      <TabsContent value="smart">
        <div class="catalog-tab-content">
          <form class="catalog-form" @submit.prevent="addSmart()">
            <div class="field">
              <span class="field-label">标签类型</span>
              <div class="field-control">
                <Choice v-model="smart" aria-label="智能标签类型">
                  <SelectItem value="today">今天</SelectItem>
                  <SelectItem value="now">现在</SelectItem>
                  <SelectItem value="yesterday">昨天</SelectItem>
                  <SelectItem value="tomorrow">明天</SelectItem>
                  <SelectItem value="month">本月</SelectItem>
                  <SelectItem value="year">今年</SelectItem>
                  <SelectItem value="custom">指定日期或时间</SelectItem>
                  <SelectItem value="range">日期范围</SelectItem>
                  <SelectItem value="geo">地理坐标</SelectItem>
                </Choice>
              </div>
            </div>
            <div class="field" v-if="smart === 'custom'">
              <span class="field-label">指定日期或时间</span>
              <div class="field-control">
                <Input v-model="smartValue" aria-label="指定日期或时间" placeholder="2026-12-12" />
              </div>
            </div>
            <div class="field" v-if="smart === 'range'">
              <span class="field-label">日期范围</span>
              <div class="field-control">
                <Input v-model="smartValue" aria-label="日期范围" placeholder="2026-01/2026-12" />
              </div>
            </div>
            <Button type="submit" size="sm" variant="default" v-if="smart !== 'geo'" :disabled="busy">
              <Check />
              应用到所选条目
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
                  标签存储与偏好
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
                    <span class="field-label">存储格式</span>
                    <div class="field-control">
                      <Choice v-model="catalog.mode" aria-label="存储格式">
                        <SelectItem value="native">Tagfile</SelectItem>
                        <SelectItem value="sidecar">伴随文件</SelectItem>
                        <SelectItem value="filename">文件名</SelectItem>
                      </Choice>
                    </div>
                  </div>
                  <div class="catalog-form-grid">
                    <div class="field">
                      <span class="field-label">容器前缀</span>
                      <div class="field-control"><Input v-model="catalog.prefix" aria-label="标签容器前缀" /></div>
                    </div>
                    <div class="field">
                      <span class="field-label">分隔符</span>
                      <div class="field-control">
                        <Input v-model="catalog.delimiter" maxlength="1" aria-label="标签分隔符" />
                      </div>
                    </div>
                  </div>
                  <div class="field" v-if="directory">
                    <div class="field-control">
                      <CheckField v-model="locationFormat">仅为当前目录设置格式</CheckField>
                    </div>
                  </div>
                  <Button type="submit" size="sm" variant="default">保存格式</Button>
                </form>
                <form @submit.prevent class="catalog-form">
                  <div class="field">
                    <span class="field-label">自动收集上限</span>
                    <div class="field-control">
                      <Input aria-label="自动收集上限"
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
                      <CheckField v-model="dragOrder" @change="savePreferences">启用拖动排序</CheckField>
                    </div>
                  </div>
                  <div class="flex items-center flex-wrap gap-2">
                    <div class="field">
                      <span class="field-label">默认背景</span>
                      <div class="field-control">
                        <input
                          type="color"
                          :value="defaultColor"
                          aria-label="默认背景"
                          @change="
                            defaultColor = ($event.target as HTMLInputElement).value;
                            savePreferences()
                          "
                        />
                      </div>
                    </div>
                    <div class="field">
                      <span class="field-label">默认文字</span>
                      <div class="field-control">
                        <input
                          type="color"
                          :value="defaultTextColor"
                          aria-label="默认文字"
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
                  导入与导出
                </span>
              </template>
              <div class="library-card-body">
                <div class="segments" role="group" aria-label="导入和导出的标签库">
                  <button :aria-pressed="!personal" @click="personal = false">工作空间</button>
                  <button :aria-pressed="personal" @click="personal = true">个人标签</button>
                </div>
                <div class="flex items-center flex-wrap gap-2">
                  <input ref="upload" type="file" hidden accept=".json,application/json" @change="importLibrary" />
                  <Button type="button" size="sm" variant="outline" :disabled="busy" @click="upload?.click()">
                    <Upload />
                    导入标签库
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
                    导出标签库 JSON
                  </Button>
                </div>
                <Textarea v-if="exported" :model-value="exported" :rows="6" readonly aria-label="标签库 JSON" />
              </div>
            </Disclosure>
          </Accordion>
        </div>
      </TabsContent>
    </Tabs>
  </section>
  <EmptyState v-else-if="loadFailed" class="catalog-empty" description="无法读取标签库">
    <Button type="button" size="sm" variant="outline" @click="refresh(true)">重试</Button>
  </EmptyState>
  <Skeleton class="h-24 w-full" v-else role="status" aria-label="正在读取标签库" />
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
.catalog-directory {
  min-width: 0;
  font-weight: 650;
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
.group-editor,
.location-group {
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
