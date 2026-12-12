<script setup lang="ts">
import { ref, watch } from 'vue'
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
const status = ref<SyncState | null>(null)
const error = ref('')
const notice = ref('')
const busy = ref(false)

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
  if (props.workspaceId) status.value = await send<SyncState>('state', {}, true)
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

watch(() => props.workspaceId, () => run(refresh), { immediate: true })
</script>

<template>
  <section class="tool-panel" aria-label="设备同步">
    <div class="section-title"><h2>设备同步</h2><button class="secondary" @click="run(refresh)" :disabled="busy">刷新</button></div>
    <p v-if="notice" aria-live="polite">{{ notice }}</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <details v-if="device"><summary>本机证书与设备指纹</summary>
      <label>设备指纹 <input :value="device.deviceId" readonly></label>
      <label>证书 <textarea :value="device.certificate" readonly></textarea></label>
    </details>
    <form class="toolbar" @submit.prevent="listen">
      <label>监听地址 <input v-model="listenHost" required></label>
      <label>端口 <input v-model.number="listenPort" type="number" min="0" max="65535" required></label>
      <label><input v-model="advertise" type="checkbox">允许同一局域网发现</label>
      <button :disabled="busy">启动监听</button>
      <button v-if="standalone" type="button" class="secondary" @click="run(async () => { await send('stop'); standalone = '' })">停止</button>
    </form>
    <p v-if="standalone">正在监听 {{ standalone }}</p>
    <details><summary>手动配对</summary>
      <button class="secondary" :disabled="busy" @click="run(async () => { discovered = await send<Peer[]>('discover') })">查找局域网设备</button>
      <ul><li v-for="item in discovered" :key="item.deviceId">
        <button class="secondary" @click="host = item.host; port = item.port">{{ item.host }}:{{ item.port }}</button>
        <small>{{ item.deviceId }}</small>
      </li></ul>
      <form @submit.prevent="pair">
        <label>对端地址 <input v-model="host" required></label>
        <label>端口 <input v-model.number="port" type="number" min="1" max="65535" required></label>
        <label>核对后的指纹 <input v-model="fingerprint" required></label>
        <label>对端 PEM 证书 <textarea v-model="certificate" required></textarea></label>
        <button :disabled="busy">信任并配对</button>
      </form>
    </details>
    <template v-if="device?.peers.length">
      <label>设备
        <select v-model="peer" @change="remoteSpaces = []">
          <option v-for="item in device.peers" :key="item.deviceId" :value="item.deviceId">{{ item.host }}:{{ item.port }} · {{ item.deviceId.slice(0, 12) }}</option>
        </select>
      </label>
      <div class="toolbar">
        <button :disabled="busy || !peer" @click="run(async () => { remoteSpaces = await send<string[]>('spaces', { deviceId: peer }) })">查看可加入的空间</button>
        <button class="secondary" @click="run(async () => { await send('unpair', { deviceId: peer }); await refresh() })" :disabled="busy || !peer">解除配对</button>
      </div>
      <p v-if="remoteSpaces.length">曾被撤权的空间需选择新的空目录，旧目录中的文件会保留。</p>
      <ul><li v-for="space in remoteSpaces" :key="space">{{ space }} <button @click="join(space)" :disabled="busy">选择本地文件夹加入</button></li></ul>
      <div v-if="workspaceId" class="toolbar">
        <button :disabled="busy || !peer" @click="workspace('share')">共享当前空间</button>
        <button :disabled="busy || !peer" @click="workspace('sync')">立即同步</button>
        <button :disabled="busy || !peer" class="secondary" @click="workspace('revoke')">撤销此空间授权</button>
      </div>
    </template>
    <template v-if="status && workspaceId">
      <div class="inline-controls">
        <button class="secondary" @click="workspace('policy', { directory, download: false })" :disabled="busy">当前目录仅接收元数据</button>
        <button class="secondary" @click="workspace('policy', { directory, download: true })" :disabled="busy">当前目录下载内容</button>
      </div>
      <p>{{ status.metadataReady ? '已接收索引' : '索引待同步' }} · {{ status.contentReady ? '所选内容齐备' : '内容待下载' }} · 待处理 {{ status.pending }}</p>
      <small v-if="status.tombstones && (status.tombstones.pending || status.tombstones.collected)">
        删除记录 · 等待清理 {{ status.tombstones.pending }} · 已清理 {{ status.tombstones.collected }}
      </small>
      <ul><li v-for="item in status.entries.filter(row => row.contentState === 'notDownloaded').slice(0, 100)" :key="item.id">
        {{ item.path }} <button class="secondary" @click="workspace('sync', { entryId: item.id })" :disabled="busy || !peer">下载</button>
      </li></ul>
      <details v-if="peer && status.entries.some(row => row.contentState === 'available')">
        <summary>释放本机副本</summary>
        <ul><li v-for="item in status.entries.filter(row => row.contentState === 'available').slice(0, 100)" :key="item.id">
          {{ item.path }} <button class="secondary" :disabled="busy"
                                  @click="workspace('evict', { entryId: item.id })">确认对端保留后释放</button>
        </li></ul>
      </details>
      <details v-if="status.conflicts.length" open><summary>冲突（{{ status.conflicts.length }}）</summary>
        <article v-for="conflict in status.conflicts" :key="conflict.id">
          {{ conflict.path || conflict.property }}
          <div v-for="candidate in conflict.candidates" :key="candidate.id">
            <pre>{{ candidate.value }}</pre>
            <button class="secondary" :disabled="busy" @click="workspace('resolve', { conflictId: conflict.id, candidate: candidate.id })">采用此版本</button>
          </div>
        </article>
      </details>
    </template>
  </section>
</template>
