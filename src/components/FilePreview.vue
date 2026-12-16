<script setup lang="ts">
import { t as tr } from '@/i18n'
import SectionPanel from '@/components/desktop/SectionPanel.vue'
import Notice from '@/components/desktop/Notice.vue'
import { Progress } from '@/components/ui/progress'
import { ref, watch } from 'vue'
import { invoke } from '@serpens-app/api/core'

const props = defineProps<{
  workspaceId: string
  entryId: string
  externalPath?: string
  offline?: boolean
  compact?: boolean
  name?: string
}>()

type Media = { kind: 'image' | 'video' | 'audio'; mime: string; size: number; chunkSize: number; version: string }
type Preview =
  | Media
  | { kind: 'text' | 'markdown'; html: string; truncated: boolean }
  | { kind: 'empty' | 'unsupported' }
  | { kind: 'tooLarge'; limit: number }

const preview = ref<Preview>()
const mediaUrl = ref('')
const player = ref<HTMLMediaElement>()
const loading = ref(false)
const error = ref('')
const progress = ref<number>()

function decoded(data: string): ArrayBuffer {
  const binary = atob(data)
  const bytes = new Uint8Array(binary.length)
  for (let index = 0; index < binary.length; index++) bytes[index] = binary.charCodeAt(index)
  return bytes.buffer
}

watch(
  [() => props.workspaceId, () => props.entryId, () => props.externalPath, () => props.offline],
  async ([workspaceId, entryId, externalPath, offline], _, onCleanup) => {
    const controller = new AbortController()
    const { signal } = controller
    let objectUrl = ''
    onCleanup(() => {
      controller.abort()
      player.value?.pause()
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    })

    preview.value = undefined
    mediaUrl.value = ''
    progress.value = undefined
    error.value = ''
    loading.value = !offline
    if (offline) return

    const args = { scope: 'active', workspaceId, entryId, path: externalPath ?? '' }
    const options = { signal, timeoutMs: 30_000 }
    try {
      const description = await invoke<Preview>('files.preview', args, options)
      if (signal.aborted) return
      preview.value = description
      if (!('chunkSize' in description)) return

      const { size, chunkSize, version, mime } = description
      const parts: ArrayBuffer[] = []
      const parallelReads = 4
      progress.value = 0
      for (let start = 0; start < size; start += parallelReads * chunkSize) {
        const count = Math.min(parallelReads, Math.ceil((size - start) / chunkSize))
        const batch = await Promise.all(
          Array.from({ length: count }, async (_, index) => {
            const offset = start + index * chunkSize
            const reply = await invoke<{ data: string }>(
              'files.previewChunk',
              { ...args, version, offset },
              options,
            )
            const data = decoded(reply.data)
            if (data.byteLength !== Math.min(chunkSize, size - offset)) throw new Error('Incomplete preview chunk')
            return data
          }),
        )
        if (signal.aborted) return
        parts.push(...batch)
        progress.value = Math.min(100, Math.floor(((start + count * chunkSize) / size) * 100))
      }
      objectUrl = URL.createObjectURL(new Blob(parts, { type: mime }))
      mediaUrl.value = objectUrl
    } catch {
      if (signal.aborted) return
      error.value = tr('cannotLoadPreviewCheckAccessOr')
      loading.value = false
      controller.abort()
    } finally {
      if (!signal.aborted) loading.value = false
    }
  },
  { immediate: true },
)

function mediaFailed(event: Event) {
  if (!mediaUrl.value || (event.target as HTMLMediaElement | HTMLImageElement).src !== mediaUrl.value) return
  error.value = tr('cannotDisplayOrPlayThisFile')
}
</script>

<template>
  <SectionPanel
    class="file-preview"
    :class="{ 'file-preview-compact': compact }"
    :heading="tr('filePreview')"
    data-file-preview
  >
    <div v-if="offline" class="file-preview-message">{{ tr('fileUnavailableReconnectItsLocationTo') }}</div>
    <div v-else-if="loading" class="file-preview-message" role="status">
      {{ tr('loadingFilePreview') }}
      <Progress v-if="progress !== undefined" :model-value="progress" />
    </div>
    <Notice v-else-if="error" :title="error" tone="warning" />
    <template v-else-if="preview">
      <div v-if="preview.kind === 'unsupported'" class="file-preview-message">
        {{ tr('previewUnavailableForThisFileFormat') }}
      </div>
      <div
        v-else-if="preview.kind === 'empty' || ('html' in preview && !preview.html)"
        class="file-preview-message"
      >
        {{ tr('fileIsEmpty') }}
      </div>
      <div v-else-if="preview.kind === 'tooLarge'" class="file-preview-message">
        {{ tr('fileExceedsTheMibPreviewLimit', { limit: preview.limit / 1048576 }) }}
      </div>
      <template v-else-if="preview.kind === 'markdown' || preview.kind === 'text'">
        <div class="markdown-preview" v-html="preview.html" />
        <p v-if="preview.truncated" class="file-preview-message">{{ tr('onlyTheBeginningOfThisLong') }}</p>
      </template>
      <img
        v-else-if="preview.kind === 'image' && mediaUrl"
        class="file-preview-image"
        :src="mediaUrl"
        :alt="name ?? tr('imagePreview')"
        @error="mediaFailed"
      />
      <video
        v-else-if="preview.kind === 'video' && mediaUrl"
        ref="player"
        class="file-preview-video"
        :src="mediaUrl"
        :aria-label="name ?? tr('videoPreview')"
        controls
        playsinline
        preload="metadata"
        @error="mediaFailed"
      />
      <audio
        v-else-if="preview.kind === 'audio' && mediaUrl"
        ref="player"
        class="file-preview-audio"
        :src="mediaUrl"
        :aria-label="name ?? tr('audioPreview')"
        controls
        preload="metadata"
        @error="mediaFailed"
      />
    </template>
  </SectionPanel>
</template>

<style scoped>
.file-preview {
  min-width: 0;
}
.file-preview-message {
  margin: 0;
  color: var(--muted-foreground);
  overflow-wrap: anywhere;
}
.file-preview-message :deep([data-slot='progress']) {
  margin-top: 8px;
}
.file-preview-image,
.file-preview-video {
  display: block;
  width: 100%;
  max-height: min(60vh, 600px);
  object-fit: contain;
}
.file-preview-video {
  background: var(--black);
}
.file-preview-audio {
  display: block;
  width: 100%;
}
.file-preview-compact .file-preview-image,
.file-preview-compact .file-preview-video {
  max-height: var(--detail-media-height, min(45vh, 320px));
}
.markdown-preview {
  margin: 0;
  max-height: min(60vh, 600px);
  overflow: auto;
  overflow-wrap: anywhere;
  line-height: 1.55;
}
.file-preview-compact .markdown-preview {
  max-height: var(--detail-text-height, min(45vh, 320px));
}
.markdown-preview :deep(> :first-child) {
  margin-top: 0;
}
.markdown-preview :deep(> :last-child) {
  margin-bottom: 0;
}
.markdown-preview :deep(pre) {
  overflow: auto;
  padding: 10px;
  border-radius: 4px;
  background: var(--muted);
}
.markdown-preview :deep(blockquote) {
  margin-inline: 0;
  padding-inline: 12px;
  border-inline-start: 3px solid var(--border);
  color: var(--muted-foreground);
}
.markdown-preview :deep(table) {
  border-collapse: collapse;
}
.markdown-preview :deep(th),
.markdown-preview :deep(td) {
  padding: 4px 8px;
  border: 1px solid var(--border);
}
.markdown-preview + .file-preview-message {
  margin-top: 8px;
}
</style>
