<script setup lang="ts">
import { t as tr, locale } from '@/i18n'

import SectionPanel from '@/components/desktop/SectionPanel.vue'
import Notice from '@/components/desktop/Notice.vue'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Progress } from '@/components/ui/progress'
import { confirmAction } from '@/services/notify'
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { Download, Link, RefreshCw as Refresh } from '@lucide/vue'
import { getVersion } from '@serpens-app/api/app'
import { invoke, isSerpens } from '@serpens-app/api/core'
import { updater, type UpdateResult } from '@serpens-app/plugin-updater'
import { version as buildVersion } from '../../package.json'
import { notify } from '../services/notify'

type Action = 'check' | 'download' | 'install'
const channel = 'stable'
const repository = 'https://github.com/joker20020/tagfile'
const currentVersion = ref(buildVersion)
const connection = ref<'loading' | 'available' | 'unconfigured' | 'error'>('loading')
const status = ref<UpdateResult>({ state: 'idle', version: '', notes: '', error: '' })
const action = ref<Action | null>(null)
const requestError = ref('')
const notesHtml = ref('')

const labels: Record<string, string> = {
  get idle() {
    return tr('readyToCheck')
  },
  get checking() {
    return tr('checking')
  },
  get available() {
    return tr('updateAvailable')
  },
  get downloading() {
    return tr('downloading')
  },
  get ready() {
    return tr('readyToInstall')
  },
  get up_to_date() {
    return tr('upToDate')
  },
  get installing() {
    return tr('startingInstaller')
  },
  get error() {
    return tr('updateFailed')
  },
  get busy() {
    return tr('updaterBusy')
  },
  get disabled() {
    return tr('managedBySystem')
  },
}
const errors: Record<string, string> = {
  get feed_unavailable() {
    return tr('cannotFetchOrVerifyTheUpdate')
  },
  get download_failed() {
    return tr('downloadInterruptedOrWriteFailed')
  },
  get invalid_download() {
    return tr('installerSizeOrChecksumMismatchInstallation')
  },
  get install_unavailable() {
    return tr('cannotStartTheInstallerCheckPermissions')
  },
  get no_update() {
    return tr('noDownloadAvailableCheckForUpdates')
  },
  get update_not_ready() {
    return tr('installerUnavailableCheckForUpdatesAgain')
  },
}
const reasons: Record<string, string> = {
  get network() {
    return tr('networkConnectionFailed')
  },
  get timeout() {
    return tr('connectionTimedOut')
  },
  get tls() {
    return tr('tlsConnectionFailed')
  },
  get disk() {
    return tr('checkDiskSpaceAndWritePermissions')
  },
  get signature() {
    return tr('invalidUpdateSignature')
  },
  get manifest() {
    return tr('invalidManifest')
  },
  get truncated() {
    return tr('incompleteServerResponse')
  },
  get invalid_range() {
    return tr('downloadRangeMismatch')
  },
  get invalid_url() {
    return tr('invalidDownloadUrl')
  },
  get digest_mismatch() {
    return tr('checksumMismatch')
  },
  get size_mismatch() {
    return tr('fileSizeMismatch')
  },
}
const message = computed(() => {
  if (requestError.value) return requestError.value
  const { error, reason, httpStatus } = status.value
  const detail = httpStatus ? 'HTTP ' + httpStatus : reasons[reason || '']
  return error
    ? (errors[error] || tr('updateFailedCheckForUpdatesAgain')) + (detail ? tr('errorDetail', { detail }) : '')
    : ''
})
const downloading = computed(() => action.value === 'download' || status.value.state === 'downloading')
const retrying = computed(() => status.value.stage === 'retry')
const busy = computed(
  () => !!action.value || ['checking', 'downloading', 'installing'].includes(status.value.state),
)
const canRetryDownload = computed(
  () =>
    !!status.value.version &&
    status.value.state === 'error' &&
    status.value.stage === 'download' &&
    !!status.value.retryable,
)
const resumable = computed(
  () =>
    canRetryDownload.value &&
    (status.value.downloadedBytes ?? 0) > 0 &&
    (status.value.downloadedBytes ?? 0) < (status.value.totalBytes ?? 0),
)
const progress = computed(() => {
  const { totalBytes, downloadedBytes, state } = status.value
  if (!totalBytes || downloadedBytes === undefined || !(state === 'downloading' || resumable.value)) return
  return { downloaded: downloadedBytes, total: totalBytes }
})
const percentage = computed(() =>
  progress.value ? Math.min(99, Math.floor((100 * progress.value.downloaded) / progress.value.total)) : 0,
)
const mib = (bytes: number) =>
  (bytes / 1048576).toLocaleString(locale.value, { minimumFractionDigits: 1, maximumFractionDigits: 1 })
let disposed = false
let unsubscribe: (() => Promise<void>) | undefined
let revision = 0

function openPage(event: MouseEvent, page: 'repository' | 'releases') {
  if (!isSerpens()) return
  event.preventDefault()
  const failed = () => notify('error', tr('cannotOpenBrowserCopyTheLink'))
  void invoke<boolean>('settings.updates.open', { page }).then((ok) => {
    if (!ok) failed()
  }, failed)
}

watch(
  () => status.value.notes,
  async (notes, _, onCleanup) => {
    notesHtml.value = ''
    if (!notes) return
    let stale = false
    onCleanup(() => {
      stale = true
    })
    try {
      const result = await invoke<{ html: string; truncated: boolean }>('settings.updates.notes', {
        scope: 'notes',
        notes,
      })
      if (!stale && !result.truncated) notesHtml.value = result.html
    } catch {
      /* Fall back to escaped plain text. */
    }
  },
)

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
      ? 'unconfigured'
      : 'error'
  }
}

// Recover status after navigation or a missed event. Never guess the number of bytes.
watch(
  () => status.value.state,
  (state, _, onCleanup) => {
    if (!['checking', 'downloading', 'busy'].includes(state)) return
    let stopped = false
    let timer: number
    onCleanup(() => {
      stopped = true
      window.clearTimeout(timer)
    })
    async function poll() {
      const before = revision
      try {
        const next = await updater.status(channel)
        if (!stopped && before === revision) applyStatus(next)
      } catch {
        /* The next status event can still arrive. */
      }
      if (!stopped) timer = window.setTimeout(poll, 1000)
    }
    timer = window.setTimeout(poll, 1000)
  },
)

async function run(command: Action) {
  if (busy.value || connection.value !== 'available') return
  const version = status.value.version
  action.value = command
  requestError.value = ''
  try {
    if (command === 'install') {
      try {
        await confirmAction(tr('tagfileWillCloseToInstallFinish', { version }), tr('installUpdate'), tr('install'))
      } catch {
        return
      }
      if (!disposed) applyStatus(await updater.install(channel, version))
      return
    }
    const result =
      command === 'download'
        ? await updater.download(channel, { timeoutMs: 1_210_000 })
        : await updater.check(channel, { timeoutMs: 35_000 })
    applyStatus(result.state === 'busy' ? await updater.status(channel) : result)
  } catch {
    requestError.value = {
      get check() {
        return tr('updateCheckTimedOutOrFailed')
      },
      get download() {
        return tr('downloadFailedTryAgainLater')
      },
      get install() {
        return tr('installerFailedToStartCheckFor')
      },
    }[command]
    try {
      applyStatus(await updater.status(channel))
    } catch {
      connection.value = 'error'
    }
  } finally {
    action.value = null
  }
}

onMounted(async () => {
  void getVersion()
    .then((value) => {
      currentVersion.value = value
    })
    .catch(() => {})
  const initial = connect()
  try {
    const stop = await updater.onChange(channel, applyStatus)
    if (disposed) await stop()
    else unsubscribe = stop
  } catch {
    /* Command results and polling also work without subscriptions. */
  }
  await initial
})
onUnmounted(() => {
  disposed = true
  void unsubscribe?.().catch(() => {})
})
</script>

<template>
  <SectionPanel class="updates">
    <template #header>
      <div class="update-row">
        <strong>{{ tr('appUpdates') }}</strong>
        <a
          class="inline-flex items-center gap-1 text-primary hover:underline"
          :href="repository"
          target="_blank"
          rel="noopener noreferrer"
          @click="openPage($event, 'repository')"
        >
          <Link class="size-4" />
          {{ tr('repository') }}
        </a>
      </div>
    </template>
    <div class="update-row">
      <div>
        <strong class="current-version">{{ tr('currentVersionV') }}{{ currentVersion }}</strong>
        <p class="text-muted-foreground text-xs">{{ tr('getSignedStableReleasesFromGithub') }}</p>
      </div>
      <Badge
        variant="secondary"
        v-if="connection === 'available'"
        aria-live="polite"
        :data-tone="
          retrying
            ? 'warning'
            : status.state === 'error'
              ? 'danger'
              : ['ready', 'up_to_date'].includes(status.state)
                ? 'success'
                : 'info'
        "
      >
        {{ retrying ? tr('retryingSoon') : labels[status.state] || tr('unknownUpdateStatus')
        }}{{ status.version ? ' · v' + status.version : '' }}
      </Badge>
      <Badge variant="secondary" v-else data-tone="info" aria-live="polite">
        {{
          connection === 'loading'
            ? tr('connectingToUpdater')
            : connection === 'unconfigured'
              ? tr('releaseUpdatesNotConfigured')
              : tr('cannotConnectToUpdater')
        }}
      </Badge>
    </div>

    <div v-if="downloading || resumable || status.state === 'ready'" class="download-progress">
      <div class="update-row">
        <span class="text-xs">
          {{
            status.state === 'ready'
              ? tr('downloadedAndVerified')
              : retrying
                ? tr('waitingToRetry')
                : resumable
                  ? tr('downloadProgressSaved')
                  : progress
                    ? progress.downloaded >= progress.total
                      ? tr('verifyingInstaller')
                      : tr('downloadingUpdate')
                    : tr('connectingToDownloadServer')
          }}
        </span>
        <span class="text-muted-foreground text-xs" v-if="progress">
          {{ mib(progress.downloaded) }} / {{ mib(progress.total) }} MiB ·
          {{ status.state === 'ready' ? 100 : percentage }}%
        </span>
      </div>
      <Progress
        v-if="downloading && !progress && status.state !== 'ready'"
        :aria-label="tr('preparingDownload')"
        data-pending="true"
        :model-value="30"
      />
      <Progress
        v-else
        :aria-label="tr('downloadProgress')"
        :model-value="status.state === 'ready' ? 100 : percentage"
      />
    </div>
    <Notice v-if="connection === 'unconfigured'" tone="info" :title="tr('automaticUpdatesAreUnavailableForThis')" />
    <Notice v-else-if="status.state === 'disabled'" tone="info" :title="tr('updateUsingThePackageManagerThat')" />
    <Notice v-else-if="message && !retrying" tone="error" :title="message" />
    <div class="update-actions">
      <Button
        type="button"
        size="sm"
        variant="outline"
        :loading="action === 'check' || status.state === 'checking'"
        :disabled="busy || !['available', 'error'].includes(connection) || status.state === 'disabled'"
        @click="connection === 'error' ? connect() : run('check')"
      >
        <Refresh />
        {{ connection === 'error' ? tr('reconnect') : tr('checkForUpdates') }}
      </Button>
      <Button
        type="button"
        size="sm"
        variant="default"
        v-if="status.state === 'available' || downloading || canRetryDownload"
        :loading="downloading"
        :disabled="busy"
        @click="run('download')"
      >
        <Download />
        {{ resumable ? tr('resumeDownload') : canRetryDownload ? tr('downloadAgain') : tr('downloadUpdate') }}
      </Button>
      <Button
        type="button"
        size="sm"
        variant="default"
        v-if="['ready', 'installing'].includes(status.state)"
        :loading="action === 'install'"
        :disabled="busy"
        @click="run('install')"
      >
        {{ tr('installUpdate') }}
      </Button>
      <a
        class="inline-flex items-center gap-1 text-primary hover:underline"
        :href="repository + '/releases/latest'"
        target="_blank"
        rel="noopener noreferrer"
        @click="openPage($event, 'releases')"
      >
        {{ tr('viewReleases') }}
      </a>
    </div>
    <section v-if="status.notes" class="release-notes" :aria-label="tr('releaseNotes')">
      <strong>{{ tr('releaseNotesV') }}{{ status.version }}</strong>
      <div class="overflow-auto" style="max-height: 240px">
        <div v-if="notesHtml" class="release-markdown" v-html="notesHtml" />
        <div v-else class="plain-notes">{{ status.notes }}</div>
      </div>
    </section>
  </SectionPanel>
</template>

<style scoped>
.update-row,
.update-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.update-row {
  justify-content: space-between;
}
.update-row p {
  margin: 4px 0 0;
}
.notice,
.update-actions,
.release-notes,
.download-progress {
  margin-top: 14px;
}
.download-progress [data-slot='progress'] {
  margin-top: 6px;
}
.update-actions button + button {
  margin: 0;
}
.update-actions a {
  margin-inline-start: auto;
}
.release-notes {
  padding: 12px 14px;
  background: var(--muted);
  border-radius: var(--radius);
}
.plain-notes {
  white-space: pre-wrap;
}
.plain-notes,
.release-markdown {
  margin-top: 8px;
  font-size: 13px;
  line-height: 1.65;
  overflow-wrap: anywhere;
}
.release-markdown :deep(:is(h1, h2, h3, h4, h5, h6)) {
  font-size: 14px;
  margin: 12px 0 4px;
}
.release-markdown :deep(:is(ul, ol)) {
  margin: 4px 0;
  padding-left: 1.5em;
}
.release-markdown :deep(p) {
  margin: 6px 0;
}
.release-markdown :deep(> :first-child) {
  margin-top: 0;
}
.release-markdown :deep(code) {
  background: var(--accent);
  padding: 1px 4px;
  border-radius: 3px;
}
.release-markdown :deep(pre) {
  white-space: pre-wrap;
}
.release-markdown :deep(table) {
  border-collapse: collapse;
}
.release-markdown :deep(:is(th, td)) {
  padding: 4px 8px;
  border: 1px solid var(--border);
}
</style>
