<script setup lang="ts">
import { CircleCheck, Info, TriangleAlert } from '@lucide/vue'
defineProps<{ tone: string; title: string }>()
</script>

<template>
  <div role="alert" class="notice flex gap-2 rounded-md p-3 text-[13px]" :data-tone="tone">
    <component
      :is="tone === 'success' ? CircleCheck : tone === 'info' ? Info : TriangleAlert"
      class="size-4 shrink-0 mt-0.5"
    />
    <div class="min-w-0">
      {{ title }}
      <slot />
    </div>
  </div>
</template>
