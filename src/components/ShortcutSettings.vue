<script setup lang="ts">
import { ref } from 'vue'
import { ElMessageBox } from 'element-plus'
import { combination, commands, conflict, defaults, labels, valid, type Bindings, type Shortcut } from '../services/shortcuts'
import { notify } from '../services/notify'

const bindings = defineModel<Bindings>({ required: true })
const recording = ref<Shortcut>()
const groups = [
  { title: '全局', ids: commands.slice(0, 4) },
  { title: '文件浏览', ids: commands.slice(4, 9) },
  { title: '文件操作', ids: commands.slice(9) },
]

function assign(id: Shortcut, value: string) {
  const other = conflict(bindings.value, id, value)
  if (other) return notify('warning', value + ' 已用于「' + labels[other] + '」，请先解除绑定。')
  bindings.value = { ...bindings.value, [id]: value }
  recording.value = undefined
}

function record(event: KeyboardEvent, id: Shortcut) {
  if (recording.value !== id || event.key === 'Tab') return
  event.preventDefault()
  event.stopPropagation()
  if (event.repeat) return
  if (event.key === 'Escape') { recording.value = undefined; return }
  const value = combination(event)
  if (!value) return
  if (!valid(value)) return notify('warning', '请选择功能键或 Ctrl、Alt 与字母、数字等组成的快捷键。')
  assign(id, value)
}

async function reset() {
  try {
    await ElMessageBox.confirm('所有自定义快捷键将恢复为默认值。', '恢复快捷键', { confirmButtonText: '恢复', cancelButtonText: '取消' })
    bindings.value = { ...defaults }
  } catch { /* cancelled */ }
}
</script>

<template>
  <el-card shadow="never" class="shortcuts">
    <template #header>
      <div class="shortcut-row">
        <el-text tag="strong">快捷键</el-text>
        <el-button text type="primary" @click="reset">全部恢复默认</el-button>
      </div>
    </template>
    <el-text size="small" type="info">点击按键后输入新组合，Esc 取消。更改立即生效并保存在此设备。</el-text>
    <el-collapse accordion>
      <el-collapse-item v-for="group in groups" :key="group.title" :title="group.title" :name="group.title">
        <div v-for="id in group.ids" :key="id" class="shortcut-row">
          <el-text>{{ labels[id] }}</el-text>
          <el-button :data-shortcut="id" :aria-label="'修改快捷键 ' + labels[id]"
                     :type="recording === id ? 'primary' : 'default'" plain
                     @click="recording = id; ($event.currentTarget as HTMLElement).focus()"
                     @blur="recording = undefined" @keydown="record($event, id)">
            {{ recording === id ? '请按新组合…' : bindings[id] || '未设置' }}
          </el-button>
          <el-button link :disabled="!bindings[id]" @click="assign(id, '')">清除</el-button>
          <el-button link type="primary" :disabled="bindings[id] === defaults[id]" @click="assign(id, defaults[id])">恢复</el-button>
        </div>
      </el-collapse-item>
    </el-collapse>
  </el-card>
</template>

<style scoped>
.shortcut-row { display: flex; align-items: center; gap: 12px; padding-block: 4px; flex-wrap: wrap; }
.shortcut-row .el-text { flex: 1; }
.shortcut-row .el-button { margin: 0; }
.shortcut-row [data-shortcut] { min-width: 136px; }
.el-collapse { margin-top: 10px; }
</style>
