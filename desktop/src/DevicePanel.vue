<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { bridge } from './bridge'
import Icon from './Icon.vue'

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
      <span class="sync-glyph sync-glyph--hero"><Icon name="device" /></span>
      <div>
        <h2>设备同步</h2>
        <p>管理设备连接、空间共享与本地副本</p>
      </div>
      <button class="secondary sync-refresh" type="button" :disabled="busy" @click="run(refresh)">
        <Icon name="refresh" /> 刷新
      </button>
    </div>
    <p v-if="error" class="sync-message sync-message--error" role="alert"><Icon name="alert" />{{ error }}</p>
    <p v-if="notice" class="sync-message" role="status"><Icon name="check" />{{ notice }}</p>

    <div class="sync-overview">
      <section class="sync-card" aria-labelledby="paired-devices">
        <div class="sync-card-heading">
          <span class="sync-glyph"><Icon name="link" /></span>
          <h3 id="paired-devices">配对设备</h3>
          <span v-if="device" class="sync-badge">{{ device.peers.length }} 台</span>
        </div>
        <template v-if="device?.peers.length">
          <label class="sync-field">
            设备
            <select v-model="peer" :disabled="busy">
              <option v-for="item in device.peers" :key="item.deviceId" :value="item.deviceId">
                {{ item.host }}:{{ item.port }} · {{ item.deviceId.slice(0, 12) }}
              </option>
            </select>
          </label>
          <div class="sync-actions">
            <button type="button" :disabled="busy || !peer"
                    @click="run(async () => { remoteSpaces = await send<string[]>('spaces', { deviceId: peer }); remoteChecked = true })">
              <Icon name="folder" /> 查看可加入的空间
            </button>
            <button type="button" class="secondary" :disabled="busy || !peer"
                    @click="run(async () => { await send('unpair', { deviceId: peer }); await refresh() })">解除配对</button>
          </div>
          <div v-if="remoteChecked" class="sync-results">
            <p v-if="!remoteSpaces.length" class="sync-muted">该设备没有可加入的空间。</p>
            <template v-else>
              <p class="sync-muted">曾被撤权的空间需选择新的空目录，旧目录中的文件会保留。</p>
              <ul class="sync-list">
                <li v-for="space in remoteSpaces" :key="space">
                  <code>{{ space }}</code>
                  <button class="secondary" type="button" :disabled="busy" @click="join(space)">选择本地文件夹加入</button>
                </li>
              </ul>
            </template>
          </div>
        </template>
        <p v-else class="sync-empty">{{ device ? '尚未配对设备。配对后即可共享空间。' : busy ? '正在读取设备信息…' : '设备信息不可用。' }}</p>

        <details class="sync-disclosure">
          <summary><Icon name="plus" /> 手动配对 <Icon name="chevron-down" class="summary-chevron" /></summary>
          <div class="sync-disclosure-body">
            <button class="secondary" type="button" :disabled="busy"
                    @click="run(async () => { discovered = await send<Peer[]>('discover'); if (!discovered.length) notice = '未找到可发现的局域网设备。' })">
              <Icon name="search" /> 查找局域网设备
            </button>
            <ul v-if="discovered.length" class="sync-list discovered-list">
              <li v-for="item in discovered" :key="item.deviceId">
                <code :title="item.deviceId">{{ item.deviceId }}</code>
                <button class="secondary" type="button" @click="host = item.host; port = item.port">{{ item.host }}:{{ item.port }}</button>
              </li>
            </ul>
            <form class="sync-form" @submit.prevent="pair">
              <label class="sync-field">对端地址 <input v-model="host" required></label>
              <label class="sync-field">端口 <input v-model.number="port" type="number" min="1" max="65535" required></label>
              <label class="sync-field sync-span">核对后的指纹 <input v-model="fingerprint" required spellcheck="false"></label>
              <label class="sync-field sync-span">对端 PEM 证书 <textarea v-model="certificate" rows="3" required spellcheck="false"></textarea></label>
              <div class="sync-actions sync-span"><button :disabled="busy">信任并配对</button></div>
            </form>
          </div>
        </details>
      </section>

      <section class="sync-card" aria-labelledby="local-device">
        <div class="sync-card-heading">
          <span class="sync-glyph"><Icon name="device" /></span>
          <h3 id="local-device">本机连接</h3>
          <span v-if="standalone" class="sync-badge sync-badge--ready">正在监听</span>
        </div>
        <div v-if="standalone" class="sync-address" role="status"><span>监听地址</span><code>{{ standalone }}</code></div>
        <form class="sync-form" @submit.prevent="listen">
          <label class="sync-field">监听地址 <input v-model="listenHost" required></label>
          <label class="sync-field">端口 <input v-model.number="listenPort" type="number" min="0" max="65535" required></label>
          <label class="sync-check sync-span"><input v-model="advertise" type="checkbox">允许同一局域网发现</label>
          <div class="sync-actions sync-span">
            <button :disabled="busy">启动监听</button>
            <button v-if="standalone" type="button" class="secondary" :disabled="busy"
                    @click="run(async () => { await send('stop'); standalone = '' })">停止</button>
          </div>
        </form>
        <details v-if="device" class="sync-disclosure">
          <summary><Icon name="shield" /> 本机证书与设备指纹 <Icon name="chevron-down" class="summary-chevron" /></summary>
          <div class="sync-disclosure-body">
            <label class="sync-field">设备指纹 <input :value="device.deviceId" readonly></label>
            <label class="sync-field">证书 <textarea :value="device.certificate" rows="4" readonly></textarea></label>
          </div>
        </details>
      </section>
    </div>

    <section v-if="workspaceId" class="sync-card" aria-labelledby="workspace-sync">
      <div class="sync-card-heading">
        <span class="sync-glyph"><Icon name="cloud" /></span>
        <div>
          <h3 id="workspace-sync">当前空间</h3>
          <p class="sync-muted sync-path" :title="directory">{{ directory || '工作空间根目录' }}</p>
        </div>
      </div>
      <dl v-if="status" class="sync-metrics">
        <div><dt>索引</dt><dd>{{ status.metadataReady ? '已接收索引' : '索引待同步' }}</dd></div>
        <div><dt>离线内容</dt><dd>{{ status.contentReady ? '所选内容齐备' : '内容待下载' }}</dd></div>
        <div><dt>待处理</dt><dd>{{ status.pending }} 项</dd></div>
      </dl>
      <div v-if="device?.peers.length" class="sync-actions sync-workspace-actions">
        <button type="button" :disabled="busy || !peer" @click="workspace('sync')"><Icon name="refresh" /> 立即同步</button>
        <button type="button" class="secondary" :disabled="busy || !peer" @click="workspace('share')">共享当前空间</button>
        <button type="button" class="secondary sync-danger" :disabled="busy || !peer" @click="workspace('revoke')">撤销此空间授权</button>
      </div>
      <template v-if="status">
        <details class="sync-disclosure">
          <summary><Icon name="settings" /> 当前目录接收策略 <Icon name="chevron-down" class="summary-chevron" /></summary>
          <div class="sync-actions sync-disclosure-body">
            <button type="button" class="secondary" @click="workspace('policy', { directory, download: false })"
                    :disabled="busy">当前目录仅接收元数据</button>
            <button type="button" class="secondary" @click="workspace('policy', { directory, download: true })"
                    :disabled="busy">当前目录下载内容</button>
          </div>
        </details>
        <small v-if="status.tombstones && (status.tombstones.pending || status.tombstones.collected)" class="sync-cleanup">
          删除记录 · 等待清理 {{ status.tombstones.pending }} · 已清理 {{ status.tombstones.collected }}
        </small>
        <details v-if="pendingFiles.length" class="sync-disclosure">
          <summary><Icon name="download" /> 待下载内容 <span class="sync-badge">{{ pendingFiles.length }} 项</span>
            <Icon name="chevron-down" class="summary-chevron" />
          </summary>
          <ul class="sync-list sync-disclosure-body">
            <li v-for="item in pendingFiles.slice(0, 100)" :key="item.id">
              <span class="sync-path">{{ item.path }}</span>
              <button type="button" class="secondary" :disabled="busy || !peer" @click="workspace('sync', { entryId: item.id })">下载</button>
            </li>
          </ul>
        </details>
        <details v-if="peer && localCopies.length" class="sync-disclosure">
          <summary><Icon name="device" /> 释放本机副本 <Icon name="chevron-down" class="summary-chevron" /></summary>
          <ul class="sync-list sync-disclosure-body">
            <li v-for="item in localCopies" :key="item.id">
              <span class="sync-path">{{ item.path }}</span>
              <button type="button" class="secondary" :disabled="busy"
                      @click="workspace('evict', { entryId: item.id })">确认对端保留后释放</button>
            </li>
          </ul>
        </details>
        <details v-if="status.conflicts.length" class="sync-disclosure sync-conflicts" open>
          <summary><Icon name="alert" /> 冲突（{{ status.conflicts.length }}） <Icon name="chevron-down" class="summary-chevron" /></summary>
          <div class="sync-disclosure-body">
            <article v-for="conflict in status.conflicts" :key="conflict.id" class="conflict-item">
              <h4>{{ conflict.path || conflict.property }}</h4>
              <div class="conflict-choices">
                <div v-for="candidate in conflict.candidates" :key="candidate.id" class="conflict-version">
                  <pre>{{ candidate.value }}</pre>
                  <button class="secondary" type="button" :disabled="busy"
                          @click="workspace('resolve', { conflictId: conflict.id, candidate: candidate.id })">采用此版本</button>
                </div>
              </div>
            </article>
          </div>
        </details>
      </template>
    </section>
    <p v-else class="sync-empty sync-no-space"><Icon name="folder" /> 选择工作空间后可管理该空间的同步。</p>
  </section>
</template>

<style scoped>
.sync-view { display: grid; gap: 16px; color: var(--ink, #18312f); min-width: 0; }
.sync-heading, .sync-card-heading, .sync-address, .sync-message, .sync-actions { display: flex; align-items: center; gap: 10px; }
.sync-heading { gap: 13px; margin-bottom: 4px; min-height: 54px; }
.sync-heading h2, .sync-card-heading h3, .conflict-item h4 { margin: 0; }
.sync-heading h2 { font-size: 1.55rem; letter-spacing: -.025em; line-height: 1.2; }
.sync-heading p { margin: 4px 0 0; color: var(--muted, #52615f); font-size: .84rem; }
.sync-heading > div { flex: 1; }
.sync-refresh { flex: 0 0 auto; }
.sync-glyph {
  display: inline-grid; place-items: center; flex: 0 0 auto; width: 34px; height: 34px;
  border-radius: 9px; color: var(--accent-ink, #116558); background: var(--accent-soft, #dff3e9);
}
.sync-glyph--hero { width: 46px; height: 46px; border-radius: 12px; }
.sync-glyph :deep(svg) { width: 17px; height: 17px; }
.sync-glyph--hero :deep(svg) { width: 23px; height: 23px; }
.sync-overview { display: grid; gap: 14px; grid-template-columns: repeat(auto-fit, minmax(min(100%, 18.5rem), 1fr)); align-items: start; }
.sync-card {
  min-width: 0; display: grid; align-content: start; gap: 14px; padding: 17px;
  border-radius: 12px; border: 1px solid var(--line, #dfe8e4); background: var(--surface, #fff);
}
.sync-card-heading { align-items: center; min-width: 0; }
.sync-card-heading h3 { flex: 1; font-size: 1.02rem; }
.sync-card-heading p { margin: 2px 0 0; }
.sync-badge, .sync-cleanup, .sync-address, .sync-muted, .sync-empty { color: var(--muted, #52615f); font-size: .8rem; }
.sync-badge { flex: 0 0 auto; padding: 3px 8px; border-radius: 999px; background: var(--tint, #edf3ef); }
.sync-badge--ready, .sync-message { color: var(--accent-ink, #116558); background: var(--accent-soft, #dff3e9); }
.sync-empty { margin: 0; padding: 11px 12px; border-radius: 8px; background: var(--tint, #edf3ef); }
.sync-no-space { display: flex; align-items: center; gap: 8px; }
.sync-address { justify-content: space-between; flex-wrap: wrap; border-radius: 7px; padding: 8px 10px; background: var(--tint, #edf3ef); }
.sync-path, code { overflow-wrap: anywhere; }
code { font-size: .75rem; }
.sync-field { display: grid; gap: 5px; font-size: .8rem; font-weight: 600; min-width: 0; }
.sync-field input, .sync-field textarea, .sync-field select { width: 100%; box-sizing: border-box; min-width: 0; font-weight: 400; }
.sync-field textarea { resize: vertical; }
.sync-form { display: grid; grid-template-columns: minmax(0, 2fr) minmax(0, 1fr); gap: 11px 9px; }
.sync-span { grid-column: 1 / -1; }
.sync-check { display: flex; gap: 8px; align-items: center; font-size: .8rem; }
.sync-check input { margin: 0; }
.sync-actions { flex-wrap: wrap; gap: 7px; }
.sync-actions > button, .sync-refresh { display: inline-flex; align-items: center; gap: 6px; }
.sync-actions :deep(svg), .sync-refresh :deep(svg), .sync-disclosure summary :deep(svg), .sync-no-space :deep(svg) { width: 15px; height: 15px; flex: 0 0 auto; }
.sync-message { margin: 0; padding: 9px 12px; border-radius: 8px; font-size: .84rem; }
.sync-message :deep(svg) { width: 16px; height: 16px; flex: 0 0 auto; }
.sync-message--error { color: var(--danger, #a63035); background: var(--surface, #fff); border: 1px solid currentColor; }
.sync-disclosure { min-width: 0; border-top: 1px solid var(--line, #dfe8e4); }
.sync-disclosure summary {
  display: flex; align-items: center; gap: 8px; min-height: 40px; cursor: pointer;
  font-size: .83rem; font-weight: 600; list-style: none;
}
.sync-disclosure summary::-webkit-details-marker { display: none; }
.sync-disclosure summary .summary-chevron { margin-left: auto; color: var(--muted, #52615f); }
.sync-disclosure[open] > summary .summary-chevron { transform: rotate(180deg); }
.sync-disclosure-body { padding: 6px 0 3px; }
.sync-disclosure-body:not(.sync-actions) { display: grid; gap: 10px; }
.sync-disclosure-body > button { justify-self: start; }
.sync-results .sync-muted { margin: 0 0 8px; }
.sync-list { list-style: none; margin: 0; }
.sync-list li { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 7px; padding: 6px 0; }
.sync-list li + li { border-top: 1px solid var(--line, #dfe8e4); }
.sync-list li > :first-child { flex: 1 1 7rem; min-width: 0; font-size: .82rem; }
.sync-metrics { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin: 0; }
.sync-metrics > div { padding: 10px 9px; min-width: 0; border-radius: 8px; background: var(--tint, #edf3ef); }
.sync-metrics dt { font-size: .74rem; color: var(--muted, #52615f); }
.sync-metrics dd { margin: 3px 0 0; font-size: .86rem; font-weight: 600; }
.sync-danger, .sync-conflicts > summary { color: var(--danger, #a63035); }
.conflict-item { background: var(--tint, #edf3ef); padding: 10px; border-radius: 8px; overflow-wrap: anywhere; }
.conflict-choices { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 13rem), 1fr)); gap: 8px; margin-top: 7px; }
.conflict-version { display: grid; gap: 6px; min-width: 0; align-content: start; padding: 8px; background: var(--surface, #fff); border-radius: 6px; }
.conflict-version pre { margin: 0; max-height: 8rem; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; }
.conflict-version button { justify-self: start; }
@media (max-width: 480px) { .sync-card { padding: 13px; } .sync-heading h2 { font-size: 1.28rem; } }
</style>
