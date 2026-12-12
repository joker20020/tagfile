<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Connection, Download, FolderOpened, Link, Lock, Monitor, Plus, Refresh, Search, Setting, Warning } from '@element-plus/icons-vue'
import { bridge } from './bridge'

interface Peer { deviceId: string; host: string; port: number }
interface Device { deviceId: string; certificate: string; peers: Peer[] }
interface Space { id: string; path: string; name: string; directory: string; available: boolean; rejoin?: boolean }
interface Conflict { id: string; path?: string; candidates?: { id: string; value: unknown }[]; property?: string }
interface SyncState {
  metadataReady: boolean
  contentReady: boolean
  pending: number
  tombstones?: { pending: number; collected: number }
  entries: { id: string; path: string; contentState: string }[]
  conflicts: Conflict[]
}
const props = defineProps<{ workspaceId: string; directory: string }>()
const emit = defineEmits<{ joined: [space: Space] }>()
const device = ref<Device | null>(null)
const standalone = ref('')
const advertise = ref(true)
const discovered = ref<Peer[]>([])
const listenHost = ref('0.0.0.0')
const listenPort = ref(0)
const host = ref('')
const port = ref(0)
const fingerprint = ref('')
const certificate = ref('')
const peer = ref('')
const remoteSpaces = ref<string[]>([])
const remoteChecked = ref(false)
const status = ref<SyncState | null>(null)
const error = ref('')
const notice = ref('')
const busy = ref(false)
const pairingSections = ref<string[]>([])
const localSections = ref<string[]>([])
const workspaceSections = ref<string[]>(['conflicts'])
const pendingFiles = computed(() => status.value?.entries.filter(row => row.contentState === 'notDownloaded') ?? [])
const localCopies = computed(() => status.value?.entries.filter(row => row.contentState === 'available').slice(0, 100) ?? [])

async function send<T>(action: string, values: Record<string, unknown> = {}, space = false): Promise<T> {
  const args = { scope: 'active', action, values, ...(space ? { workspaceId: props.workspaceId } : {}) }
  return bridge.invoke<T>(space ? 'sync.workspace' : 'sync.device', args, { timeoutMs: 180_000 })
}

async function run(work: () => Promise<void>) {
  error.value = ''
  notice.value = ''
  busy.value = true
  try { await work() }
  catch { error.value = '同步操作未完成。请核对设备证书、网络地址和空间授权。' }
  finally { busy.value = false }
}

async function refresh() {
  device.value = await send<Device>('state')
  status.value = props.workspaceId ? await send<SyncState>('state', {}, true) : null
  if (!device.value.peers.some(item => item.deviceId === peer.value)) peer.value = device.value.peers[0]?.deviceId ?? ''
}

async function pair() {
  await run(async () => {
    await send('pair', { certificate: certificate.value, fingerprint: fingerprint.value.trim(), host: host.value, port: port.value })
    certificate.value = ''
    await refresh()
  })
}

async function listen() {
  await run(async () => {
    const result = await send<{ host: string; port: number }>('listen', { host: listenHost.value, port: listenPort.value, advertise: advertise.value })
    standalone.value = result.host + ':' + result.port
  })
}

async function workspace(action: string, values: Record<string, unknown> = {}) {
  await run(async () => {
    await send(action, { deviceId: peer.value, ...values }, true)
    notice.value = action === 'sync' ? '已加入后台任务。' : '同步设置已保存。'
    await refresh()
  })
}

async function join(workspaceId: string) {
  await run(async () => {
    const chosen = await send<Space | null>('join', { workspaceId, deviceId: peer.value })
    if (chosen) {
      if (chosen.rejoin) notice.value = '已切换到新目录，正在验证检查点并重新引导。'
      emit('joined', chosen)
    }
  })
}

watch(peer, () => { remoteSpaces.value = []; remoteChecked.value = false })
watch(() => props.workspaceId, () => run(refresh), { immediate: true })
</script>

<template>
  <section class="sync-view" aria-label="设备同步" :aria-busy="busy">
    <div class="sync-heading">
      <el-icon :size="24" color="var(--el-color-primary)" aria-hidden="true"><Connection /></el-icon>
      <div>
        <h2>设备同步</h2>
        <el-text type="info">管理设备连接、空间共享与本地副本</el-text>
      </div>
      <el-button :icon="Refresh" :disabled="busy" @click="run(refresh)">刷新</el-button>
    </div>
    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon />
    <el-alert v-if="notice" :title="notice" type="success" :closable="false" show-icon role="status" />

    <div class="sync-overview">
      <el-card shadow="never" aria-labelledby="paired-devices">
        <template #header>
          <div class="sync-card-heading">
            <el-icon aria-hidden="true"><Link /></el-icon>
            <h3 id="paired-devices">配对设备</h3>
            <el-tag v-if="device" type="info" effect="plain">{{ device.peers.length }} 台</el-tag>
          </div>
        </template>
        <template v-if="device?.peers.length">
          <el-form label-position="top">
            <el-form-item label="设备">
              <el-select v-model="peer" :disabled="busy">
                <el-option v-for="item in device.peers" :key="item.deviceId" :value="item.deviceId"
                           :label="item.host + ':' + item.port + ' · ' + item.deviceId.slice(0, 12)" />
              </el-select>
            </el-form-item>
          </el-form>
          <el-space wrap>
            <el-button type="primary" :icon="FolderOpened" :disabled="busy || !peer"
                       @click="run(async () => { remoteSpaces = await send<string[]>('spaces', { deviceId: peer }); remoteChecked = true })">
              查看可加入的空间
            </el-button>
            <el-button :disabled="busy || !peer" @click="run(async () => { await send('unpair', { deviceId: peer }); await refresh() })">解除配对</el-button>
          </el-space>
          <div v-if="remoteChecked" class="sync-results">
            <el-text v-if="!remoteSpaces.length" type="info">该设备没有可加入的空间。</el-text>
            <template v-else>
              <el-alert title="曾被撤权的空间需选择新的空目录，旧目录中的文件会保留。" type="info" :closable="false" show-icon />
              <ul class="sync-list">
                <li v-for="space in remoteSpaces" :key="space">
                  <code>{{ space }}</code>
                  <el-button :disabled="busy" @click="join(space)">选择本地文件夹加入</el-button>
                </li>
              </ul>
            </template>
          </div>
        </template>
        <el-empty v-else :image-size="38" :description="device ? '尚未配对设备' : busy ? '正在读取设备信息…' : '设备信息不可用'" />

        <el-collapse v-model="pairingSections" class="sync-disclosures">
          <el-collapse-item name="pair" title="手动配对">
            <template #title><span class="collapse-title"><el-icon aria-hidden="true"><Plus /></el-icon>手动配对</span></template>
            <div class="sync-stack">
              <div>
                <el-button :icon="Search" :disabled="busy"
                           @click="run(async () => { discovered = await send<Peer[]>('discover'); if (!discovered.length) notice = '未找到可发现的局域网设备。' })">
                  查找局域网设备
                </el-button>
              </div>
              <ul v-if="discovered.length" class="sync-list">
                <li v-for="item in discovered" :key="item.deviceId">
                  <code :title="item.deviceId">{{ item.deviceId }}</code>
                  <el-button @click="host = item.host; port = item.port">{{ item.host }}:{{ item.port }}</el-button>
                </li>
              </ul>
              <el-form class="sync-form" label-position="top" @submit.prevent="pair">
                <el-form-item label="对端地址"><el-input v-model="host" required /></el-form-item>
                <el-form-item label="端口"><el-input v-model.number="port" type="number" min="1" max="65535" required /></el-form-item>
                <el-form-item label="核对后的指纹" class="sync-span"><el-input v-model="fingerprint" required spellcheck="false" /></el-form-item>
                <el-form-item label="对端 PEM 证书" class="sync-span"><el-input v-model="certificate" type="textarea" :rows="3" required spellcheck="false" /></el-form-item>
                <div class="sync-span"><el-button type="primary" native-type="submit" :disabled="busy">信任并配对</el-button></div>
              </el-form>
            </div>
          </el-collapse-item>
        </el-collapse>
      </el-card>

      <el-card shadow="never" aria-labelledby="local-device">
        <template #header>
          <div class="sync-card-heading">
            <el-icon aria-hidden="true"><Monitor /></el-icon>
            <h3 id="local-device">本机连接</h3>
            <el-tag v-if="standalone" type="success" effect="light">正在监听</el-tag>
          </div>
        </template>
        <el-alert v-if="standalone" :title="'监听地址 ' + standalone" class="sync-address" type="success" :closable="false" show-icon role="status" />
        <el-form class="sync-form" label-position="top" @submit.prevent="listen">
          <el-form-item label="监听地址"><el-input v-model="listenHost" required /></el-form-item>
          <el-form-item label="端口"><el-input v-model.number="listenPort" type="number" min="0" max="65535" required /></el-form-item>
          <el-checkbox v-model="advertise" class="sync-span">允许同一局域网发现</el-checkbox>
          <el-space class="sync-span" wrap>
            <el-button type="primary" native-type="submit" :disabled="busy">启动监听</el-button>
            <el-button v-if="standalone" :disabled="busy" @click="run(async () => { await send('stop'); standalone = '' })">停止</el-button>
          </el-space>
        </el-form>
        <el-collapse v-if="device" v-model="localSections" class="sync-disclosures">
          <el-collapse-item name="identity" title="本机证书与设备指纹">
            <template #title><span class="collapse-title"><el-icon aria-hidden="true"><Lock /></el-icon>本机证书与设备指纹</span></template>
            <el-form label-position="top">
              <el-form-item label="设备指纹"><el-input :model-value="device.deviceId" readonly /></el-form-item>
              <el-form-item label="证书"><el-input :model-value="device.certificate" type="textarea" :rows="4" readonly /></el-form-item>
            </el-form>
          </el-collapse-item>
        </el-collapse>
      </el-card>
    </div>

    <el-card v-if="workspaceId" shadow="never" aria-labelledby="workspace-sync">
      <template #header>
        <div class="sync-card-heading">
          <el-icon aria-hidden="true"><FolderOpened /></el-icon>
          <div>
            <h3 id="workspace-sync">当前空间</h3>
            <el-text type="info" class="sync-path" :title="directory">{{ directory || '工作空间根目录' }}</el-text>
          </div>
        </div>
      </template>
      <div class="sync-stack">
        <el-descriptions v-if="status" :column="3" direction="vertical" border>
          <el-descriptions-item label="索引">{{ status.metadataReady ? '已接收索引' : '索引待同步' }}</el-descriptions-item>
          <el-descriptions-item label="离线内容">{{ status.contentReady ? '所选内容齐备' : '内容待下载' }}</el-descriptions-item>
          <el-descriptions-item label="待处理">{{ status.pending }} 项</el-descriptions-item>
        </el-descriptions>
        <el-space v-if="device?.peers.length" wrap>
          <el-button type="primary" :icon="Refresh" :disabled="busy || !peer" @click="workspace('sync')">立即同步</el-button>
          <el-button :disabled="busy || !peer" @click="workspace('share')">共享当前空间</el-button>
          <el-button type="danger" plain :disabled="busy || !peer" @click="workspace('revoke')">撤销此空间授权</el-button>
        </el-space>
        <template v-if="status">
          <el-text v-if="status.tombstones && (status.tombstones.pending || status.tombstones.collected)"
                   type="info">删除记录 · 等待清理 {{ status.tombstones.pending }} · 已清理 {{ status.tombstones.collected }}</el-text>
          <el-collapse v-model="workspaceSections">
            <el-collapse-item name="policy" title="当前目录接收策略">
              <template #title><span class="collapse-title"><el-icon aria-hidden="true"><Setting /></el-icon>当前目录接收策略</span></template>
              <el-space wrap>
                <el-button :disabled="busy" @click="workspace('policy', { directory, download: false })">当前目录仅接收元数据</el-button>
                <el-button :disabled="busy" @click="workspace('policy', { directory, download: true })">当前目录下载内容</el-button>
              </el-space>
            </el-collapse-item>
            <el-collapse-item v-if="pendingFiles.length" name="downloads" title="待下载内容">
              <template #title>
                <span class="collapse-title"><el-icon aria-hidden="true"><Download /></el-icon>待下载内容
                  <el-tag type="info" effect="plain">{{ pendingFiles.length }} 项</el-tag>
                </span>
              </template>
              <ul class="sync-list">
                <li v-for="item in pendingFiles.slice(0, 100)" :key="item.id">
                  <span class="sync-path">{{ item.path }}</span>
                  <el-button :disabled="busy || !peer" @click="workspace('sync', { entryId: item.id })">下载</el-button>
                </li>
              </ul>
            </el-collapse-item>
            <el-collapse-item v-if="peer && localCopies.length" name="copies" title="释放本机副本">
              <template #title><span class="collapse-title"><el-icon aria-hidden="true"><Monitor /></el-icon>释放本机副本</span></template>
              <ul class="sync-list">
                <li v-for="item in localCopies" :key="item.id">
                  <span class="sync-path">{{ item.path }}</span>
                  <el-button :disabled="busy" @click="workspace('evict', { entryId: item.id })">确认对端保留后释放</el-button>
                </li>
              </ul>
            </el-collapse-item>
            <el-collapse-item v-if="status.conflicts.length" name="conflicts" :title="'冲突（' + status.conflicts.length + '）'">
              <template #title>
                <span class="collapse-title"><el-icon color="var(--el-color-danger)" aria-hidden="true"><Warning /></el-icon>冲突（{{ status.conflicts.length }}）</span>
              </template>
              <div class="sync-stack">
                <article v-for="conflict in status.conflicts" :key="conflict.id">
                  <h4>{{ conflict.path || conflict.property }}</h4>
                  <div class="conflict-choices">
                    <el-card v-for="candidate in conflict.candidates" :key="candidate.id" shadow="never">
                      <pre>{{ candidate.value }}</pre>
                      <el-button :disabled="busy" @click="workspace('resolve', { conflictId: conflict.id, candidate: candidate.id })">采用此版本</el-button>
                    </el-card>
                  </div>
                </article>
              </div>
            </el-collapse-item>
          </el-collapse>
        </template>
      </div>
    </el-card>
    <el-alert v-else title="选择工作空间后可管理该空间的同步。" type="info" :closable="false" show-icon />
  </section>
</template>

<style scoped>
.sync-view, .sync-stack, .sync-results { display: grid; gap: 14px; min-width: 0; }
.sync-heading, .sync-card-heading, .collapse-title { display: flex; align-items: center; gap: 9px; }
.sync-heading { min-height: 48px; }
.sync-heading > div, .sync-card-heading h3 { flex: 1; }
.sync-heading h2, .sync-card-heading h3, .sync-stack h4 { margin: 0; }
.sync-heading h2 { font-size: 1.4rem; }
.sync-card-heading h3 { font-size: 1rem; }
.sync-card-heading > .el-icon, .collapse-title > .el-icon { color: var(--el-color-primary); }
.sync-overview, .conflict-choices { display: grid; gap: 12px; align-items: start; grid-template-columns: repeat(auto-fit, minmax(min(100%, 18em), 1fr)); }
.conflict-choices { grid-template-columns: repeat(auto-fit, minmax(min(100%, 12em), 1fr)); margin-top: 7px; }
.sync-disclosures, .sync-results { margin-top: 12px; }
.sync-address { margin-bottom: 12px; }
.sync-form { display: grid; grid-template-columns: minmax(0, 2fr) minmax(0, 1fr); gap: 10px; }
.sync-form :deep(.el-form-item) { margin: 0; min-width: 0; }
.sync-span { grid-column: 1 / -1; }
.sync-list { list-style: none; margin: 0; padding: 0; }
.sync-list li { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; padding: 6px 0; }
.sync-list li + li { border-top: 1px solid var(--el-border-color-lighter); }
.sync-list li > :first-child { flex: 1 1 7rem; min-width: 0; }
.sync-path, code, pre { overflow-wrap: anywhere; }
pre { margin: 0 0 8px; max-height: 8rem; overflow: auto; white-space: pre-wrap; }
</style>
