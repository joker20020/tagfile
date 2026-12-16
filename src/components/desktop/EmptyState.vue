<script setup lang="ts">
import { FolderOpen } from '@lucide/vue'
defineProps<{ description: string }>()
</script>

<template>
  <div
    class="empty-state flex flex-col items-center justify-center gap-3 px-3 py-8 text-center text-muted-foreground"
  >
    <FolderOpen class="size-9 opacity-60" :stroke-width="1.3" />
    <p>{{ description }}</p>
    <slot />
  </div>
</template>
