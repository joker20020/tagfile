<script setup lang="ts">
import SectionPanel from '@/components/desktop/SectionPanel.vue'
import Choice from '@/components/desktop/Choice.vue'
import CheckField from '@/components/desktop/CheckField.vue'
import Notice from '@/components/desktop/Notice.vue'
import Disclosure from '@/components/desktop/Disclosure.vue'
import WorkspacePicker from '@/components/desktop/WorkspacePicker.vue'
import { Accordion } from '@/components/ui/accordion'
import { SelectItem } from '@/components/ui/select'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import {
  Network as Connection,
  Download,
  FolderOpen as FolderOpened,
  Link,
  Lock,
  Monitor,
  Plus,
  RefreshCw as Refresh,
  Search,
  Settings2 as Setting,
  TriangleAlert as Warning,
} from '@lucide/vue'
import { integrationAction, workspaceCommand } from '../services/workspace'
import { notify } from '../services/notify'

interface Peer {
  deviceId: string
  host: string
  port: number
  relay?: boolean
}
interface RelayState {
  configured: boolean
  connected: boolean
  url: string
  caFile: string
  error: string | null
}
interface Device {
  deviceId: string
  certificate: string
  peers: Peer[]
  relay: RelayState
}
interface Space {
  id: string
  path: string
  name: string
  directory: string
  available: boolean
  rejoin?: boolean
}
interface Conflict {
  id: string
  path?: string
  candidates?: { id: string; value: unknown }[]
  property?: string
}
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
const showPassword = ref(false)
const mode = ref<'lan' | 'relay'>('lan')
const useRelay = computed(() => mode.value === 'relay')
const peers = computed(() => device.value?.peers.filter((item) => !!item.relay === useRelay.value) ?? [])
const selectedId = ref('')
const selected = computed(() => props.workspaces.find((space) => space.id === selectedId.value))
const directory = ref('')
const selectedPath = ref('')
const online = computed(() => !!selected.value?.available && selected.value.path === selectedPath.value)
const modes = [
  { label: '局域网', value: 'lan' },
  { label: '中继', value: 'relay' },
] as const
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
const pendingFiles = computed(
  () => status.value?.entries.filter((row) => row.contentState === 'notDownloaded') ?? [],
)
const localCopies = computed(
  () => status.value?.entries.filter((row) => row.contentState === 'available').slice(0, 100) ?? [],
)

async function send<T>(action: string, values: Record<string, unknown> = {}, space = false): Promise<T> {
  return integrationAction<T>('sync', action, values, space ? selectedId.value : undefined)
}

async function run(work: () => Promise<void>, error = '同步操作未完成。请核对设备证书、网络地址和空间授权。') {
  if (busy.value) return
  busy.value = true
  try {
    await work()
  } catch {
    notify('error', error)
  } finally {
    busy.value = false
  }
}

function selectPeer() {
  if (!peers.value.some((item) => item.deviceId === peer.value)) peer.value = peers.value[0]?.deviceId ?? ''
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
    const first =
      props.workspaces.find((s) => s.available && s.id === props.workspaceId) ??
      props.workspaces.find((s) => s.available)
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
      certificate: certificate.value,
      fingerprint: fingerprint.value.trim(),
      host: host.value,
      port: port.value,
      relay: useRelay.value,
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
      url: relayUrl.value.trim(),
      token: relayToken.value.trim() || undefined,
      caFile: relayCaFile.value.trim() || undefined,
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
    const result = await send<{ host: string; port: number }>('listen', {
      host: listenHost.value,
      port: listenPort.value,
      advertise: advertise.value,
    })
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

watch(peer, () => {
  remoteSpaces.value = []
  remoteChecked.value = false
})
watch(mode, () => {
  fingerprint.value = certificate.value = host.value = ''
  port.value = 0
  discovered.value = []
  localSections.value = []
  selectPeer()
})
watch(
  [() => selected.value?.available, () => selected.value?.path, busy],
  ([available, path], [wasAvailable, oldPath]) => {
    if (busy.value || !selectedId.value) return
    if (!available) {
      status.value = null
      directory.value = ''
      if (!selected.value) selectedId.value = ''
    } else if (!wasAvailable || path !== oldPath) {
      void run(() => selectSpace(selectedId.value))
    }
  },
)
let relayPoll: number | undefined
onMounted(() => {
  void run(refresh)
  relayPoll = window.setInterval(() => {
    if (busy.value || !device.value?.relay.configured) return
    void send<RelayState>('relayStatus')
      .then((relay) => {
        if (!busy.value && device.value?.relay.configured) device.value.relay = relay
      })
      .catch(() => {})
  }, 4000)
})
onUnmounted(() => window.clearInterval(relayPoll))
</script>

<template>
  <section class="sync-view" aria-label="设备同步" :aria-busy="busy">
    <div class="sync-heading">
      <span class="glyph text-primary large" aria-hidden="true"><Connection /></span>
      <div>
        <h2>设备同步</h2>
        <span class="text-muted-foreground">选择同步方式、工作空间和对端设备</span>
      </div>
      <div class="segments sync-mode" role="group" aria-label="同步方式">
        <button
          v-for="item in modes"
          :key="item.value"
          :disabled="busy"
          :aria-pressed="mode === item.value"
          @click="mode = item.value"
        >
          {{ item.label }}
        </button>
      </div>
      <Button
        type="button"
        size="sm"
        variant="outline"
        :disabled="busy"
        @click="
          run(async () => {
            await refreshSpaces()
            await refresh()
          })
        "
      >
        <Refresh />
        刷新
      </Button>
    </div>
    <SectionPanel>
      <div class="sync-stack">
        <form @submit.prevent class="sync-targets">
          <div class="field">
            <span class="field-label">同步空间</span>
            <div class="field-control">
              <WorkspacePicker
                class="sync-space"
                :spaces="workspaces"
                :value="selectedId"
                :disabled="busy"
                @select="run(() => selectSpace($event), '空间不可用，请检查文件夹是否在线。')"
              />
              <Button type="button" size="sm" variant="outline" :disabled="busy" @click="join()">
                <FolderOpened />
                选择文件夹
              </Button>
            </div>
          </div>
          <div class="field">
            <span class="field-label">{{ useRelay ? '中继设备' : '局域网设备' }}</span>
            <div class="field-control">
              <Choice :aria-label="useRelay ? '中继设备' : '局域网设备'"
                v-model="peer"
                :disabled="busy || !peers.length"
                :placeholder="peers.length ? '选择设备' : '请先在下方配对设备'"
              >
                <SelectItem
                  v-for="item in peers"
                  :key="item.deviceId"
                  :value="item.deviceId"
                  :title="item.deviceId"
                >
                  {{ (useRelay ? '中继' : item.host + ':' + item.port) + ' · ' + item.deviceId.slice(0, 12) }}
                </SelectItem>
              </Choice>
            </div>
          </div>
        </form>
        <span v-if="selected" class="text-muted-foreground sync-path">{{ selected.path }}</span>
        <Notice
          v-if="selected && !selected.available"
          title="此空间已离线。请重新连接设备或切换空间。"
          tone="warning"
        />
        <div class="flex items-center flex-wrap gap-2">
          <Button
            type="button"
            size="sm"
            variant="default"
            :disabled="busy || !online || !status || !peer"
            @click="workspace('sync')"
          >
            <Refresh />
            立即同步
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            :disabled="busy || !online || !status || !peer"
            @click="workspace('share')"
          >
            共享此空间
          </Button>
          <Button
            class="text-destructive"
            type="button"
            size="sm"
            variant="ghost"
            :disabled="busy || !online || !status || !peer"
            @click="workspace('revoke')"
          >
            撤销共享
          </Button>
        </div>
      </div>
    </SectionPanel>

    <SectionPanel class="connection-card">
      <template #header>
        <div class="sync-card-heading">
          <span class="glyph"><Link /></span>
          <h3>{{ useRelay ? '中继连接' : '局域网连接' }}</h3>
          <Badge variant="secondary" v-if="useRelay" :data-tone="device?.relay.connected ? 'success' : 'info'">
            {{
              device?.relay.connected
                ? '已连接'
                : device?.relay.error
                  ? '连接异常'
                  : device?.relay.configured
                    ? '正在连接'
                    : '未配置'
            }}
          </Badge>
          <Badge variant="secondary" v-else :data-tone="standalone ? 'success' : 'info'">
            {{ standalone || '未启动监听' }}
          </Badge>
        </div>
      </template>
      <Accordion type="multiple" v-if="device" v-model="localSections">
        <Disclosure v-if="!useRelay" value="listen" title="本机监听与发现">
          <form class="sync-form" @submit.prevent="listen">
            <div class="field">
              <span class="field-label">监听地址</span>
              <div class="field-control"><Input aria-label="监听地址" v-model="listenHost" required /></div>
            </div>
            <div class="field">
              <span class="field-label">端口</span>
              <div class="field-control">
                <Input aria-label="端口" v-model.number="listenPort" type="number" min="0" max="65535" required />
              </div>
            </div>
            <CheckField v-model="advertise" class="sync-span">允许同一局域网发现</CheckField>
            <div class="flex items-center flex-wrap gap-2 sync-span">
              <Button type="submit" size="sm" variant="default" :disabled="busy">启动监听</Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                v-if="standalone"
                :disabled="busy"
                @click="
                  run(async () => {
                    await send('stop')
                    standalone = ''
                  })
                "
              >
                停止
              </Button>
            </div>
          </form>
        </Disclosure>
        <Disclosure v-else value="relay" title="中继服务器设置">
          <form class="sync-form" @submit.prevent="configureRelay">
            <Notice v-if="device.relay.error" :title="device.relay.error" class="sync-span" tone="warning" />
            <div class="field sync-span">
              <span class="field-label">中继地址</span>
              <div class="field-control">
                <Input aria-label="中继地址" v-model="relayUrl" placeholder="tls://relay.example.com:7443" required spellcheck="false" />
              </div>
            </div>
            <div class="field sync-span">
              <span class="field-label">中继密钥</span>
              <div class="field-control">
                <Input aria-label="中继密钥"
                  v-model="relayToken"
                  :type="showPassword ? 'text' : 'password'"
                  autocomplete="off"
                  :placeholder="device.relay.configured ? '留空保留现有密钥' : '输入部署时生成的密钥'"
                />
                <Button
                  variant="ghost"
                  type="button"
                  :aria-pressed="showPassword"
                  @click="showPassword = !showPassword"
                >
                  {{ showPassword ? '隐藏' : '显示' }}
                </Button>
              </div>
            </div>
            <div class="field sync-span">
              <span class="field-label">自签证书的 CA 文件路径（可选）</span>
              <div class="field-control">
                <div class="flex gap-2 w-full min-w-0">
                  <Input :model-value="relayCaFile" readonly placeholder="默认使用系统证书" />
                  <Button type="button" size="sm" variant="outline" :disabled="busy" @click="pickCA">
                    <FolderOpened />
                    选择文件
                  </Button>
                </div>
                <Button
                  class="px-1.5 h-7"
                  type="button"
                  size="sm"
                  variant="ghost"
                  v-if="relayCaFile"
                  :disabled="busy"
                  @click="relayCaFile = ''"
                >
                  清除选择
                </Button>
              </div>
            </div>
            <div class="flex items-center flex-wrap gap-2 sync-span">
              <Button type="submit" size="sm" variant="default" :disabled="busy">连接中继</Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                v-if="device.relay.configured"
                :disabled="busy"
                @click="disableRelay"
              >
                断开并移除设置
              </Button>
            </div>
          </form>
        </Disclosure>
        <Disclosure value="identity" title="本机证书与设备指纹">
          <template #title>
            <span class="collapse-title">
              <span class="glyph" aria-hidden="true"><Lock /></span>
              本机证书与设备指纹
            </span>
          </template>
          <form>
            <div class="field">
              <span class="field-label">设备指纹</span>
              <div class="field-control"><Input aria-label="设备指纹" :model-value="device.deviceId" readonly /></div>
            </div>
            <div class="field">
              <span class="field-label">证书</span>
              <div class="field-control"><Textarea aria-label="证书" :model-value="device.certificate" :rows="4" readonly /></div>
            </div>
          </form>
        </Disclosure>
        <Disclosure value="pair" title="手动配对">
          <template #title>
            <span class="collapse-title">
              <span class="glyph" aria-hidden="true"><Plus /></span>
              {{ useRelay ? '配对中继设备' : '发现或配对局域网设备' }}
            </span>
          </template>
          <div class="sync-stack">
            <div v-if="!useRelay">
              <Button
                type="button"
                size="sm"
                variant="outline"
                :disabled="busy"
                @click="
                  run(async () => {
                    discovered = await send<Peer[]>('discover')
                    if (!discovered.length) notify('info', '未找到可发现的局域网设备。')
                  })
                "
              >
                <Search />
                查找局域网设备
              </Button>
            </div>
            <ul v-if="!useRelay && discovered.length" class="sync-list">
              <li v-for="item in discovered" :key="item.deviceId">
                <code :title="item.deviceId">{{ item.deviceId }}</code>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  @click="
                    host = item.host;
                    port = item.port;
                    fingerprint = ''
                  "
                >
                  {{ item.host }}:{{ item.port }}
                </Button>
              </li>
            </ul>
            <form class="sync-form" @submit.prevent="pair">
              <div class="field" v-if="!useRelay">
                <span class="field-label">对端地址</span>
                <div class="field-control"><Input aria-label="对端地址" v-model="host" required /></div>
              </div>
              <div class="field" v-if="!useRelay">
                <span class="field-label">端口</span>
                <div class="field-control">
                  <Input aria-label="端口" v-model.number="port" type="number" min="1" max="65535" required />
                </div>
              </div>
              <Notice
                v-else
                class="sync-span"
                title="两台设备需连接同一个中继。请通过可信渠道交换证书并核对指纹。"
                tone="info"
              />
              <div class="field sync-span">
                <span class="field-label">核对后的指纹</span>
                <div class="field-control"><Input aria-label="核对后的指纹" v-model="fingerprint" required spellcheck="false" /></div>
              </div>
              <div class="field sync-span">
                <span class="field-label">对端 PEM 证书</span>
                <div class="field-control">
                  <Textarea aria-label="对端 PEM 证书" v-model="certificate" :rows="3" required spellcheck="false" />
                </div>
              </div>
              <div class="sync-span">
                <Button type="submit" size="sm" variant="default" :disabled="busy">信任并配对</Button>
              </div>
            </form>
          </div>
        </Disclosure>
      </Accordion>
      <template v-if="peer">
        <div class="flex items-center flex-wrap gap-2 sync-results">
          <Button
            type="button"
            size="sm"
            variant="outline"
            :disabled="busy || !peer"
            @click="
              run(async () => {
                remoteSpaces = await send<string[]>('spaces', { deviceId: peer })
                remoteChecked = true
              })
            "
          >
            <FolderOpened />
            查看可加入的空间
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            :disabled="busy || !peer"
            @click="
              run(async () => {
                await send('unpair', { deviceId: peer })
                await refresh()
              })
            "
          >
            解除配对
          </Button>
        </div>
        <div v-if="remoteChecked" class="sync-results">
          <span class="text-muted-foreground" v-if="!remoteSpaces.length">该设备没有可加入的空间。</span>
          <template v-else>
            <Notice title="曾被撤权的空间需选择新的空目录，旧目录中的文件会保留。" tone="info" />
            <ul class="sync-list">
              <li v-for="space in remoteSpaces" :key="space">
                <code>{{ space }}</code>
                <Button type="button" size="sm" variant="outline" :disabled="busy" @click="join(space)">
                  选择本地文件夹加入
                </Button>
              </li>
            </ul>
          </template>
        </div>
      </template>
    </SectionPanel>

    <SectionPanel v-if="online && status" aria-labelledby="workspace-sync">
      <template #header>
        <div class="sync-card-heading">
          <span class="glyph"><FolderOpened /></span>
          <h3 id="workspace-sync">同步状态与接收策略 · {{ selected?.name }}</h3>
        </div>
      </template>
      <div class="sync-stack">
        <dl class="facts" v-if="status">
          <div>
            <dt>索引</dt>
            <dd>{{ status.metadataReady ? '已接收索引' : '索引待同步' }}</dd>
          </div>
          <div>
            <dt>离线内容</dt>
            <dd>{{ status.contentReady ? '所选内容齐备' : '内容待下载' }}</dd>
          </div>
          <div>
            <dt>待处理</dt>
            <dd>{{ status.pending }} 项</dd>
          </div>
        </dl>
        <template v-if="status">
          <span
            class="text-muted-foreground"
            v-if="status.tombstones && (status.tombstones.pending || status.tombstones.collected)"
          >
            删除记录 · 等待清理 {{ status.tombstones.pending }} · 已清理 {{ status.tombstones.collected }}
          </span>
          <Accordion type="multiple" v-model="workspaceSections">
            <Disclosure value="policy" title="选择性同步">
              <template #title>
                <span class="collapse-title">
                  <span class="glyph" aria-hidden="true"><Setting /></span>
                  选择性同步
                </span>
              </template>
              <div class="flex gap-2 w-full min-w-0 sync-address">
                <Input :model-value="directory || '整个工作空间'" readonly aria-label="接收目录" />
                <Button type="button" size="sm" variant="outline" :disabled="busy" @click="pickDirectory">
                  <FolderOpened />
                  选择目录
                </Button>
              </div>
              <div class="flex items-center flex-wrap gap-2">
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  v-if="directory"
                  :disabled="busy"
                  @click="directory = ''"
                >
                  返回根目录
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  :disabled="busy"
                  @click="workspace('policy', { directory, download: false })"
                >
                  仅接收元数据
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  :disabled="busy"
                  @click="workspace('policy', { directory, download: true })"
                >
                  下载文件内容
                </Button>
              </div>
            </Disclosure>
            <Disclosure v-if="pendingFiles.length" value="downloads" title="待下载内容">
              <template #title>
                <span class="collapse-title">
                  <span class="glyph" aria-hidden="true"><Download /></span>
                  待下载内容
                  <Badge variant="secondary" data-tone="info">{{ pendingFiles.length }} 项</Badge>
                </span>
              </template>
              <ul class="sync-list">
                <li v-for="item in pendingFiles.slice(0, 100)" :key="item.id">
                  <span class="sync-path">{{ item.path }}</span>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    :disabled="busy || !peer"
                    @click="workspace('sync', { entryId: item.id })"
                  >
                    下载
                  </Button>
                </li>
              </ul>
            </Disclosure>
            <Disclosure v-if="peer && localCopies.length" value="copies" title="释放本机副本">
              <template #title>
                <span class="collapse-title">
                  <span class="glyph" aria-hidden="true"><Monitor /></span>
                  释放本机副本
                </span>
              </template>
              <ul class="sync-list">
                <li v-for="item in localCopies" :key="item.id">
                  <span class="sync-path">{{ item.path }}</span>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    :disabled="busy"
                    @click="workspace('evict', { entryId: item.id })"
                  >
                    确认对端保留后释放
                  </Button>
                </li>
              </ul>
            </Disclosure>
            <Disclosure
              v-if="status.conflicts.length"
              value="conflicts"
              :title="'冲突（' + status.conflicts.length + '）'"
            >
              <template #title>
                <span class="collapse-title">
                  <span class="glyph text-destructive" aria-hidden="true"><Warning /></span>
                  冲突（{{ status.conflicts.length }}）
                </span>
              </template>
              <div class="sync-stack">
                <article v-for="conflict in status.conflicts" :key="conflict.id">
                  <h4>{{ conflict.path || conflict.property }}</h4>
                  <div class="conflict-choices">
                    <SectionPanel v-for="candidate in conflict.candidates" :key="candidate.id">
                      <pre>{{ candidate.value }}</pre>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        :disabled="busy"
                        @click="workspace('resolve', { conflictId: conflict.id, candidate: candidate.id })"
                      >
                        采用此版本
                      </Button>
                    </SectionPanel>
                  </div>
                </article>
              </div>
            </Disclosure>
          </Accordion>
        </template>
      </div>
    </SectionPanel>
  </section>
</template>

<style scoped>
.sync-view {
  --section-padding: 16px;
  max-width: 900px;
  margin-inline: auto;
}
.sync-targets {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 280px), 1fr));
  gap: 14px;
}
.sync-targets :deep(.field) {
  margin: 0;
  min-width: 0;
}
.sync-targets :deep(.field-control) {
  gap: 8px;
}
.sync-targets [data-slot='select-trigger'] {
  flex: 1;
  min-width: 100px;
}
.sync-mode {
  flex: none;
}
.sync-heading {
  flex-wrap: wrap;
}
.connection-card [data-slot='accordion'] {
  border-top: 0;
}
.connection-card :deep([data-slot='accordion-trigger']) {
  font-weight: 500;
}
.sync-card-heading h3 {
  overflow-wrap: anywhere;
}
.sync-view,
.sync-stack,
.sync-results {
  display: grid;
  gap: 12px;
  min-width: 0;
  grid-template-columns: minmax(0, 1fr);
}
.sync-heading,
.sync-card-heading,
.collapse-title {
  display: flex;
  align-items: center;
  gap: 9px;
}
.sync-heading {
  padding-block: 4px;
}
.sync-heading > div:first-of-type,
.sync-card-heading h3 {
  flex: 1;
}
.sync-heading h2,
.sync-card-heading h3,
.sync-stack h4 {
  margin: 0;
}
.sync-heading h2 {
  font-size: 1.4rem;
}
.sync-card-heading h3 {
  font-size: 1rem;
}
.sync-card-heading > .glyph,
.collapse-title > .glyph {
  color: var(--primary);
}
.conflict-choices {
  display: grid;
  gap: 8px;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 12em), 1fr));
  margin-top: 7px;
}
.conflict-choices :deep([data-slot='card-content']) {
  height: 100%;
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  align-items: start;
}
.conflict-choices button {
  margin-top: auto;
}
.sync-results {
  margin-top: 12px;
}
.sync-address {
  margin-bottom: 12px;
}
.sync-form {
  display: grid;
  grid-template-columns: minmax(0, 2fr) minmax(0, 1fr);
  gap: 10px;
}
.sync-form :deep(.field) {
  margin: 0;
  min-width: 0;
}
.sync-span {
  grid-column: 1 / -1;
}
.sync-list {
  list-style: none;
  margin: 0;
  padding: 0;
}
.sync-list li {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 0;
}
.sync-list li + li {
  border-top: 1px solid var(--border);
}
.sync-list li > :first-child {
  flex: 1 1 7rem;
  min-width: 0;
}
.sync-path,
code,
pre {
  overflow-wrap: anywhere;
}
pre {
  margin: 0 0 8px;
  max-height: 8rem;
  overflow: auto;
  white-space: pre-wrap;
}
</style>
