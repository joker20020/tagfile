<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { bridge } from './bridge'
import FieldEditor, { type Field } from './FieldEditor.vue'
import GeoPicker from './GeoPicker.vue'
import Icon from './Icon.vue'

interface Tag { title: string; color?: string; textcolor?: string; description?: string }
interface Group { uuid?: string; title: string; color?: string; textcolor?: string; children: Tag[] }
export type { Field } from './FieldEditor.vue'
interface Catalog { mode: string; delimiter: string; prefix: string; groups: Group[]; fields: Field[];
  personalGroups: Group[]; locationGroups: Group[]; collectMax?: number;
  defaultColor?: string; defaultTextColor?: string; dragOrder?: boolean }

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
const smart = ref('today')
const smartValue = ref('')
const error = ref('')
const exported = ref('')
const busy = ref(false)
const personal = ref(false)
const locationFormat = ref(false)
const groups = computed(() => (personal.value ? catalog.value?.personalGroups : catalog.value?.groups) ?? [])
const defaultColor = ref('#dbe7fb')
const defaultTextColor = ref('#202638')
const dragOrder = ref(true)
const reorderType = 'application/x-tagfile-library-position'

async function request<T>(command: string, args: Record<string, unknown> = {}) {
  return bridge.invoke<T>(command, { scope: 'active', workspaceId: props.workspaceId, ...args })
}

async function evaluate(work: () => Promise<void>) {
  busy.value = true
  error.value = ''
  try { await work() }
  catch { error.value = '无法保存标签库或字段定义，请检查输入。' }
  finally { busy.value = false }
}

function apply(data: Catalog) {
  catalog.value = data
  defaultColor.value = data.defaultColor ?? '#dbe7fb'
  defaultTextColor.value = data.defaultTextColor ?? '#202638'
  dragOrder.value = data.dragOrder ?? true
  emit('fields', data.fields)
}

async function refresh() {
  await evaluate(async () => apply(await request<Catalog>('catalog.read', { directory: props.directory })))
}

watch(() => [props.workspaceId, props.directory], refresh, { immediate: true })

async function save(action: string, values: Record<string, unknown>) {
  await evaluate(async () => apply(await request<Catalog>('catalog.update', { action, values })))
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
  const titles = new Set(group.children.map(item => item.title))
  for (const title of names.map(name => name.trim()).filter(Boolean)) {
    if (!titles.has(title)) {
      group.children.push({ title, color: group.color || defaultColor.value,
        textcolor: group.textcolor || defaultTextColor.value, description: '' })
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
  if (tag !== undefined) event.dataTransfer?.setData('application/x-tagfile-tag', groups.value[group].children[tag].title)
  if (editing.value && dragOrder.value) {
    event.dataTransfer?.setData(reorderType, JSON.stringify({ group, tag, personal: personal.value }))
  }
}

function dropLibrary(event: DragEvent, group: number, tag?: number) {
  const raw = event.dataTransfer?.getData(reorderType)
  if (!raw || !editing.value || !dragOrder.value) return
  let source: { group: number; tag?: number; personal: boolean }
  try { source = JSON.parse(raw) }
  catch { return }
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
    if (!moving || (from === into && source.tag === tag) ||
        (from !== into && into.children.some(item => item.title === moving.title))) return
    from.children.splice(source.tag, 1)
    into.children.splice(tag ?? into.children.length, 0, moving)
  }
  saveGroups()
}

function savePreferences() {
  return save('tagPreferences', { defaultColor: defaultColor.value, defaultTextColor: defaultTextColor.value, dragOrder: dragOrder.value })
}

async function importLibrary(event: Event) {
  const input = event.target as HTMLInputElement
  if (!input.files?.length) return
  const file = input.files[0]
  await evaluate(async () => {
    const raw = JSON.parse(await file.text())
    const incoming = Array.isArray(raw) ? raw : raw.tagGroups ?? raw.groups
    apply(await request<Catalog>('catalog.update', {
      action: personal.value ? 'personal' : 'groups', values: { groups: [...groups.value, ...incoming] },
    }))
  })
  input.value = ''
}

async function addSmart(kind = smart.value, value = smartValue.value) {
  await evaluate(async () => {
    const result = await request<{ tag: string }>('catalog.smart', { kind, value })
    emit('tag', result.tag)
  })
}

function searchAny(group: Group) {
  emit('query', group.children.map(item => JSON.stringify('|' + item.title)).join(' '))
}

function presets() {
  const sets = [
    ['常用', 'book', 'paper'], ['GTD', 'done', 'next', 'maybe', 'waiting'],
    ['优先级', 'high', 'medium', 'low'], ['评分', '1star', '2star', '3star', '4star', '5star'],
  ]
  for (const [title, ...tags] of sets) {
    if (!groups.value.some(group => group.title === title)) {
      groups.value.push({ title, children: tags.map((title, i) => ({
        title, color: ['#ffd9b3', '#fff0a8', '#d7efc3', '#cee3ff', '#e1d4ff'][i],
      })) })
    }
  }
  saveGroups()
}
</script>

<template>
  <section v-if="catalog" class="catalog" aria-label="标签库" :aria-busy="busy">
    <div class="catalog-toolbar">
      <div class="library-scope" role="group" aria-label="标签库范围">
        <button type="button" :aria-pressed="!personal" @click="personal = false">工作空间</button>
        <button type="button" :aria-pressed="personal" @click="personal = true">个人标签</button>
      </div>
      <button type="button" class="secondary" :aria-pressed="editing" @click="editing = !editing">
        <Icon :name="editing ? 'check' : 'settings'" />{{ editing ? '完成编辑' : '管理' }}
      </button>
    </div>
    <p v-if="error" class="catalog-error" role="alert"><Icon name="alert" />{{ error }}</p>

    <div class="catalog-heading">
      <h3>标签分组</h3>
      <button type="button" class="secondary library-link" @click="emit('query', 'tag:untagged')">
        <Icon name="search" />查看未标记文件
      </button>
    </div>
    <div v-if="!groups.length" class="catalog-empty">
      <span class="catalog-symbol"><Icon name="tags" /></span>
      <div><strong>此标签库还没有分组</strong>
        <p>{{ editing ? '在下方创建分组，或添加一组预设。' : '进入管理模式创建分组或导入已有标签。' }}</p>
      </div>
    </div>
    <details v-for="(group, i) in groups" :key="group.uuid ?? i" class="library-card" open>
      <summary :draggable="editing && dragOrder" @dragstart="dragLibrary($event, i)"
               @dragover.prevent @drop.stop.prevent="dropLibrary($event, i)">
        <Icon :name="editing && dragOrder ? 'grip' : 'tags'" />
        <span>{{ group.title }}</span><span class="tag-count">{{ group.children.length }}</span>
        <Icon name="chevron-down" class="summary-chevron" />
      </summary>
      <div class="library-card-body">
        <div v-if="group.children.length" class="tag-list">
          <button v-for="(item, index) in group.children" :key="item.title" type="button" class="chip"
                :title="[item.description || item.title, '双击应用到所选条目'].join('\n')" draggable="true"
                :style="{ backgroundColor: item.color || group.color || defaultColor, color: item.textcolor || group.textcolor || defaultTextColor }"
                @dragstart="dragLibrary($event, i, index)" @dragover.prevent @drop.stop.prevent="dropLibrary($event, i, index)"
                aria-keyshortcuts="Shift+Enter" @keydown.shift.enter.prevent="emit('tag', item.title)"
                @click="emit('query', JSON.stringify('+' + item.title))" @dblclick="emit('tag', item.title)">
            <Icon name="tag" />{{ item.title }}
          </button>
        </div>
        <p v-else class="catalog-note">此分组没有标签</p>
        <button v-if="group.children.length" type="button" class="secondary library-link" @click="searchAny(group)">
          <Icon name="search" />匹配本组标签
        </button>

        <div v-if="editing" class="group-editor">
          <label class="catalog-control">分组名称<input v-model="group.title" aria-label="标签组名称" @change="saveGroups"></label>
          <div class="color-controls">
            <label>组默认背景<input type="color" :value="group.color || defaultColor"
                @change="group.color = ($event.target as HTMLInputElement).value; saveGroups()"></label>
            <label>组默认文字<input type="color" :value="group.textcolor || defaultTextColor"
                @change="group.textcolor = ($event.target as HTMLInputElement).value; saveGroups()"></label>
          </div>
          <div class="library-actions">
            <button type="button" class="secondary" :disabled="i === 0" @click="move(groups, i, -1)">上移</button>
            <button type="button" class="secondary" :disabled="i === groups.length - 1" @click="move(groups, i, 1)">下移</button>
            <button type="button" class="secondary library-danger" @click="groups.splice(i, 1); saveGroups()"><Icon name="trash" />删除组</button>
          </div>
          <details v-for="(item, position) in group.children" :key="position" class="tag-editor">
            <summary><Icon name="pencil" /><span>{{ item.title }}</span><Icon name="chevron-down" class="summary-chevron" /></summary>
            <div class="tag-editor-body">
              <label class="catalog-control">标签名称<input v-model="item.title" aria-label="标签名称" @change="saveGroups"></label>
              <label class="catalog-control">说明<input v-model="item.description" aria-label="标签说明" @change="saveGroups"></label>
              <div class="color-controls">
                <label>背景<input v-model="item.color" type="color" @change="saveGroups"></label>
                <label>文字<input v-model="item.textcolor" type="color" @change="saveGroups"></label>
              </div>
              <div class="library-actions">
                <button type="button" class="secondary" :disabled="position === 0" @click="move(group.children, position, -1)">上移</button>
                <button type="button" class="secondary" :disabled="position === group.children.length - 1" @click="move(group.children, position, 1)">下移</button>
                <button type="button" class="secondary library-danger" @click="group.children.splice(position, 1); saveGroups()">移除</button>
              </div>
            </div>
          </details>
          <form class="catalog-inline-form" @submit.prevent="addTags(group)">
            <input v-model="tagNames" placeholder="逗号隔开多个标签" aria-label="添加标签">
            <button :disabled="busy"><Icon name="plus" />添加标签</button>
          </form>
          <div class="library-actions">
            <button type="button" class="secondary" :disabled="!usedTags.length" @click="addTags(group, usedTags)">收集当前结果标签</button>
            <button type="button" class="secondary" @click="group.children.sort((a, b) => a.title.localeCompare(b.title)); saveGroups()">
              <Icon name="sort" />按名称排序
            </button>
          </div>
        </div>
      </div>
    </details>
    <div v-if="editing" class="library-card library-card-body">
      <form class="catalog-inline-form" @submit.prevent="addGroup">
        <input v-model="groupName" aria-label="新标签组" placeholder="标签组名称" required>
        <button><Icon name="plus" />创建组</button>
      </form>
      <div class="library-actions">
        <button type="button" class="secondary" @click="presets"><Icon name="layers" />添加预设标签组</button>
        <button type="button" class="secondary" @click="refresh">重载位置标签</button>
      </div>
    </div>
    <details v-if="catalog.locationGroups?.length" class="library-card">
      <summary><Icon name="layers" /><span>当前位置标签组</span><Icon name="chevron-down" class="summary-chevron" /></summary>
      <div class="library-card-body">
        <div v-for="group in catalog.locationGroups" :key="group.uuid"><strong>{{ group.title }}</strong>
          <div class="tag-list"><button v-for="item in group.children" :key="item.title" type="button" class="chip"
              @click="emit('query', JSON.stringify('+' + item.title))"><Icon name="tag" />{{ item.title }}</button></div>
        </div>
      </div>
    </details>

    <details class="library-card">
      <summary><Icon name="clock" /><span>智能标签</span><Icon name="chevron-down" class="summary-chevron" /></summary>
      <div class="library-card-body">
        <form class="smart-form" @submit.prevent="addSmart()">
          <label class="catalog-control">标签类型<select v-model="smart" aria-label="智能标签类型">
            <option value="today">今天</option><option value="now">现在</option><option value="yesterday">昨天</option>
            <option value="tomorrow">明天</option><option value="month">本月</option><option value="year">今年</option>
            <option value="custom">指定日期或时间</option><option value="range">日期范围</option><option value="geo">地理坐标</option>
          </select></label>
          <label v-if="smart === 'custom'" class="catalog-control">指定日期或时间
            <input v-model="smartValue" aria-label="指定日期或时间" placeholder="2026-12-12">
          </label>
          <label v-if="smart === 'range'" class="catalog-control">日期范围
            <input v-model="smartValue" aria-label="日期范围" placeholder="2026-01/2026-12">
          </label>
          <button v-if="smart !== 'geo'" :disabled="busy"><Icon name="check" />应用到所选条目</button>
        </form>
        <GeoPicker v-if="smart === 'geo'" :disabled="busy" @select="value => addSmart('geo', value)" />
      </div>
    </details>

    <template v-if="editing">
      <FieldEditor :workspace-id="workspaceId" :fields="catalog.fields" @saved="refresh(); emit('changed')" />
      <details class="library-card">
        <summary><Icon name="settings" /><span>标签存储与偏好</span><Icon name="chevron-down" class="summary-chevron" /></summary>
        <div class="library-card-body">
          <form class="storage-form" @submit.prevent="save('settings', { mode: catalog.mode, prefix: catalog.prefix, delimiter: catalog.delimiter, directory: locationFormat ? directory : '' })">
            <label class="catalog-control">存储格式<select v-model="catalog.mode" aria-label="存储格式">
              <option value="native">Tagfile</option><option value="sidecar">伴随文件</option><option value="filename">文件名</option>
            </select></label>
            <div class="catalog-form-grid">
              <label class="catalog-control">容器前缀<input v-model="catalog.prefix" aria-label="标签容器前缀"></label>
              <label class="catalog-control">分隔符<input v-model="catalog.delimiter" maxlength="1" aria-label="标签分隔符"></label>
            </div>
            <label v-if="directory" class="catalog-check"><input v-model="locationFormat" type="checkbox">仅为当前目录设置格式</label>
            <button>保存格式</button>
          </form>
          <label class="catalog-control">自动收集上限
            <input v-model.number="catalog.collectMax" type="number" min="0" max="1000" @change="save('collect', { maximum: catalog.collectMax })">
          </label>
          <label class="catalog-check"><input v-model="dragOrder" type="checkbox" @change="savePreferences">启用拖动排序</label>
          <div class="color-controls">
            <label>默认背景<input v-model="defaultColor" type="color" @change="savePreferences"></label>
            <label>默认文字<input v-model="defaultTextColor" type="color" @change="savePreferences"></label>
          </div>
        </div>
      </details>
      <details class="library-card">
        <summary><Icon name="upload" /><span>导入与导出</span><Icon name="chevron-down" class="summary-chevron" /></summary>
        <div class="library-card-body">
          <label class="catalog-control">导入标签库<input type="file" accept=".json,application/json" @change="importLibrary"></label>
          <button type="button" class="secondary" @click="exported = JSON.stringify({ appName: 'Tagfile', appVersion: '0.3.1', settingsVersion: 3, tagGroups: groups }, null, 2)">
            <Icon name="download" />导出标签库 JSON
          </button>
          <textarea v-if="exported" :value="exported" readonly aria-label="标签库 JSON"></textarea>
        </div>
      </details>
    </template>
  </section>
  <p v-else-if="error" class="catalog-error" role="alert"><Icon name="alert" />{{ error }}</p>
  <p v-else class="catalog-note" role="status">正在读取标签库…</p>
</template>

<style scoped>
.catalog { display: grid; align-content: start; gap: 10px; min-width: 0; }
.catalog-toolbar, .catalog-heading { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.catalog-heading { margin-top: 5px; }
.catalog-heading h3 { margin: 0; font-size: .9rem; font-weight: 650; }
.library-scope { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 3px; padding: 3px; border-radius: 8px; border: 1px solid var(--line); background: var(--canvas); }
.library-scope button { border: 1px solid transparent; background: transparent; color: var(--muted); min-height: 29px; padding-block: 3px; white-space: nowrap; }
.library-scope button[aria-pressed="true"] { background: var(--surface); border-color: var(--line); color: var(--accent-ink); }
.catalog-toolbar > button[aria-pressed="true"] { color: var(--accent-ink); background: var(--accent-soft); border-color: var(--accent-soft); }
.library-card, .catalog-empty { min-width: 0; background: var(--surface); border: 1px solid var(--line); border-radius: 9px; }
.catalog-empty { display: flex; align-items: center; gap: 12px; padding: 16px; }
.catalog-empty p { margin: 3px 0 0; color: var(--muted); font-size: .78rem; line-height: 1.55; }
.catalog-symbol { display: grid; place-items: center; flex: 0 0 36px; height: 36px; border-radius: 9px; background: var(--accent-soft); color: var(--accent-ink); }
.library-card summary, .tag-editor summary { display: flex; gap: 8px; align-items: center; padding: 10px 12px; cursor: pointer; list-style: none; font-weight: 600; color: var(--ink); }
.library-card summary:hover, .tag-editor summary:hover { background: var(--tint); border-radius: inherit; }
.library-card summary::-webkit-details-marker, .tag-editor summary::-webkit-details-marker { display: none; }
.library-card summary > span:first-of-type { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.library-card summary[draggable="true"] { cursor: grab; }
.library-card summary > svg:first-child, .tag-editor summary > svg:first-child { color: var(--accent); }
.summary-chevron { margin-inline-start: auto; flex-shrink: 0; color: var(--muted); }
details[open] > summary .summary-chevron { transform: rotate(180deg); }
.tag-count { background: var(--tint); color: var(--muted); border-radius: 6px; min-width: 22px; padding: 2px 5px; text-align: center; font-size: .72rem; font-variant-numeric: tabular-nums; }
.library-card-body { display: grid; justify-items: start; align-items: start; gap: 9px; padding: 11px 12px 12px; min-width: 0; }
details.library-card > .library-card-body { border-top: 1px solid var(--line); }
.catalog-note { margin: 0; color: var(--muted); font-size: .81rem; }
.library-actions, .tag-list { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; min-width: 0; margin: 0; }
.tag-list > button { min-height: 27px; padding: 3px 8px; max-width: 100%; overflow-wrap: anywhere; text-align: start; }
.tag-list > button > svg { width: 12px; height: 12px; }
.library-link { min-height: 28px; background: transparent; border-color: transparent; color: var(--accent-ink); padding: 3px 5px; font-size: .77rem; }
.catalog-inline-form { display: grid; grid-template-columns: minmax(0, 1fr) auto; width: 100%; gap: 7px; margin: 0; }
.smart-form, .storage-form, .group-editor, .tag-editor-body { display: grid; justify-items: start; gap: 10px; width: 100%; margin: 0; }
.group-editor { border-top: 1px solid var(--line); margin-top: 3px; padding-top: 10px; }
.storage-form { padding-bottom: 11px; border-bottom: 1px solid var(--line); }
.tag-editor { width: 100%; border: 1px solid var(--line); border-radius: 7px; }
.tag-editor summary { font-size: .84rem; }
.tag-editor-body { padding: 9px; border-top: 1px solid var(--line); }
.catalog-control { display: grid; align-items: start; gap: 4px; justify-self: stretch; min-width: 0; color: var(--muted); font-size: .78rem; }
.catalog-control > :is(input, select), .catalog-inline-form input, .library-card-body > textarea { width: 100%; min-width: 0; box-sizing: border-box; }
.catalog-form-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); width: 100%; gap: 8px; }
.catalog-check, .color-controls label, .color-controls { display: flex; align-items: center; gap: 7px; color: var(--muted); }
.color-controls { flex-wrap: wrap; gap: 9px 15px; font-size: .79rem; }
.color-controls input { width: 33px; height: 25px; min-height: 0; padding: 2px; }
.library-danger { color: var(--danger); }
.catalog-error { display: flex; align-items: start; gap: 7px; margin: 0; color: var(--danger); }
@media (max-width: 360px) {
  .catalog-inline-form { grid-template-columns: 1fr; }
  .catalog-inline-form button { justify-self: start; }
}
</style>
