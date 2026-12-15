<script setup lang="ts">
import { Monitor, Moon, Refresh, Sunny } from '@element-plus/icons-vue'
import UpdatePanel from '../components/UpdatePanel.vue'
import ShortcutSettings from '../components/ShortcutSettings.vue'
import type { Bindings } from '../services/shortcuts'
import { trayEnabled, trayBusy, trayError, updateTrayPreference } from '../services/tray'
import { type ThemePreference } from '../types/preferences'

defineProps<{ theme: ThemePreference }>()
const shortcuts = defineModel<Bindings>('shortcuts', { required: true })
const emit = defineEmits<{ theme: [preference: ThemePreference] }>()

const themes = [
  { value: 'system', label: '跟随系统', icon: Monitor },
  { value: 'light', label: '浅色', icon: Sunny },
  { value: 'dark', label: '深色', icon: Moon },
] as const
</script>

<template>
  <section class="settings-page" aria-label="应用设置">
    <el-text tag="h1" size="large" class="settings-title">设置</el-text>
    <el-card shadow="never">
      <template #header><el-text tag="strong">外观</el-text></template>
      <div class="settings-row">
        <div>
          <el-text tag="strong">颜色主题</el-text>
          <el-text tag="p" type="info" size="small">应用到整个窗口，保存在此设备。</el-text>
        </div>
        <el-radio-group :model-value="theme" aria-label="颜色主题"
                        @change="emit('theme', $event as ThemePreference)">
          <el-radio-button v-for="item in themes" :key="item.value" :value="item.value">
            <el-icon class="theme-icon"><component :is="item.icon" /></el-icon>{{ item.label }}
          </el-radio-button>
        </el-radio-group>
      </div>
    </el-card>

    <el-card shadow="never">
      <template #header><el-text tag="strong">窗口行为</el-text></template>
      <div class="settings-row">
        <div>
          <el-text tag="strong">关闭窗口时收起到托盘</el-text>
          <el-text tag="p" type="info" size="small">启动时显示托盘图标。开启后，关闭窗口会在后台继续运行，右键托盘图标可退出。最小化始终保留在任务栏。</el-text>
        </div>
        <el-button v-if="trayError" :icon="Refresh" @click="updateTrayPreference()">重试</el-button>
        <el-switch v-else aria-label="关闭窗口时收起到托盘" :model-value="trayEnabled ?? false"
                   :loading="trayBusy" :disabled="trayBusy || trayEnabled === undefined"
                   @change="updateTrayPreference($event === true)" />
      </div>
      <el-alert v-if="trayError" type="error" :closable="false" :title="trayError" />
    </el-card>

    <UpdatePanel />
    <ShortcutSettings v-model="shortcuts" />
  </section>
</template>

<style scoped>
.settings-page { display: grid; gap: 14px; max-width: 820px; margin-inline: auto; }
.settings-title { font-size: 20px; font-weight: 650; margin: 0; }
.settings-row { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px; }
.settings-row p { margin: 4px 0 0; }
.settings-row + .el-alert { margin-top: 14px; }
.theme-icon { vertical-align: -2px; margin-right: 5px; }
</style>
