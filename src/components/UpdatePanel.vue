<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { Download, Link, Refresh } from '@element-plus/icons-vue'
import { ElMessageBox } from 'element-plus'
import { getVersion } from '@serpens-app/api/app'
import { invoke, isSerpens } from '@serpens-app/api/core'
import { updater, type UpdateResult } from '@serpens-app/plugin-updater'
import { version as buildVersion } from '../../package.json'
import { notify } from '../services/notify'

type Action = 'check' | 'download' | 'install'
interface Progress { version: string; downloaded: number; total: number }
const channel = 'stable'
const repository = 'https://github.com/joker20020/tagfile'
const currentVersion = ref(buildVersion)
const connection = ref<'loading' | 'available' | 'unconfigured' | 'error'>('loading')
const status = ref<UpdateResult>({ state: 'idle', version: '', notes: '', error: '' })
const action = ref<Action | null>(null)
const requestError = ref('')
const retry = ref(0)
const notesHtml = ref('')
const progress = ref<Progress>()
const labels: Record<string, string> = {
  idle: '等待检查', checking: '正在检查', available: '有可用更新', downloading: '正在下载',
  ready: '可以安装', up_to_date: '已是最新版本', installing: '正在启动安装', error: '更新失败',
  busy: '更新服务正忙', disabled: '由系统管理',
}
const errors: Record<string, string> = {
  feed_unavailable: '无法获取或验证更新清单，请检查 GitHub 连接后重试。',
  download_failed: '下载中断或写入失败。请检查网络和磁盘空间，重试将重新下载。',
  invalid_download: '安装包大小或校验值不匹配，已停止安装。请重新检查更新。',
  install_unavailable: '无法启动安装程序，请检查安装权限或前往发布页手动更新。',
  no_update: '暂无可下载的版本，请重新检查更新。',
  update_not_ready: '安装包尚未就绪，请重新检查更新。',
}
const message = computed(() => requestError.value || (status.value.error &&
  (errors[status.value.error] || '更新失败，请重新检查更新。')))
const downloading = computed(() => action.value === 'download' || status.value.state === 'downloading')
const retrying = computed(() => !!retry.value || (action.value === 'check' && status.value.error === 'feed_unavailable')
  || (action.value === 'download' && status.value.error === 'download_failed'))
const busy = computed(() => !!action.value || ['checking', 'downloading', 'installing'].includes(status.value.state))
const canRetryDownload = computed(() => status.value.error === 'download_failed' && !!status.value.version)
const percentage = computed(() => progress.value
  ? Math.min(99, Math.floor(100 * progress.value.downloaded / progress.value.total)) : 0)
const mib = (bytes: number) => (bytes / 1048576).toFixed(1)
let disposed = false
let unsubscribe: (() => Promise<void>) | undefined
let revision = 0

function openPage(event: MouseEvent, page: 'repository' | 'releases') {
  if (!isSerpens()) return
  event.preventDefault()
  const failed = () => notify('error', '无法打开系统浏览器，请复制链接访问。')
  void invoke<boolean>('settings.updates.open', { page }).then(ok => { if (!ok) failed() }, failed)
}

watch(() => status.value.notes, async (notes, _, onCleanup) => {
  notesHtml.value = ''
  if (!notes) return
  let stale = false
  onCleanup(() => { stale = true })
  try {
    const result = await invoke<{ html: string; truncated: boolean }>('settings.updates.notes', { scope: 'notes', notes })
    if (!stale && !result.truncated) notesHtml.value = result.html
  } catch { /* Fall back to escaped plain text. */ }
})

function applyStatus(next: UpdateResult) {
  if (disposed) return
  revision++
  status.value = next
}

async function connect() {
  connection.value = 'loading'
  requestError.value = ''
  const before = revision
  try {
    const initial = await updater.status(channel)
    if (disposed) return
    if (before === revision) applyStatus(initial)
    connection.value = 'available'
  } catch (error) {
    const code = error instanceof Error ? error.message : ''
    connection.value = ['INVALID_ARGUMENT', 'PERMISSION_DENIED', 'NOT_FOUND', 'ISOLATION_DENIED'].includes(code)
      ? 'unconfigured' : 'error'
  }
}

// Recover status after navigation or a missed event. Never guess the number of bytes.
watch([() => status.value.state, () => status.value.version, downloading], ([state, version, active], _, onCleanup) => {
  progress.value = undefined
  if (!active && !['checking', 'busy'].includes(state)) return
  let stopped = false
  let timer: number | undefined
  onCleanup(() => { stopped = true; window.clearTimeout(timer) })
  async function poll() {
    try {
      if (state === 'downloading') {
        const p = await invoke<Progress>('settings.updates.progress', { scope: 'progress' })
        if (!stopped) progress.value = p.version === version && p.total > 0 ? p : undefined
      }
    } catch { if (!stopped) progress.value = undefined }
    if (stopped) return
    try {
      const next = await updater.status(channel)
      if (!stopped && (next.state !== state || next.version !== version)) applyStatus(next)
    } catch { /* The next status event can still arrive. */ }
    if (!stopped) timer = window.setTimeout(poll, 500)
  }
  void poll()
})

async function run(command: Action) {
  if (busy.value || connection.value !== 'available') return
  const version = status.value.version
  action.value = command
  requestError.value = ''
  try {
    if (command === 'install') {
      try {
        await ElMessageBox.confirm(`安装 Tagfile ${version} 时应用会退出。请先完成正在进行的操作。`, '安装更新',
          { type: 'warning', confirmButtonText: '安装', cancelButtonText: '取消' })
      } catch { return }
      if (!disposed) applyStatus(await updater.install(channel, version))
      return
    }
    for (let attempt = 0; attempt < 3 && !disposed; attempt++) {
      if (attempt) {
        retry.value = attempt
        await new Promise(resolve => window.setTimeout(resolve, attempt * 1000))
        if (disposed || (command === 'download' && status.value.version !== version)) return
      }
      retry.value = 0
      const result = command === 'download'
        ? await updater.download(channel, { timeoutMs: 1_210_000 })
        : await updater.check(channel)
      applyStatus(result.state === 'busy' ? await updater.status(channel) : result)
      if (command === 'check' ? result.error !== 'feed_unavailable' : result.error !== 'download_failed') break
    }
  } catch {
    requestError.value = { check: '检查更新超时或连接失败，请稍后重试。', download: '无法完成下载，请稍后重试。',
      install: '安装程序未能启动，请重新检查更新。' }[command]
    try { applyStatus(await updater.status(channel)) } catch { connection.value = 'error' }
  } finally { action.value = null; retry.value = 0 }
}

onMounted(async () => {
  void getVersion().then(value => { currentVersion.value = value }).catch(() => {})
  const initial = connect()
  try {
    const stop = await updater.onChange(channel, applyStatus)
    if (disposed) await stop()
    else unsubscribe = stop
  } catch { /* Command results and polling also work without subscriptions. */ }
  await initial
})
onUnmounted(() => {
  disposed = true
  void unsubscribe?.().catch(() => {})
})
</script>

<template>
  <el-card shadow="never" class="updates">
    <template #header>
      <div class="update-row">
        <el-text tag="strong">应用更新</el-text>
        <el-link :icon="Link" :href="repository" target="_blank" rel="noopener noreferrer"
                 @click="openPage($event, 'repository')">项目仓库</el-link>
      </div>
    </template>
    <div class="update-row">
      <div>
        <el-text tag="strong" class="current-version">当前版本 v{{ currentVersion }}</el-text>
        <el-text tag="p" type="info" size="small">通过 GitHub Releases 获取已签名的稳定版。</el-text>
      </div>
      <el-tag v-if="connection === 'available'" disable-transitions aria-live="polite"
              :type="retrying ? 'warning' : status.state === 'error' ? 'danger' : ['ready', 'up_to_date'].includes(status.state) ? 'success' : 'info'">
        {{ retry ? '即将重试 ' + retry + '/2' : retrying ? '正在重试' : labels[status.state] || '更新状态未知' }}{{ status.version ? ' · v' + status.version : '' }}
      </el-tag>
      <el-tag v-else disable-transitions type="info" aria-live="polite">
        {{ connection === 'loading' ? '正在连接更新组件' : connection === 'unconfigured' ? '未配置发行更新' : '更新组件连接失败' }}
      </el-tag>
    </div>

    <div v-if="downloading || status.state === 'ready'" class="download-progress">
      <div class="update-row">
        <el-text size="small">{{ status.state === 'ready' ? '已下载并通过校验' : retry ? '等待重新下载' :
          progress ? (progress.downloaded >= progress.total ? '正在校验安装包' : '正在下载更新') : '正在连接下载源' }}</el-text>
        <el-text v-if="progress" type="info" size="small">{{ mib(progress.downloaded) }} / {{ mib(progress.total) }} MiB</el-text>
      </div>
      <el-progress v-if="downloading && !progress && status.state !== 'ready'" aria-label="准备下载"
                   indeterminate :percentage="30" :show-text="false" :stroke-width="7" />
      <el-progress v-else aria-label="更新下载进度" :percentage="status.state === 'ready' ? 100 : percentage"
                   :status="status.state === 'ready' ? 'success' : undefined" :stroke-width="7" />
    </div>
    <el-alert v-if="connection === 'unconfigured'" type="info" :closable="false"
              title="此版本未配置自动更新，可前往发布页手动下载。" />
    <el-alert v-else-if="status.state === 'disabled'" type="info" :closable="false" title="请通过安装此应用的软件包管理器更新。" />
    <el-alert v-else-if="message && !retrying" type="error" :closable="false" :title="message" />
    <div class="update-actions">
      <el-button :icon="Refresh" :loading="action === 'check' || status.state === 'checking'"
                 :disabled="busy || !['available','error'].includes(connection) || status.state === 'disabled'"
                 @click="connection === 'error' ? connect() : run('check')">
        {{ connection === 'error' ? '重新连接' : '检查更新' }}
      </el-button>
      <el-button v-if="status.state === 'available' || downloading || canRetryDownload" type="primary" :icon="Download"
                 :loading="downloading" :disabled="busy" @click="run('download')">{{ canRetryDownload ? '重新下载' : '下载更新' }}</el-button>
      <el-button v-if="['ready', 'installing'].includes(status.state)" type="primary" :loading="action === 'install'"
                 :disabled="busy" @click="run('install')">安装更新</el-button>
      <el-link :href="repository + '/releases/latest'" target="_blank" rel="noopener noreferrer" type="primary"
               @click="openPage($event, 'releases')">查看发布页</el-link>
    </div>
    <section v-if="status.notes" class="release-notes" aria-label="更新日志">
      <el-text tag="strong">更新日志 · v{{ status.version }}</el-text>
      <el-scrollbar max-height="240px">
        <div v-if="notesHtml" class="release-markdown" v-html="notesHtml" />
        <div v-else class="plain-notes">{{ status.notes }}</div>
      </el-scrollbar>
    </section>
  </el-card>
</template>

<style scoped>
.update-row, .update-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.update-row { justify-content: space-between; }
.update-row p { margin: 4px 0 0; }
.el-alert, .update-actions, .release-notes, .download-progress { margin-top: 14px; }
.download-progress .el-progress { margin-top: 6px; }
.update-actions .el-button + .el-button { margin: 0; }
.update-actions .el-link { margin-inline-start: auto; }
.release-notes { padding: 12px 14px; background: var(--el-fill-color-light); border-radius: var(--el-border-radius-base); }
.plain-notes { white-space: pre-wrap; }
.plain-notes, .release-markdown { margin-top: 8px; font-size: 13px; line-height: 1.65; overflow-wrap: anywhere; }
.release-markdown :deep(:is(h1,h2,h3,h4,h5,h6)) { font-size: 14px; margin: 12px 0 4px; }
.release-markdown :deep(:is(ul,ol)) { margin: 4px 0; padding-left: 1.5em; }
.release-markdown :deep(p) { margin: 6px 0; }
.release-markdown :deep(> :first-child) { margin-top: 0; }
.release-markdown :deep(code) { background: var(--el-fill-color-darker); padding: 1px 4px; border-radius: 3px; }
.release-markdown :deep(pre) { white-space: pre-wrap; }
.release-markdown :deep(table) { border-collapse: collapse; }
.release-markdown :deep(:is(th,td)) { padding: 4px 8px; border: 1px solid var(--el-border-color); }
</style>
