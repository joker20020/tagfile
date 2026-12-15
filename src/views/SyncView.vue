<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { Connection, Download, FolderOpened, Link, Lock, Monitor, Plus, Refresh, Search, Setting, Warning } from '@element-plus/icons-vue'
import { integrationAction, workspaceCommand } from '../services/workspace'
import { notify } from '../services/notify'

interface Peer { deviceId: string; host: string; port: number; relay?: boolean }
interface RelayState { configured: boolean; connected: boolean; url: string; caFile: string; error: string | null }
interface Device { deviceId: string; certificate: string; peers: Peer[]; relay: RelayState }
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
const props = defineProps<{ workspaceId: string; workspaces: Space[]; refreshSpaces: () => Promise<unknown> }>()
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
const mode = ref<'lan' | 'relay'>('lan')
const useRelay = computed(() => mode.value === 'relay')
const peers = computed(() => device.value?.peers.filter(item => !!item.relay === useRelay.value) ?? [])
const selectedId = ref('')
const selected = computed(() => props.workspaces.find(space => space.id === selectedId.value))
const directory = ref('')
const selectedPath = ref('')
const online = computed(() => !!selected.value?.available && selected.value.path === selectedPath.value)
const modes = [{ label: '局域网', value: 'lan' }, { label: '中继', value: 'relay' }]
const relayUrl = ref('')
const relayToken = ref('')
const relayCaFile = ref('')
const peer = ref('')
const remoteSpaces = ref<string[]>([])
const remoteChecked = ref(false)
const status = ref<SyncState | null>(null)
const busy = ref(false)
const localSections = ref<string[]>([])
const workspaceSections = ref<string[]>(['conflicts'])
const pendingFiles = computed(() => status.value?.entries.filter(row => row.contentState === 'notDownloaded') ?? [])
const localCopies = computed(() => status.value?.entries.filter(row => row.contentState === 'available').slice(0, 100) ?? [])

async function send<T>(action: string, values: Record<string, unknown> = {}, space = false): Promise<T> {
  return integrationAction<T>('sync', action, values, space ? selectedId.value : undefined)
}

async function run(work: () => Promise<void>, error = '同步操作未完成。请核对设备证书、网络地址和空间授权。') {
  if (busy.value) return
  busy.value = true
  try { await work() }
  catch { notify('error', error) }
  finally { busy.value = false }
}

function selectPeer() {
  if (!peers.value.some(item => item.deviceId === peer.value)) peer.value = peers.value[0]?.deviceId ?? ''
}

async function selectSpace(id: string) {
  status.value = null
  selectedPath.value = ''
  directory.value = ''
  selectedId.value = id
  workspaceSections.value = ['conflicts']
  if (!id) return
  const target = await workspaceCommand<Space>(id, 'sync.select')
  selectedPath.value = target.path
  status.value = await send<SyncState>('state', {}, true)
}

async function refresh() {
  const initial = !device.value
  device.value = await send<Device>('state')
  if (initial) {
    relayUrl.value = device.value.relay.url
    relayCaFile.value = device.value.relay.caFile
    if (!peers.value.length && device.value.peers.length) mode.value = 'relay'
  }
  selectPeer()
  if (!selectedId.value) {
    const first = props.workspaces.find(s => s.available && s.id === props.workspaceId)
      ?? props.workspaces.find(s => s.available)
    if (first) await selectSpace(first.id)
  } else if (online.value) {
    status.value = await send<SyncState>('state', {}, true)
  } else if (selected.value?.available) await selectSpace(selectedId.value)
  else status.value = null
}

async function pickDirectory() {
  await run(async () => {
    const path = await send<string | null>('chooseDirectory', {}, true)
    if (path !== null) directory.value = path
  }, '请选择同步空间内的普通文件夹，不能选择管理目录。')
}

async function pickCA() {
  await run(async () => {
    const path = await send<string | null>('chooseCA')
    if (path !== null) relayCaFile.value = path
  }, '无法选择 CA 文件。')
}

async function pair() {
  await run(async () => {
    await send('pair', {
      certificate: certificate.value, fingerprint: fingerprint.value.trim(),
      host: host.value, port: port.value, relay: useRelay.value,
    })
    certificate.value = ''
    peer.value = fingerprint.value.trim()
    fingerprint.value = ''
    localSections.value = []
    await refresh()
    notify('success', '设备已配对。')
  })
}

async function configureRelay() {
  await run(async () => {
    const relay = await send<RelayState>('relayConfigure', {
      url: relayUrl.value.trim(), token: relayToken.value.trim() || undefined, caFile: relayCaFile.value.trim() || undefined,
    })
    relayToken.value = ''
    if (device.value) device.value.relay = relay
    notify('success', '中继设置已保存。')
  })
}

async function disableRelay() {
  await run(async () => {
    const relay = await send<RelayState>('relayDisable')
    if (device.value) device.value.relay = relay
    relayToken.value = ''
    relayUrl.value = ''
    relayCaFile.value = ''
    notify('success', '中继已断开。')
  })
}

async function listen() {
  await run(async () => {
    const result = await send<{ host: string; port: number }>('listen', { host: listenHost.value, port: listenPort.value, advertise: advertise.value })
    standalone.value = result.host + ':' + result.port
    notify('success', '设备监听已启动。')
  })
}

async function workspace(action: string, values: Record<string, unknown> = {}) {
  if (!online.value || !status.value || (action !== 'policy' && action !== 'resolve' && !peer.value)) return
  await run(async () => {
    await send(action, { deviceId: peer.value, ...values }, true)
    notify('success', action === 'sync' ? '已加入后台任务。' : '同步设置已保存。')
    await refresh()
  })
}

async function join(workspaceId?: string) {
  await run(async () => {
    const chosen = workspaceId
      ? await send<Space | null>('join', { workspaceId, deviceId: peer.value })
      : await send<Space | null>('chooseWorkspace')
    if (chosen) {
      if (chosen.rejoin) notify('info', '已切换到新目录，正在验证检查点并重新引导。')
      await props.refreshSpaces()
      await selectSpace(chosen.id)
    }
  })
}

watch(peer, () => { remoteSpaces.value = []; remoteChecked.value = false })
watch(mode, () => {
  fingerprint.value = certificate.value = host.value = ''
  port.value = 0
  discovered.value = []
  localSections.value = []
  selectPeer()
})
watch([() => selected.value?.available, () => selected.value?.path, busy], ([available, path], [wasAvailable, oldPath]) => {
  if (busy.value || !selectedId.value) return
  if (!available) {
    status.value = null
    directory.value = ''
    if (!selected.value) selectedId.value = ''
  } else if (!wasAvailable || path !== oldPath) {
    void run(() => selectSpace(selectedId.value))
  }
})
let relayPoll: number | undefined
onMounted(() => {
  void run(refresh)
  relayPoll = window.setInterval(() => {
    if (busy.value || !device.value?.relay.configured) return
    void send<RelayState>('relayStatus').then(relay => {
      if (!busy.value && device.value?.relay.configured) device.value.relay = relay
    }).catch(() => {})
  }, 4000)
})
onUnmounted(() => window.clearInterval(relayPoll))
</script>

<template>
  <section class="sync-view" aria-label="设备同步" :aria-busy="busy">
    <div class="sync-heading">
      <el-icon :size="24" color="var(--el-color-primary)" aria-hidden="true"><Connection /></el-icon>
      <div>
        <h2>设备同步</h2>
        <el-text type="info">选择同步方式、工作空间和对端设备</el-text>
      </div>
      <el-segmented v-model="mode" class="sync-mode" aria-label="同步方式" :options="modes" :disabled="busy" />
      <el-button :icon="Refresh" :disabled="busy" @click="run(async () => { await refreshSpaces(); await refresh() })">刷新</el-button>
    </div>
    <el-card shadow="never">
      <div class="sync-stack">
        <el-form class="sync-targets" label-position="top">
          <el-form-item label="同步空间">
            <el-select :model-value="selectedId || undefined" class="sync-space" filterable placeholder="请选择工作空间"
                       :disabled="busy" popper-class="sync-spaces" @change="run(() => selectSpace($event), '空间不可用，请检查文件夹是否在线。')">
              <el-option v-for="item in workspaces" :key="item.id" :value="item.id" :disabled="!item.available"
                         :label="item.name + (item.available ? '' : '（离线）')" :title="item.path">
                {{ item.name }} · {{ item.path }}{{ item.available ? '' : '（离线）' }}
              </el-option>
            </el-select>
            <el-button :icon="FolderOpened" :disabled="busy" @click="join()">选择文件夹</el-button>
          </el-form-item>
          <el-form-item :label="useRelay ? '中继设备' : '局域网设备'">
            <el-select v-model="peer" :disabled="busy || !peers.length" :placeholder="peers.length ? '选择设备' : '请先在下方配对设备'">
              <el-option v-for="item in peers" :key="item.deviceId" :value="item.deviceId" :title="item.deviceId"
                         :label="(useRelay ? '中继' : item.host + ':' + item.port) + ' · ' + item.deviceId.slice(0, 12)" />
            </el-select>
          </el-form-item>
        </el-form>
        <el-text v-if="selected" type="info" class="sync-path">{{ selected.path }}</el-text>
        <el-alert v-if="selected && !selected.available" title="此空间已离线。请重新连接设备或切换空间。" type="warning" :closable="false" />
        <el-space wrap>
          <el-button type="primary" :icon="Refresh" :disabled="busy || !online || !status || !peer" @click="workspace('sync')">立即同步</el-button>
          <el-button :disabled="busy || !online || !status || !peer" @click="workspace('share')">共享此空间</el-button>
          <el-button type="danger" plain :disabled="busy || !online || !status || !peer" @click="workspace('revoke')">撤销共享</el-button>
        </el-space>
      </div>
    </el-card>

    <el-card shadow="never" class="connection-card">
      <template #header>
        <div class="sync-card-heading">
          <el-icon><Link /></el-icon>
          <h3>{{ useRelay ? '中继连接' : '局域网连接' }}</h3>
          <el-tag v-if="useRelay" :type="device?.relay.connected ? 'success' : 'info'">
            {{ device?.relay.connected ? '已连接' : device?.relay.error ? '连接异常' : device?.relay.configured ? '正在连接' : '未配置' }}
          </el-tag>
          <el-tag v-else :type="standalone ? 'success' : 'info'">{{ standalone || '未启动监听' }}</el-tag>
        </div>
      </template>
      <el-collapse v-if="device" v-model="localSections">
        <el-collapse-item v-if="!useRelay" name="listen" title="本机监听与发现">
          <el-form class="sync-form" label-position="top" @submit.prevent="listen">
            <el-form-item label="监听地址"><el-input v-model="listenHost" required /></el-form-item>
            <el-form-item label="端口"><el-input v-model.number="listenPort" type="number" min="0" max="65535" required /></el-form-item>
            <el-checkbox v-model="advertise" class="sync-span">允许同一局域网发现</el-checkbox>
            <el-space class="sync-span" wrap>
              <el-button type="primary" native-type="submit" :disabled="busy">启动监听</el-button>
              <el-button v-if="standalone" :disabled="busy" @click="run(async () => { await send('stop'); standalone = '' })">停止</el-button>
            </el-space>
          </el-form>
        </el-collapse-item>
        <el-collapse-item v-else name="relay" title="中继服务器设置">
          <el-form class="sync-form" label-position="top" @submit.prevent="configureRelay">
            <el-alert v-if="device.relay.error" :title="device.relay.error" class="sync-span" type="warning" :closable="false" show-icon />
            <el-form-item label="中继地址" class="sync-span">
              <el-input v-model="relayUrl" placeholder="tls://relay.example.com:7443" required spellcheck="false" />
            </el-form-item>
            <el-form-item label="中继密钥" class="sync-span">
              <el-input v-model="relayToken" type="password" show-password autocomplete="off"
                        :placeholder="device.relay.configured ? '留空保留现有密钥' : '输入部署时生成的密钥'" />
            </el-form-item>
            <el-form-item label="自签证书的 CA 文件路径（可选）" class="sync-span">
              <el-input :model-value="relayCaFile" readonly placeholder="默认使用系统证书">
                <template #append>
                  <el-button :icon="FolderOpened" :disabled="busy" @click="pickCA">选择文件</el-button>
                </template>
              </el-input>
              <el-button v-if="relayCaFile" link :disabled="busy" @click="relayCaFile = ''">清除选择</el-button>
            </el-form-item>
            <el-space class="sync-span" wrap>
              <el-button type="primary" native-type="submit" :disabled="busy">连接中继</el-button>
              <el-button v-if="device.relay.configured" :disabled="busy" @click="disableRelay">断开并移除设置</el-button>
            </el-space>
          </el-form>
        </el-collapse-item>
        <el-collapse-item name="identity" title="本机证书与设备指纹">
          <template #title><span class="collapse-title"><el-icon aria-hidden="true"><Lock /></el-icon>本机证书与设备指纹</span></template>
          <el-form label-position="top">
            <el-form-item label="设备指纹"><el-input :model-value="device.deviceId" readonly /></el-form-item>
            <el-form-item label="证书"><el-input :model-value="device.certificate" type="textarea" :rows="4" readonly /></el-form-item>
          </el-form>
        </el-collapse-item>
        <el-collapse-item name="pair" title="手动配对">
          <template #title><span class="collapse-title"><el-icon aria-hidden="true"><Plus /></el-icon>{{ useRelay ? '配对中继设备' : '发现或配对局域网设备' }}</span></template>
          <div class="sync-stack">
            <div v-if="!useRelay">
              <el-button :icon="Search" :disabled="busy"
                         @click="run(async () => { discovered = await send<Peer[]>('discover'); if (!discovered.length) notify('info', '未找到可发现的局域网设备。') })">
                查找局域网设备
              </el-button>
            </div>
            <ul v-if="!useRelay && discovered.length" class="sync-list">
              <li v-for="item in discovered" :key="item.deviceId">
                <code :title="item.deviceId">{{ item.deviceId }}</code>
                <el-button @click="host = item.host; port = item.port; fingerprint = ''">{{ item.host }}:{{ item.port }}</el-button>
              </li>
            </ul>
            <el-form class="sync-form" label-position="top" @submit.prevent="pair">
              <el-form-item v-if="!useRelay" label="对端地址"><el-input v-model="host" required /></el-form-item>
              <el-form-item v-if="!useRelay" label="端口"><el-input v-model.number="port" type="number" min="1" max="65535" required /></el-form-item>
              <el-alert v-else class="sync-span" title="两台设备需连接同一个中继。请通过可信渠道交换证书并核对指纹。" type="info" :closable="false" />
              <el-form-item label="核对后的指纹" class="sync-span"><el-input v-model="fingerprint" required spellcheck="false" /></el-form-item>
              <el-form-item label="对端 PEM 证书" class="sync-span"><el-input v-model="certificate" type="textarea" :rows="3" required spellcheck="false" /></el-form-item>
              <div class="sync-span"><el-button type="primary" native-type="submit" :disabled="busy">信任并配对</el-button></div>
            </el-form>
          </div>
        </el-collapse-item>
      </el-collapse>
      <template v-if="peer">
        <el-space wrap class="sync-results">
          <el-button plain :icon="FolderOpened" :disabled="busy || !peer"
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
    </el-card>

    <el-card v-if="online && status" shadow="never" aria-labelledby="workspace-sync">
      <template #header>
        <div class="sync-card-heading">
          <el-icon><FolderOpened /></el-icon>
          <h3 id="workspace-sync">同步状态与接收策略 · {{ selected?.name }}</h3>
        </div>
      </template>
      <div class="sync-stack">
        <el-descriptions v-if="status" :column="3" direction="vertical" border>
          <el-descriptions-item label="索引">{{ status.metadataReady ? '已接收索引' : '索引待同步' }}</el-descriptions-item>
          <el-descriptions-item label="离线内容">{{ status.contentReady ? '所选内容齐备' : '内容待下载' }}</el-descriptions-item>
          <el-descriptions-item label="待处理">{{ status.pending }} 项</el-descriptions-item>
        </el-descriptions>
        <template v-if="status">
          <el-text v-if="status.tombstones && (status.tombstones.pending || status.tombstones.collected)"
                   type="info">删除记录 · 等待清理 {{ status.tombstones.pending }} · 已清理 {{ status.tombstones.collected }}</el-text>
          <el-collapse v-model="workspaceSections">
            <el-collapse-item name="policy" title="选择性同步">
              <template #title><span class="collapse-title"><el-icon aria-hidden="true"><Setting /></el-icon>选择性同步</span></template>
              <el-input :model-value="directory || '整个工作空间'" readonly aria-label="接收目录" class="sync-address">
                <template #append>
                  <el-button :icon="FolderOpened" :disabled="busy" @click="pickDirectory">选择目录</el-button>
                </template>
              </el-input>
              <el-space wrap>
                <el-button v-if="directory" :disabled="busy" @click="directory = ''">返回根目录</el-button>
                <el-button :disabled="busy" @click="workspace('policy', { directory, download: false })">仅接收元数据</el-button>
                <el-button :disabled="busy" @click="workspace('policy', { directory, download: true })">下载文件内容</el-button>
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
  </section>
</template>

<style scoped>
.sync-view { --el-card-padding: 16px; max-width: 900px; margin-inline: auto; }
.sync-targets { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 280px), 1fr)); gap: 14px; }
.sync-targets :deep(.el-form-item) { margin: 0; min-width: 0; }
.sync-targets :deep(.el-form-item__content) { gap: 8px; }
.sync-targets .el-select { flex: 1; min-width: 100px; }
.sync-mode { flex: none; }
.sync-heading { flex-wrap: wrap; }
.connection-card .el-collapse { border-top: 0; }
.connection-card :deep(.el-collapse-item__header) { font-weight: 500; }
.sync-card-heading h3 { overflow-wrap: anywhere; }
.sync-view, .sync-stack, .sync-results { display: grid; gap: 12px; min-width: 0; grid-template-columns: minmax(0, 1fr); }
.sync-heading, .sync-card-heading, .collapse-title { display: flex; align-items: center; gap: 9px; }
.sync-heading { padding-block: 4px; }
.sync-heading > div:first-of-type, .sync-card-heading h3 { flex: 1; }
.sync-heading h2, .sync-card-heading h3, .sync-stack h4 { margin: 0; }
.sync-heading h2 { font-size: 1.4rem; }
.sync-card-heading h3 { font-size: 1rem; }
.sync-card-heading > .el-icon, .collapse-title > .el-icon { color: var(--el-color-primary); }
.conflict-choices { display: grid; gap: 8px; grid-template-columns: repeat(auto-fit, minmax(min(100%, 12em), 1fr)); margin-top: 7px; }
.conflict-choices :deep(.el-card__body) { height: 100%; box-sizing: border-box; display: flex; flex-direction: column; align-items: start; }
.conflict-choices .el-button { margin-top: auto; }
.sync-results { margin-top: 12px; }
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
