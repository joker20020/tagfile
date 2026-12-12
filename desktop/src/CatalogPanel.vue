<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { bridge } from './bridge'
import FieldEditor, { type Field } from './FieldEditor.vue'
import GeoPicker from './GeoPicker.vue'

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
  <section v-if="catalog" class="catalog" aria-label="标签库">
    <div class="section-title"><h2>标签库</h2><button class="secondary" @click="editing = !editing">{{ editing ? '完成编辑' : '管理' }}</button></div>
    <p v-if="error" role="alert">{{ error }}</p>
    <label><input v-model="personal" type="checkbox">查看个人标签库</label>
    <button class="secondary" @click="emit('query', 'tag:untagged')">未标记</button>
    <details v-for="(group, i) in groups" :key="group.uuid ?? i" open>
      <summary :draggable="editing && dragOrder" @dragstart="dragLibrary($event, i)"
               @dragover.prevent @drop.stop.prevent="dropLibrary($event, i)">{{ group.title }}</summary>
      <div class="tag-list">
        <button v-for="(item, index) in group.children" :key="item.title" class="chip"
                :title="item.description || item.title" draggable="true"
                :style="{ backgroundColor: item.color || group.color || defaultColor, color: item.textcolor || group.textcolor || defaultTextColor }"
                @dragstart="dragLibrary($event, i, index)" @dragover.prevent @drop.stop.prevent="dropLibrary($event, i, index)"
                @click="emit('query', JSON.stringify('+' + item.title))"
                @dblclick="emit('tag', item.title)">{{ item.title }}</button>
      </div>
      <button v-if="group.children.length" class="secondary" @click="searchAny(group)">匹配本组标签</button>
      <template v-if="editing">
        <input v-model="group.title" aria-label="标签组名称" @change="saveGroups">
        <label>组默认背景 <input type="color" :value="group.color || defaultColor"
                            @change="group.color = ($event.target as HTMLInputElement).value; saveGroups()"></label>
        <label>组默认文字 <input type="color" :value="group.textcolor || defaultTextColor"
                            @change="group.textcolor = ($event.target as HTMLInputElement).value; saveGroups()"></label>
        <div class="inline-controls">
          <button :disabled="i === 0" @click="move(groups, i, -1)">上移</button>
          <button :disabled="i === groups.length - 1" @click="move(groups, i, 1)">下移</button>
          <button @click="groups.splice(i, 1); saveGroups()">删除组</button>
        </div>
        <details v-for="(item, position) in group.children" :key="position">
          <summary>{{ item.title }}的属性</summary>
          <input v-model="item.title" aria-label="标签名称" @change="saveGroups">
          <input v-model="item.description" aria-label="标签说明" placeholder="说明" @change="saveGroups">
          <label>背景<input v-model="item.color" type="color" @change="saveGroups"></label>
          <label>文字<input v-model="item.textcolor" type="color" @change="saveGroups"></label>
          <div class="inline-controls">
            <button @click="move(group.children, position, -1)">上移</button>
            <button @click="move(group.children, position, 1)">下移</button>
            <button @click="group.children.splice(position, 1); saveGroups()">移除</button>
          </div>
        </details>
        <form @submit.prevent="addTags(group)"><input v-model="tagNames" placeholder="逗号隔开多个标签" aria-label="添加标签">
          <button :disabled="busy">添加标签</button>
        </form>
        <button @click="addTags(group, usedTags)">收集当前结果标签</button>
        <button @click="group.children.sort((a, b) => a.title.localeCompare(b.title)); saveGroups()">按名称排序</button>
      </template>
    </details>
    <details v-if="catalog.locationGroups?.length"><summary>当前位置标签组</summary>
      <div v-for="group in catalog.locationGroups" :key="group.uuid"><strong>{{ group.title }}</strong>
        <div class="tag-list"><button v-for="item in group.children" :key="item.title" class="chip"
                           @click="emit('query', JSON.stringify('+' + item.title))">{{ item.title }}</button></div>
      </div>
    </details>

    <details><summary>智能标签</summary>
      <form @submit.prevent="addSmart()">
        <select v-model="smart" aria-label="智能标签类型">
          <option value="today">今天</option><option value="now">现在</option><option value="yesterday">昨天</option>
          <option value="tomorrow">明天</option><option value="month">本月</option><option value="year">今年</option>
          <option value="custom">指定日期或时间</option><option value="range">日期范围</option><option value="geo">地理坐标</option>
        </select>
        <input v-if="smart === 'custom'" v-model="smartValue" aria-label="指定日期或时间" placeholder="2026-12-12">
        <input v-if="smart === 'range'" v-model="smartValue" aria-label="日期范围" placeholder="2026-01/2026-12">
        <button v-if="smart !== 'geo'" :disabled="busy">应用到所选条目</button>
      </form>
      <GeoPicker v-if="smart === 'geo'" :disabled="busy" @select="value => addSmart('geo', value)" />
    </details>

    <template v-if="editing">
      <button class="secondary" @click="presets">添加预设标签组</button>
      <button class="secondary" @click="refresh">重载位置标签</button>
      <form @submit.prevent="addGroup"><input v-model="groupName" aria-label="新标签组" placeholder="新标签组" required><button>创建组</button></form>
      <label>导入标签库 <input type="file" accept=".json,application/json" @change="importLibrary"></label>
      <button @click="exported = JSON.stringify({ appName: 'Tagfile', appVersion: '0.2.0', settingsVersion: 3, tagGroups: groups }, null, 2)">导出标签库 JSON</button>
      <textarea v-if="exported" :value="exported" readonly aria-label="标签库 JSON"></textarea>
      <details><summary>标签存储格式</summary>
        <form @submit.prevent="save('settings', { mode: catalog.mode, prefix: catalog.prefix, delimiter: catalog.delimiter, directory: locationFormat ? directory : '' })">
          <select v-model="catalog.mode" aria-label="存储格式"><option value="native">Tagfile</option><option value="sidecar">伴随文件</option><option value="filename">文件名</option></select>
          <input v-model="catalog.prefix" placeholder="标签容器前缀" aria-label="标签容器前缀">
          <input v-model="catalog.delimiter" maxlength="1" aria-label="标签分隔符">
          <label v-if="directory"><input v-model="locationFormat" type="checkbox">仅为当前目录设置格式</label>
          <button>保存格式</button>
        </form>
        <label>自动收集上限 <input v-model.number="catalog.collectMax" type="number" min="0" max="1000" @change="save('collect', { maximum: catalog.collectMax })"></label>
        <label><input v-model="dragOrder" type="checkbox" @change="savePreferences">启用拖动排序</label>
        <label>默认背景 <input v-model="defaultColor" type="color" @change="savePreferences"></label>
        <label>默认文字 <input v-model="defaultTextColor" type="color" @change="savePreferences"></label>
      </details>
      <FieldEditor :workspace-id="workspaceId" :fields="catalog.fields" @saved="refresh(); emit('changed')" />
    </template>
  </section>
</template>
