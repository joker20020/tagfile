<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { bridge } from './bridge'

interface Tag { title: string; color?: string; textcolor?: string; description?: string }
interface Group { uuid?: string; title: string; color?: string; children: Tag[] }
export interface Field { id?: string; name: string; type: string; options: string[]; archived?: boolean }
interface Catalog { mode: string; delimiter: string; prefix: string; groups: Group[]; fields: Field[];
  personalGroups: Group[]; locationGroups: Group[]; collectMax?: number }

const props = defineProps<{ workspaceId: string; directory: string; usedTags: string[] }>()
const emit = defineEmits<{
  query: [value: string]
  tag: [value: string]
  fields: [value: Field[]]
}>()
const catalog = ref<Catalog | null>(null)
const groupName = ref('')
const tagNames = ref('')
const editing = ref(false)
const smart = ref('today')
const smartValue = ref('')
const error = ref('')
const exported = ref('')
const field = ref<Field>({ name: '', type: 'text', options: [] })
const options = ref('')
const busy = ref(false)
const personal = ref(false)
const locationFormat = ref(false)
const groups = computed(() => (personal.value ? catalog.value?.personalGroups : catalog.value?.groups) ?? [])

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
      group.children.push({ title, color: '#dbe7fb', textcolor: '#202638', description: '' })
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

function selectField(definition: Field) {
  field.value = { ...definition }
  options.value = definition.options.join(', ')
}

function saveField() {
  return save('field', { ...field.value, options: options.value.split(/[,，]/).map(s => s.trim()).filter(Boolean) })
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

async function addSmart() {
  await evaluate(async () => {
    const result = await request<{ tag: string }>('catalog.smart', { kind: smart.value, value: smartValue.value })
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
      <summary>{{ group.title }}</summary>
      <div class="tag-list">
        <button v-for="item in group.children" :key="item.title" class="chip"
                :title="item.description || item.title" draggable="true"
                @dragstart="$event.dataTransfer?.setData('application/x-tagfile-tag', item.title)"
                @click="emit('query', JSON.stringify('+' + item.title))"
                @dblclick="emit('tag', item.title)">{{ item.title }}</button>
      </div>
      <button v-if="group.children.length" class="secondary" @click="searchAny(group)">匹配本组标签</button>
      <template v-if="editing">
        <input v-model="group.title" aria-label="标签组名称" @change="saveGroups">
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
      <form @submit.prevent="addSmart">
        <select v-model="smart" aria-label="智能标签类型">
          <option value="today">今天</option><option value="now">现在</option><option value="yesterday">昨天</option>
          <option value="tomorrow">明天</option><option value="month">本月</option><option value="year">今年</option>
          <option value="custom">指定日期或时间</option><option value="range">日期范围</option><option value="geo">地理坐标</option>
        </select>
        <input v-if="smart === 'custom'" v-model="smartValue" aria-label="指定日期或时间" placeholder="2026-12-12">
        <input v-if="smart === 'range'" v-model="smartValue" aria-label="日期范围" placeholder="2026-01/2026-12">
        <input v-if="smart === 'geo'" v-model="smartValue" aria-label="经纬度与格式" placeholder="31.2,121.5,PlusCode">
        <button :disabled="busy">应用到所选条目</button>
      </form>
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
      </details>
      <details><summary>自定义字段定义</summary>
        <button v-for="definition in catalog.fields" :key="definition.id" class="secondary"
                @click="selectField(definition)">{{ definition.name }}{{ definition.archived ? '（已归档）' : '' }}</button>
        <button class="secondary" @click="selectField({ name: '', type: 'text', options: [] })">新建字段</button>
        <form @submit.prevent="saveField">
          <input v-model="field.name" aria-label="字段名" placeholder="字段名" required>
          <select v-model="field.type" aria-label="字段类型">
            <option value="text">文本</option><option value="number">数字</option><option value="bool">布尔</option>
            <option value="date">日期</option><option value="enum">枚举</option><option value="multi">多选</option>
          </select>
          <input v-if="['enum', 'multi'].includes(field.type)" v-model="options" aria-label="字段选项" placeholder="逗号隔开选项">
          <label><input v-model="field.archived" type="checkbox">归档</label>
          <button :disabled="busy">保存字段</button>
        </form>
      </details>
    </template>
  </section>
</template>
