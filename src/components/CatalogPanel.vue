<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { CollapseModelValue, UploadFile, UploadInstance } from 'element-plus'
import { Check, CollectionTag, Delete, Download, Edit, Operation, Plus, RefreshRight, Search, Setting, Sort, Upload } from '@element-plus/icons-vue'
import { bridge } from '../services/bridge'
import { notify } from '../services/notify'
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
const activeTab = ref('groups')
const smart = ref('today')
const smartValue = ref('')
const loadFailed = ref(false)
const exported = ref('')
const busy = ref(false)
const personal = ref(false)
const locationFormat = ref(false)
const upload = ref<UploadInstance>()
const groups = computed(() => (personal.value ? catalog.value?.personalGroups : catalog.value?.groups) ?? [])
const directoryCatalog = ref<{ path: string; groups: Group[] }>()
const directoryGroups = computed(() => directoryCatalog.value?.path === props.directory ? directoryCatalog.value.groups : [])
const expandedGroups = ref<CollapseModelValue>([])
const defaultColor = ref('#dbe7fb')
const defaultTextColor = ref('#202638')
const dragOrder = ref(true)
const reorderType = 'application/x-tagfile-library-position'

function groupKey(group: Group, index: number) {
  return group.uuid ?? String(index)
}

watch(() => groups.value.map(groupKey), (next, previous = []) => {
  const open = Array.isArray(expandedGroups.value) ? expandedGroups.value : []
  expandedGroups.value = next.filter(key => !previous.includes(key) || open.includes(key))
}, { immediate: true })
watch(personal, () => { exported.value = '' })

async function request<T>(command: string, args: Record<string, unknown> = {}) {
  return bridge.invoke<T>(command, { scope: 'active', workspaceId: props.workspaceId, ...args })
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
  } finally { busy.value = false }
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

watch(() => [props.workspaceId, props.directory], () => refresh(), { immediate: true })

async function save(action: string, values: Record<string, unknown>) {
  await evaluate(async () => apply(await request<Catalog>('catalog.update', { action, values })),
    '无法保存标签库，请检查输入。', '标签库已保存')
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

async function importLibrary(file: UploadFile) {
  const rawFile = file.raw
  if (!rawFile) return
  await evaluate(async () => {
    const raw = JSON.parse(await rawFile.text())
    const incoming = Array.isArray(raw) ? raw : raw.tagGroups ?? raw.groups
    apply(await request<Catalog>('catalog.update', {
      action: personal.value ? 'personal' : 'groups', values: { groups: [...groups.value, ...incoming] },
    }))
  }, '无法导入标签库，请检查 JSON 格式。', '标签库已导入')
  upload.value?.clearFiles()
}

async function addSmart(kind = smart.value, value = smartValue.value) {
  await evaluate(async () => {
    const result = await request<{ tag: string }>('catalog.smart', { kind, value })
    emit('tag', result.tag)
  }, '无法生成智能标签，请检查输入。')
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
    <el-tabs v-model="activeTab" stretch class="catalog-tabs" aria-label="标签库功能">
      <el-tab-pane label="标签分组" name="groups">
        <div class="catalog-tab-content">
          <div class="catalog-toolbar">
            <el-radio-group v-model="personal" aria-label="标签库范围">
              <el-radio-button :value="false">工作空间</el-radio-button>
              <el-radio-button :value="true">个人标签</el-radio-button>
            </el-radio-group>
            <el-button :icon="editing ? Check : Setting" :type="editing ? 'primary' : 'default'"
                       :plain="editing" :aria-pressed="editing" @click="editing = !editing">
              {{ editing ? '完成编辑' : '管理分组' }}
            </el-button>
          </div>
          <el-button class="catalog-filter" text type="primary" :icon="Search" @click="emit('query', 'tag:untagged')">
            查看未标记文件
          </el-button>
          <el-card v-if="editing" shadow="never">
            <div class="library-card-body">
              <el-form class="catalog-inline-form" @submit.prevent="addGroup">
                <el-input v-model="groupName" aria-label="新标签组" placeholder="标签组名称" required />
                <el-button type="primary" native-type="submit" :icon="Plus" :disabled="busy || !groupName.trim()">创建组</el-button>
              </el-form>
              <el-space wrap>
                <el-button :icon="CollectionTag" @click="presets">添加预设标签组</el-button>
              </el-space>
            </div>
          </el-card>
          <el-empty v-if="!groups.length" class="catalog-empty" :image-size="40" description="此标签库暂无分组" />
          <el-collapse v-else v-model="expandedGroups" class="library-groups">
            <el-collapse-item v-for="(group, i) in groups" :key="groupKey(group, i)" :name="groupKey(group, i)">
              <template #title>
                <span class="catalog-summary" :draggable="editing && dragOrder" @dragstart="dragLibrary($event, i)"
                      @dragover.prevent @drop.stop.prevent="dropLibrary($event, i)">
                  <el-icon><component :is="editing && dragOrder ? Operation : CollectionTag" /></el-icon>
                  <span>{{ group.title }}</span><el-tag type="info" effect="plain">{{ group.children.length }}</el-tag>
                </span>
              </template>
              <div class="library-card-body">
                <el-space v-if="group.children.length" class="catalog-tags" wrap>
                  <el-button v-for="(item, index) in group.children" :key="item.title" class="catalog-tag" round
                             :title="[item.description || item.title, '双击应用到所选条目'].join('\n')" draggable="true"
                             :color="item.color || group.color || defaultColor"
                             :style="{ color: item.textcolor || group.textcolor || defaultTextColor }"
                             aria-keyshortcuts="Shift+Enter"
                             @dragstart="dragLibrary($event, i, index)" @dragover.prevent @drop.stop.prevent="dropLibrary($event, i, index)"
                             @keydown.shift.enter.prevent="emit('tag', item.title)"
                             @click="emit('query', JSON.stringify('+' + item.title))" @dblclick="emit('tag', item.title)">
                    {{ item.title }}
                  </el-button>
                </el-space>
                <el-text v-else type="info" size="small">此分组没有标签</el-text>
                <el-button v-if="group.children.length" text type="primary" :icon="Search" @click="searchAny(group)">匹配本组标签</el-button>

                <div v-if="editing" class="group-editor">
                  <el-form label-position="top" class="catalog-form">
                    <el-form-item label="分组名称">
                      <el-input v-model="group.title" aria-label="标签组名称" @change="saveGroups" />
                    </el-form-item>
                    <el-space wrap>
                      <el-form-item label="组默认背景">
                        <el-color-picker :model-value="group.color || defaultColor" aria-label="组默认背景"
                                         @change="(color: string | null) => { if (color) { group.color = color; saveGroups() } }" />
                      </el-form-item>
                      <el-form-item label="组默认文字">
                        <el-color-picker :model-value="group.textcolor || defaultTextColor" aria-label="组默认文字"
                                         @change="(color: string | null) => { if (color) { group.textcolor = color; saveGroups() } }" />
                      </el-form-item>
                    </el-space>
                  </el-form>
                  <el-space wrap>
                    <el-button :disabled="i === 0" @click="move(groups, i, -1)">上移</el-button>
                    <el-button :disabled="i === groups.length - 1" @click="move(groups, i, 1)">下移</el-button>
                    <el-button type="danger" plain :icon="Delete" @click="groups.splice(i, 1); saveGroups()">删除组</el-button>
                  </el-space>
                  <el-collapse v-if="group.children.length" class="tag-editors">
                    <el-collapse-item v-for="(item, position) in group.children" :key="position" :name="position">
                      <template #title><span class="catalog-summary"><el-icon><Edit /></el-icon>{{ item.title }}</span></template>
                      <div class="library-card-body">
                        <el-form label-position="top" class="catalog-form">
                          <el-form-item label="标签名称"><el-input v-model="item.title" aria-label="标签名称" @change="saveGroups" /></el-form-item>
                          <el-form-item label="说明"><el-input v-model="item.description" aria-label="标签说明" @change="saveGroups" /></el-form-item>
                          <el-space wrap>
                            <el-form-item label="背景">
                              <el-color-picker :model-value="item.color || group.color || defaultColor" aria-label="标签背景"
                                               @change="(color: string | null) => { if (color) { item.color = color; saveGroups() } }" />
                            </el-form-item>
                            <el-form-item label="文字">
                              <el-color-picker :model-value="item.textcolor || group.textcolor || defaultTextColor" aria-label="标签文字"
                                               @change="(color: string | null) => { if (color) { item.textcolor = color; saveGroups() } }" />
                            </el-form-item>
                          </el-space>
                        </el-form>
                        <el-space wrap>
                          <el-button :disabled="position === 0" @click="move(group.children, position, -1)">上移</el-button>
                          <el-button :disabled="position === group.children.length - 1" @click="move(group.children, position, 1)">下移</el-button>
                          <el-button type="danger" plain @click="group.children.splice(position, 1); saveGroups()">移除</el-button>
                        </el-space>
                      </div>
                    </el-collapse-item>
                  </el-collapse>
                  <el-form class="catalog-inline-form" @submit.prevent="addTags(group)">
                    <el-input v-model="tagNames" placeholder="逗号隔开多个标签" aria-label="添加标签" />
                    <el-button type="primary" native-type="submit" :icon="Plus" :disabled="busy || !tagNames.trim()">添加标签</el-button>
                  </el-form>
                  <el-space wrap>
                    <el-button :disabled="!usedTags.length" @click="addTags(group, usedTags)">收集当前结果标签</el-button>
                    <el-button :icon="Sort" @click="group.children.sort((a, b) => a.title.localeCompare(b.title)); saveGroups()">按名称排序</el-button>
                  </el-space>
                </div>
              </div>
            </el-collapse-item>
          </el-collapse>
        </div>
      </el-tab-pane>

      <el-tab-pane label="目录标签" name="directory" lazy>
        <div class="catalog-tab-content">
          <el-card shadow="never">
            <div class="library-card-body">
              <el-text class="catalog-directory" truncated :title="directory || '工作空间根目录'">
                {{ directory || '工作空间根目录' }}
              </el-text>
              <el-text type="info" size="small">
                从当前目录的 TagSpaces 标签组文件 <code>.ts/tsl.json</code> 读取。单击标签可筛选文件。
              </el-text>
              <el-button :icon="RefreshRight" :loading="busy" @click="refresh(true)">刷新当前目录标签</el-button>
            </div>
          </el-card>
          <el-empty v-if="!busy && !directoryGroups.length" class="catalog-empty" :image-size="40"
                    description="当前目录没有可用的 TagSpaces 标签组" />
          <el-card v-for="(group, index) in directoryGroups" :key="groupKey(group, index)" shadow="never">
            <div class="location-group">
              <strong>{{ group.title }}</strong>
              <el-space class="catalog-tags" wrap>
                <el-button v-for="item in group.children" :key="item.title" class="catalog-tag" type="primary" plain round
                           @click="emit('query', JSON.stringify('+' + item.title))">{{ item.title }}</el-button>
              </el-space>
            </div>
          </el-card>
        </div>
      </el-tab-pane>

      <el-tab-pane label="智能标签" name="smart" lazy>
        <div class="catalog-tab-content">
          <el-form label-position="top" class="catalog-form" @submit.prevent="addSmart()">
            <el-form-item label="标签类型">
              <el-select v-model="smart" aria-label="智能标签类型">
                <el-option label="今天" value="today" /><el-option label="现在" value="now" />
                <el-option label="昨天" value="yesterday" /><el-option label="明天" value="tomorrow" />
                <el-option label="本月" value="month" /><el-option label="今年" value="year" />
                <el-option label="指定日期或时间" value="custom" /><el-option label="日期范围" value="range" />
                <el-option label="地理坐标" value="geo" />
              </el-select>
            </el-form-item>
            <el-form-item v-if="smart === 'custom'" label="指定日期或时间">
              <el-input v-model="smartValue" aria-label="指定日期或时间" placeholder="2026-12-12" />
            </el-form-item>
            <el-form-item v-if="smart === 'range'" label="日期范围">
              <el-input v-model="smartValue" aria-label="日期范围" placeholder="2026-01/2026-12" />
            </el-form-item>
            <el-button v-if="smart !== 'geo'" type="primary" native-type="submit" :icon="Check" :disabled="busy">应用到所选条目</el-button>
          </el-form>
          <GeoPicker v-if="smart === 'geo'" :disabled="busy" @select="value => addSmart('geo', value)" />
        </div>
      </el-tab-pane>

      <el-tab-pane label="字段与设置" name="settings" lazy>
        <div class="catalog-tab-content">
          <FieldEditor :workspace-id="workspaceId" :fields="catalog.fields" @saved="refresh(); emit('changed')" />
          <el-collapse>
            <el-collapse-item name="preferences">
              <template #title><span class="catalog-summary"><el-icon><Setting /></el-icon>标签存储与偏好</span></template>
              <div class="library-card-body">
                <el-form label-position="top" class="catalog-form"
                         @submit.prevent="save('settings', { mode: catalog.mode, prefix: catalog.prefix, delimiter: catalog.delimiter, directory: locationFormat ? directory : '' })">
                  <el-form-item label="存储格式">
                    <el-select v-model="catalog.mode" aria-label="存储格式">
                      <el-option label="Tagfile" value="native" /><el-option label="伴随文件" value="sidecar" />
                      <el-option label="文件名" value="filename" />
                    </el-select>
                  </el-form-item>
                  <div class="catalog-form-grid">
                    <el-form-item label="容器前缀"><el-input v-model="catalog.prefix" aria-label="标签容器前缀" /></el-form-item>
                    <el-form-item label="分隔符"><el-input v-model="catalog.delimiter" maxlength="1" aria-label="标签分隔符" /></el-form-item>
                  </div>
                  <el-form-item v-if="directory">
                    <el-checkbox v-model="locationFormat">仅为当前目录设置格式</el-checkbox>
                  </el-form-item>
                  <el-button type="primary" native-type="submit">保存格式</el-button>
                </el-form>
                <el-form label-position="top" class="catalog-form">
                  <el-form-item label="自动收集上限">
                    <el-input-number v-model="catalog.collectMax" :min="0" :max="1000" :precision="0"
                                     @change="(maximum: number | undefined) => { if (maximum !== undefined) save('collect', { maximum }) }" />
                  </el-form-item>
                  <el-form-item><el-checkbox v-model="dragOrder" @change="savePreferences">启用拖动排序</el-checkbox></el-form-item>
                  <el-space wrap>
                    <el-form-item label="默认背景">
                      <el-color-picker :model-value="defaultColor" aria-label="默认背景"
                                       @change="(color: string | null) => { if (color) { defaultColor = color; savePreferences() } }" />
                    </el-form-item>
                    <el-form-item label="默认文字">
                      <el-color-picker :model-value="defaultTextColor" aria-label="默认文字"
                                       @change="(color: string | null) => { if (color) { defaultTextColor = color; savePreferences() } }" />
                    </el-form-item>
                  </el-space>
                </el-form>
              </div>
            </el-collapse-item>
            <el-collapse-item name="import-export">
              <template #title><span class="catalog-summary"><el-icon><Upload /></el-icon>导入与导出</span></template>
              <div class="library-card-body">
                <el-radio-group v-model="personal" aria-label="导入和导出的标签库">
                  <el-radio-button :value="false">工作空间</el-radio-button>
                  <el-radio-button :value="true">个人标签</el-radio-button>
                </el-radio-group>
                <el-space wrap>
                  <el-upload ref="upload" accept=".json,application/json" :auto-upload="false" :show-file-list="false"
                             :disabled="busy" :on-change="importLibrary">
                    <el-button :icon="Upload" :disabled="busy">导入标签库</el-button>
                  </el-upload>
                  <el-button :icon="Download"
                             @click="exported = JSON.stringify({ appName: 'Tagfile', appVersion: '0.3.1', settingsVersion: 3, tagGroups: groups }, null, 2)">
                    导出标签库 JSON
                  </el-button>
                </el-space>
                <el-input v-if="exported" type="textarea" :model-value="exported" :rows="6" readonly aria-label="标签库 JSON" />
              </div>
            </el-collapse-item>
          </el-collapse>
        </div>
      </el-tab-pane>
    </el-tabs>
  </section>
  <el-empty v-else-if="loadFailed" class="catalog-empty" description="无法读取标签库" :image-size="40">
    <el-button @click="refresh(true)">重试</el-button>
  </el-empty>
  <el-skeleton v-else :rows="3" role="status" aria-label="正在读取标签库" />
</template>

<style scoped>
.catalog { --el-card-padding: 12px; min-width: 0; }
.catalog-tab-content { display: grid; gap: 10px; min-width: 0; }
.catalog-tabs :deep(.el-tabs__header) { --el-tabs-header-height: 37px; margin-block-end: 12px; }
.catalog-tabs :deep(.el-tabs__item) { padding-inline: 8px; font-size: .86rem; }
.catalog-tabs :deep(.el-tabs__item.is-active) { font-weight: 650; }
.catalog-filter { justify-self: start; }
.catalog-directory { min-width: 0; font-weight: 650; }
.catalog :deep(.el-collapse) { --el-collapse-header-height: 38px; }
.catalog :deep(.el-collapse-item__content) { padding-block-end: 10px; }
.catalog-empty { --el-empty-padding: 10px 0; --el-empty-description-margin-top: 5px; --el-empty-bottom-margin-top: 8px; }
.catalog-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.catalog-summary { display: flex; flex: 1; align-items: center; gap: 8px; min-width: 0; overflow-wrap: anywhere; text-align: start; }
.catalog-summary > .el-icon { color: var(--el-color-primary); }
.catalog-summary[draggable="true"] { cursor: grab; }
.library-card-body, .group-editor, .location-group { display: grid; align-content: start; gap: 8px; min-width: 0; }
.library-card-body > .el-button { justify-self: start; }
.catalog-tags :deep(.el-space__item) { min-inline-size: 0; max-inline-size: 100%; }
.catalog-tag { max-inline-size: 100%; overflow: hidden; }
.catalog-tag :deep(span) { overflow: hidden; text-overflow: ellipsis; }
.group-editor { padding-block-start: 10px; border-top: 1px solid var(--el-border-color-lighter); }
.tag-editors { margin-block: 2px; }
.catalog-inline-form, .catalog-form-grid { display: grid; gap: 8px; min-width: 0; }
.catalog-inline-form { display: flex; flex-wrap: wrap; align-items: end; }
.catalog-inline-form > .el-input { flex: 1 1 140px; min-width: 0; }
.catalog-inline-form > .el-button { flex: 0 0 auto; }
.catalog-form-grid { grid-template-columns: repeat(auto-fit, minmax(min(100%, 120px), 1fr)); }
.catalog-form { margin: 0; }
.catalog-form :deep(.el-form-item) { margin-block-end: 8px; }
</style>
