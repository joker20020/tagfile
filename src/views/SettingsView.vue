<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { Download, Monitor, Moon, Refresh, Sunny } from '@element-plus/icons-vue'
import { ElMessageBox } from 'element-plus'
import { bridge } from '../services/bridge'
import { type ThemePreference } from '../types/preferences'

defineProps<{ theme: ThemePreference }>()
const emit = defineEmits<{ theme: [preference: ThemePreference] }>()

interface UpdateStatus { state: string; version: string; notes: string; error: string }
interface TraySettings { enabled: boolean; restartRequired: boolean }
type UpdateAction = 'check' | 'download' | 'install'
const channel = 'stable'
const status = ref<UpdateStatus>({ state: 'idle', version: '', notes: '', error: '' })
const connection = ref<'loading' | 'available' | 'unconfigured' | 'error'>('loading')
const action = ref<UpdateAction | null>(null)
const requestError = ref('')
const traySettings = ref<TraySettings | null>(null)
const trayBusy = ref(false)
const trayError = ref('')
const stateLabels: Record<string, string> = {
  idle: '等待检查', checking: '正在检查', available: '有可用更新', downloading: '正在下载',
  ready: '可以安装', up_to_date: '已是最新版本', installing: '正在启动安装', error: '更新失败', busy: '更新服务正忙',
}
const themes = [
  { value: 'system', label: '跟随系统', icon: Monitor },
  { value: 'light', label: '浅色', icon: Sunny },
  { value: 'dark', label: '深色', icon: Moon },
] as const

let disposed = false
let unsubscribe: (() => Promise<void>) | undefined
let updateRevision = 0

async function loadTraySettings() {
  trayBusy.value = true
  trayError.value = ''
  try {
    traySettings.value = await bridge.invoke<TraySettings>('settings.tray.get', { scope: 'device' })
  } catch {
    trayError.value = '读取系统托盘设置失败。'
  } finally {
    trayBusy.value = false
  }
}

async function setTrayEnabled(enabled: boolean) {
  if (trayBusy.value || !traySettings.value) return
  trayBusy.value = true
  trayError.value = ''
  try {
    traySettings.value = await bridge.invoke<TraySettings>('settings.tray.set', { scope: 'device', enabled })
  } catch {
    trayError.value = '保存系统托盘设置失败，请重试。'
  } finally {
    trayBusy.value = false
  }
}

async function connectUpdater() {
  connection.value = 'loading'
  requestError.value = ''
  const revision = updateRevision
  try {
    const initial = await bridge.invoke<UpdateStatus>('updater.status', { channel })
    if (disposed) return
    if (revision === updateRevision) status.value = initial
    connection.value = 'available'
  } catch (error) {
    if (disposed) return
    const code = error instanceof Error ? error.message : ''
    connection.value = ['INVALID_ARGUMENT', 'PERMISSION_DENIED', 'NOT_FOUND', 'ISOLATION_DENIED'].includes(code)
      ? 'unconfigured' : 'error'
  }
}

async function runUpdate(command: UpdateAction) {
  if (action.value || connection.value !== 'available') return
  const version = status.value.version
  action.value = command
  requestError.value = ''
  try {
    if (command === 'install') {
      try {
        await ElMessageBox.confirm(`安装 Tagfile ${version} 时应用会退出。请先完成正在进行的操作。`, '安装更新',
          { type: 'warning', confirmButtonText: '安装', cancelButtonText: '取消' })
      } catch { return }
    }
    const payload = command === 'install' ? { channel, version } : { channel }
    status.value = await bridge.invoke<UpdateStatus>(`updater.${command}`, payload,
      { timeoutMs: command === 'download' ? 1_210_000 : 30_000 })
  } catch {
    requestError.value = { check: '检查更新失败，请稍后重试。', download: '下载更新失败，请稍后重试。',
      install: '安装程序未能启动，请重新检查更新。' }[command]
  } finally { action.value = null }
}

onMounted(async () => {
  void loadTraySettings()
  const initialStatus = connectUpdater()
  try {
    const stop = await bridge.listen('updater.changed', { channel }, payload => {
      if (disposed) return
      updateRevision++
      status.value = payload as UpdateStatus
    })
    if (disposed) await stop()
    else unsubscribe = stop
  } catch { /* Commands still return status if event subscriptions are unavailable. */ }
  await initialStatus
})
onUnmounted(() => {
  disposed = true
  void unsubscribe?.().catch(() => {})
})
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
          <el-text tag="strong">最小化到系统托盘</el-text>
          <el-text tag="p" type="info" size="small">最小化后可从系统托盘恢复 Tagfile。更改在重启后生效。</el-text>
        </div>
        <el-button v-if="!traySettings && trayError" :icon="Refresh" @click="loadTraySettings">重试</el-button>
        <el-switch v-else aria-label="最小化到系统托盘" :model-value="traySettings?.enabled ?? false"
                   :loading="trayBusy" :disabled="trayBusy || !traySettings"
                   @change="setTrayEnabled($event === true)" />
      </div>
      <el-alert v-if="trayError" type="error" :closable="false" :title="trayError" />
      <el-alert v-else-if="traySettings?.restartRequired" type="info" :closable="false"
                title="设置已保存，重启 Tagfile 后生效。" />
    </el-card>

    <el-card shadow="never">
      <template #header><el-text tag="strong">应用更新</el-text></template>
      <div class="settings-row">
        <div>
          <el-text tag="strong">稳定版本</el-text>
          <el-text tag="p" type="info" size="small">通过 GitHub Releases 获取已签名的更新。</el-text>
        </div>
        <el-tag v-if="connection === 'available'" :type="status.state === 'error' ? 'danger' : status.state === 'up_to_date' ? 'success' : 'info'"
                aria-live="polite">{{ stateLabels[status.state] || '更新状态未知' }}{{ status.version ? ' · ' + status.version : '' }}</el-tag>
        <el-tag v-else type="info" aria-live="polite">
          {{ connection === 'loading' ? '正在连接更新组件' : connection === 'unconfigured' ? '未配置发行更新' : '更新组件连接失败' }}
        </el-tag>
      </div>
      <el-alert v-if="connection === 'unconfigured'" type="info" :closable="false"
                title="当前版本没有配置自动更新。可在 GitHub Releases 查看发布记录。" />
      <el-alert v-else-if="requestError || status.error" type="error" :closable="false" :title="requestError || status.error" />
      <el-alert v-else-if="status.state === 'busy'" type="info" :closable="false" title="更新服务正在运行任务，请稍候再检查。" />
      <pre v-if="status.notes" class="release-notes" aria-label="发行说明">{{ status.notes }}</pre>
      <div class="update-actions">
        <el-button :icon="Refresh" :loading="action === 'check'"
                   :disabled="!!action || (connection !== 'available' && connection !== 'error') ||
                     ['checking', 'downloading', 'installing'].includes(status.state)"
                   @click="connection === 'error' ? connectUpdater() : runUpdate('check')">
          {{ connection === 'error' ? '重新连接' : '检查更新' }}
        </el-button>
        <el-button v-if="['available', 'downloading'].includes(status.state)" type="primary" :icon="Download"
                   :loading="action === 'download' || status.state === 'downloading'" :disabled="!!action || status.state !== 'available'"
                   @click="runUpdate('download')">下载更新</el-button>
        <el-button v-if="['ready', 'installing'].includes(status.state)" type="primary" :loading="action === 'install'"
                   :disabled="!!action || status.state !== 'ready'" @click="runUpdate('install')">安装更新</el-button>
      </div>
    </el-card>
  </section>
</template>

<style scoped>
.settings-page { display: grid; gap: 14px; max-width: 820px; margin-inline: auto; }
.settings-title { font-size: 20px; font-weight: 650; margin: 0; }
.settings-row { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px; }
.settings-row p { margin: 4px 0 0; }
.settings-row + .el-alert, .update-actions, .release-notes { margin-top: 14px; }
.theme-icon { vertical-align: -2px; margin-right: 5px; }
.update-actions { display: flex; flex-wrap: wrap; gap: 8px; }
.update-actions .el-button + .el-button { margin: 0; }
.release-notes {
  max-height: 200px; overflow: auto; padding: 10px 12px; white-space: pre-wrap; overflow-wrap: anywhere;
  background: var(--el-fill-color-light); border-radius: var(--el-border-radius-base);
  font: inherit; line-height: 1.45;
}
</style>
