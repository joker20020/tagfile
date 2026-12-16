<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useElementVisibility } from '@vueuse/core'
import { FileText, FileArchive, FileAudio, FileImage, FileVideo, FileCode, Folder, Link } from '@lucide/vue'
import { thumbnail } from '@/services/thumbnails'
const props = defineProps<{
  name: string
  kind: string
  preview: boolean
  workspace: string
  entryId: string
  revision: number
}>()
const icon = computed(() => {
  if (props.kind === 'directory') return Folder
  if (props.kind === 'link') return Link
  if (/\.(png|jpe?g|gif|webp|bmp|avif|ico)$/i.test(props.name)) return FileImage
  if (/\.(webm|mov|mp4|mkv|m4v|ogv)$/i.test(props.name)) return FileVideo
  if (/\.(zip|7z|rar|gz|tar)$/i.test(props.name)) return FileArchive
  if (/\.(mp3|wav|ogg|m4a|flac|opus|aac)$/i.test(props.name)) return FileAudio
  if (/\.(js|ts|vue|py|json|rs|html|css)$/i.test(props.name)) return FileCode
  return FileText
})
const element = ref<HTMLElement>()
const visible = useElementVisibility(element)
const url = ref('')
watch(
  () => [props.workspace, props.entryId, props.revision, visible.value, props.preview, icon.value],
  (_, __, cleanup) => {
    url.value = ''
    if (!visible.value || !props.preview || icon.value !== FileImage) return
    const controller = new AbortController()
    cleanup(() => controller.abort())
    thumbnail(props.workspace, props.entryId, props.revision, controller.signal).then((src) => {
      if (!controller.signal.aborted) url.value = src
    })
  },
  { immediate: true },
)
</script>
<template>
  <span ref="element" class="file-glyph">
    <img v-if="url" :src="url" alt="" draggable="false" />
    <component v-else :is="icon" :class="{ folder: icon === Folder }" :stroke-width="1.55" />
  </span>
</template>
