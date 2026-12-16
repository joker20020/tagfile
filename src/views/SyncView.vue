<script setup lang="ts">
import { t as tr } from '@/i18n'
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
  {
    get label() {
      return tr('lan')
    },
    value: 'lan',
  },
  {
    get label() {
      return tr('relay')
    },
    value: 'relay',
  },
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

async function run(work: () => Promise<void>, error = tr('syncFailedCheckDeviceCertificatesNetwork')) {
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
  }, tr('chooseARegularFolderInThis'))
}

async function pickCA() {
  await run(async () => {
    const path = await send<string | null>('chooseCA')
    if (path !== null) relayCaFile.value = path
  }, tr('cannotSelectCaFile'))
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
    notify('success', tr('devicePaired'))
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
    notify('success', tr('relaySettingsSaved'))
  })
}

async function disableRelay() {
  await run(async () => {
    const relay = await send<RelayState>('relayDisable')
    if (device.value) device.value.relay = relay
    relayToken.value = ''
    relayUrl.value = ''
    relayCaFile.value = ''
    notify('success', tr('relayDisconnected'))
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
    notify('success', tr('deviceListenerStarted'))
  })
}

async function workspace(action: string, values: Record<string, unknown> = {}) {
  if (!online.value || !status.value || (action !== 'policy' && action !== 'resolve' && !peer.value)) return
  await run(async () => {
    await send(action, { deviceId: peer.value, ...values }, true)
    notify('success', action === 'sync' ? tr('taskQueued') : tr('syncSettingsSaved'))
    await refresh()
  })
}

async function join(workspaceId?: string) {
  await run(async () => {
    const chosen = workspaceId
      ? await send<Space | null>('join', { workspaceId, deviceId: peer.value })
      : await send<Space | null>('chooseWorkspace')
    if (chosen) {
      if (chosen.rejoin) notify('info', tr('switchedToANewFolderVerifying'))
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
  <section class="sync-view" :aria-label="tr('devices')" :aria-busy="busy">
    <div class="sync-heading">
      <span class="glyph text-primary large" aria-hidden="true"><Connection /></span>
      <div>
        <h2>{{ tr('devices') }}</h2>
        <span class="text-muted-foreground">{{ tr('chooseHowWhereAndWithWhom') }}</span>
      </div>
      <div class="segments sync-mode" role="group" :aria-label="tr('syncMethod')">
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
        {{ tr('refresh') }}
      </Button>
    </div>
    <SectionPanel>
      <div class="sync-stack">
        <form @submit.prevent class="sync-targets">
          <div class="field">
            <span class="field-label">{{ tr('workspace') }}</span>
            <div class="field-control">
              <WorkspacePicker
                class="sync-space"
                :spaces="workspaces"
                :value="selectedId"
                :disabled="busy"
                @select="run(() => selectSpace($event), tr('workspaceUnavailableCheckThatTheFolder'))"
              />
              <Button type="button" size="sm" variant="outline" :disabled="busy" @click="join()">
                <FolderOpened />
                {{ tr('chooseFolder') }}
              </Button>
            </div>
          </div>
          <div class="field">
            <span class="field-label">{{ useRelay ? tr('relayDevices') : tr('lanDevices') }}</span>
            <div class="field-control">
              <Choice
                :aria-label="useRelay ? tr('relayDevices') : tr('lanDevices')"
                v-model="peer"
                :disabled="busy || !peers.length"
                :placeholder="peers.length ? tr('chooseDevice') : tr('pairADeviceBelowFirst')"
              >
                <SelectItem
                  v-for="item in peers"
                  :key="item.deviceId"
                  :value="item.deviceId"
                  :title="item.deviceId"
                >
                  {{ (useRelay ? tr('relay') : item.host + ':' + item.port) + ' · ' + item.deviceId.slice(0, 12) }}
                </SelectItem>
              </Choice>
            </div>
          </div>
        </form>
        <span v-if="selected" class="text-muted-foreground sync-path">{{ selected.path }}</span>
        <Notice
          v-if="selected && !selected.available"
          :title="tr('workspaceOfflineReconnectTheDeviceOr')"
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
            {{ tr('syncNow') }}
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            :disabled="busy || !online || !status || !peer"
            @click="workspace('share')"
          >
            {{ tr('shareWorkspace') }}
          </Button>
          <Button
            class="text-destructive"
            type="button"
            size="sm"
            variant="ghost"
            :disabled="busy || !online || !status || !peer"
            @click="workspace('revoke')"
          >
            {{ tr('stopSharing') }}
          </Button>
        </div>
      </div>
    </SectionPanel>

    <SectionPanel class="connection-card">
      <template #header>
        <div class="sync-card-heading">
          <span class="glyph"><Link /></span>
          <h3>{{ useRelay ? tr('relayConnection') : tr('lanConnection') }}</h3>
          <Badge variant="secondary" v-if="useRelay" :data-tone="device?.relay.connected ? 'success' : 'info'">
            {{
              device?.relay.connected
                ? tr('connected')
                : device?.relay.error
                  ? tr('connectionError')
                  : device?.relay.configured
                    ? tr('connecting')
                    : tr('notConfigured')
            }}
          </Badge>
          <Badge variant="secondary" v-else :data-tone="standalone ? 'success' : 'info'">
            {{ standalone || tr('notListening') }}
          </Badge>
        </div>
      </template>
      <Accordion type="multiple" v-if="device" v-model="localSections">
        <Disclosure v-if="!useRelay" value="listen" :title="tr('listenerDiscovery')">
          <form class="sync-form" @submit.prevent="listen">
            <div class="field">
              <span class="field-label">{{ tr('listenAddress') }}</span>
              <div class="field-control">
                <Input :aria-label="tr('listenAddress')" v-model="listenHost" required />
              </div>
            </div>
            <div class="field">
              <span class="field-label">{{ tr('port') }}</span>
              <div class="field-control">
                <Input
                  :aria-label="tr('port')"
                  v-model.number="listenPort"
                  type="number"
                  min="0"
                  max="65535"
                  required
                />
              </div>
            </div>
            <CheckField v-model="advertise" class="sync-span">{{ tr('allowLanDiscovery') }}</CheckField>
            <div class="flex items-center flex-wrap gap-2 sync-span">
              <Button type="submit" size="sm" variant="default" :disabled="busy">{{ tr('startListening') }}</Button>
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
                {{ tr('stop') }}
              </Button>
            </div>
          </form>
        </Disclosure>
        <Disclosure v-else value="relay" :title="tr('relaySettings')">
          <form class="sync-form" @submit.prevent="configureRelay">
            <Notice v-if="device.relay.error" :title="device.relay.error" class="sync-span" tone="warning" />
            <div class="field sync-span">
              <span class="field-label">{{ tr('relayUrl') }}</span>
              <div class="field-control">
                <Input
                  :aria-label="tr('relayUrl')"
                  v-model="relayUrl"
                  placeholder="tls://relay.example.com:7443"
                  required
                  spellcheck="false"
                />
              </div>
            </div>
            <div class="field sync-span">
              <span class="field-label">{{ tr('relayKey') }}</span>
              <div class="field-control">
                <Input
                  :aria-label="tr('relayKey')"
                  v-model="relayToken"
                  :type="showPassword ? 'text' : 'password'"
                  autocomplete="off"
                  :placeholder="
                    device.relay.configured
                      ? tr('leaveBlankToKeepTheCurrent')
                      : tr('enterTheKeyGeneratedAtDeployment')
                  "
                />
                <Button
                  variant="ghost"
                  type="button"
                  :aria-pressed="showPassword"
                  @click="showPassword = !showPassword"
                >
                  {{ showPassword ? tr('hide') : tr('show') }}
                </Button>
              </div>
            </div>
            <div class="field sync-span">
              <span class="field-label">{{ tr('caFileForSelfSignedCertificate') }}</span>
              <div class="field-control">
                <div class="flex gap-2 w-full min-w-0">
                  <Input :model-value="relayCaFile" readonly :placeholder="tr('useSystemCertificatesByDefault')" />
                  <Button type="button" size="sm" variant="outline" :disabled="busy" @click="pickCA">
                    <FolderOpened />
                    {{ tr('chooseFile') }}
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
                  {{ tr('clearSelection') }}
                </Button>
              </div>
            </div>
            <div class="flex items-center flex-wrap gap-2 sync-span">
              <Button type="submit" size="sm" variant="default" :disabled="busy">{{ tr('connectToRelay') }}</Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                v-if="device.relay.configured"
                :disabled="busy"
                @click="disableRelay"
              >
                {{ tr('disconnectAndClearSettings') }}
              </Button>
            </div>
          </form>
        </Disclosure>
        <Disclosure value="identity" :title="tr('localCertificateFingerprint')">
          <template #title>
            <span class="collapse-title">
              <span class="glyph" aria-hidden="true"><Lock /></span>
              {{ tr('localCertificateFingerprint') }}
            </span>
          </template>
          <form>
            <div class="field">
              <span class="field-label">{{ tr('deviceFingerprint') }}</span>
              <div class="field-control">
                <Input :aria-label="tr('deviceFingerprint')" :model-value="device.deviceId" readonly />
              </div>
            </div>
            <div class="field">
              <span class="field-label">{{ tr('certificate') }}</span>
              <div class="field-control">
                <Textarea :aria-label="tr('certificate')" :model-value="device.certificate" :rows="4" readonly />
              </div>
            </div>
          </form>
        </Disclosure>
        <Disclosure value="pair" :title="tr('pairManually')">
          <template #title>
            <span class="collapse-title">
              <span class="glyph" aria-hidden="true"><Plus /></span>
              {{ useRelay ? tr('pairRelayDevice') : tr('discoverOrPairLanDevices') }}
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
                    if (!discovered.length) notify('info', tr('noLanDevicesFound'))
                  })
                "
              >
                <Search />
                {{ tr('findLanDevices') }}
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
                <span class="field-label">{{ tr('peerAddress') }}</span>
                <div class="field-control"><Input :aria-label="tr('peerAddress')" v-model="host" required /></div>
              </div>
              <div class="field" v-if="!useRelay">
                <span class="field-label">{{ tr('port') }}</span>
                <div class="field-control">
                  <Input
                    :aria-label="tr('port')"
                    v-model.number="port"
                    type="number"
                    min="1"
                    max="65535"
                    required
                  />
                </div>
              </div>
              <Notice v-else class="sync-span" :title="tr('connectBothDevicesToTheSame')" tone="info" />
              <div class="field sync-span">
                <span class="field-label">{{ tr('verifiedFingerprint') }}</span>
                <div class="field-control">
                  <Input
                    :aria-label="tr('verifiedFingerprint')"
                    v-model="fingerprint"
                    required
                    spellcheck="false"
                  />
                </div>
              </div>
              <div class="field sync-span">
                <span class="field-label">{{ tr('peerPemCertificate') }}</span>
                <div class="field-control">
                  <Textarea
                    :aria-label="tr('peerPemCertificate')"
                    v-model="certificate"
                    :rows="3"
                    required
                    spellcheck="false"
                  />
                </div>
              </div>
              <div class="sync-span">
                <Button type="submit" size="sm" variant="default" :disabled="busy">{{ tr('trustAndPair') }}</Button>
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
            {{ tr('viewAvailableWorkspaces') }}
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
            {{ tr('unpair') }}
          </Button>
        </div>
        <div v-if="remoteChecked" class="sync-results">
          <span class="text-muted-foreground" v-if="!remoteSpaces.length">
            {{ tr('noWorkspacesAvailableOnThisDevice') }}
          </span>
          <template v-else>
            <Notice :title="tr('chooseANewEmptyFolderFor')" tone="info" />
            <ul class="sync-list">
              <li v-for="space in remoteSpaces" :key="space">
                <code>{{ space }}</code>
                <Button type="button" size="sm" variant="outline" :disabled="busy" @click="join(space)">
                  {{ tr('chooseALocalFolderToJoin') }}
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
          <h3 id="workspace-sync">{{ tr('syncStatusReceivePolicy') }} {{ selected?.name }}</h3>
        </div>
      </template>
      <div class="sync-stack">
        <dl class="facts" v-if="status">
          <div>
            <dt>{{ tr('index') }}</dt>
            <dd>{{ status.metadataReady ? tr('indexReceived') : tr('indexPending') }}</dd>
          </div>
          <div>
            <dt>{{ tr('offlineContent') }}</dt>
            <dd>{{ status.contentReady ? tr('selectedContentReady') : tr('downloadPending') }}</dd>
          </div>
          <div>
            <dt>{{ tr('pendingSync') }}</dt>
            <dd>{{ tr('pendingItems', { count: status.pending }) }}</dd>
          </div>
        </dl>
        <template v-if="status">
          <span
            class="text-muted-foreground"
            v-if="status.tombstones && (status.tombstones.pending || status.tombstones.collected)"
          >
            {{
              tr('deletionRecordsPendingCleanupCleaned', {
                pending: status.tombstones.pending,
                collected: status.tombstones.collected,
              })
            }}
          </span>
          <Accordion type="multiple" v-model="workspaceSections">
            <Disclosure value="policy" :title="tr('selectiveSync')">
              <template #title>
                <span class="collapse-title">
                  <span class="glyph" aria-hidden="true"><Setting /></span>
                  {{ tr('selectiveSync') }}
                </span>
              </template>
              <div class="flex gap-2 w-full min-w-0 sync-address">
                <Input
                  :model-value="directory || tr('entireWorkspace')"
                  readonly
                  :aria-label="tr('receiveFolder')"
                />
                <Button type="button" size="sm" variant="outline" :disabled="busy" @click="pickDirectory">
                  <FolderOpened />
                  {{ tr('chooseDirectory') }}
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
                  {{ tr('backToRoot') }}
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  :disabled="busy"
                  @click="workspace('policy', { directory, download: false })"
                >
                  {{ tr('metadataOnly') }}
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  :disabled="busy"
                  @click="workspace('policy', { directory, download: true })"
                >
                  {{ tr('downloadFiles') }}
                </Button>
              </div>
            </Disclosure>
            <Disclosure v-if="pendingFiles.length" value="downloads" :title="tr('pendingDownloads')">
              <template #title>
                <span class="collapse-title">
                  <span class="glyph" aria-hidden="true"><Download /></span>
                  {{ tr('pendingDownloads') }}
                  <Badge variant="secondary" data-tone="info">
                    {{ tr('itemCount', { count: pendingFiles.length }) }}
                  </Badge>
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
                    {{ tr('download') }}
                  </Button>
                </li>
              </ul>
            </Disclosure>
            <Disclosure v-if="peer && localCopies.length" value="copies" :title="tr('freeLocalCopy')">
              <template #title>
                <span class="collapse-title">
                  <span class="glyph" aria-hidden="true"><Monitor /></span>
                  {{ tr('freeLocalCopy') }}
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
                    {{ tr('freeAfterConfirmingPeerCopy') }}
                  </Button>
                </li>
              </ul>
            </Disclosure>
            <Disclosure
              v-if="status.conflicts.length"
              value="conflicts"
              :title="tr('conflicts', { count: status.conflicts.length })"
            >
              <template #title>
                <span class="collapse-title">
                  <span class="glyph text-destructive" aria-hidden="true"><Warning /></span>
                  {{ tr('conflicts', { count: status.conflicts.length }) }}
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
                        {{ tr('useThisVersion') }}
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
