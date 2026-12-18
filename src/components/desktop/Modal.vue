<script setup lang="ts">
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
defineProps<{ title: string; width?: string; height?: string }>()
const open = defineModel<boolean>()
</script>

<template>
  <Dialog v-model:open="open">
    <DialogContent class="max-h-[90vh]" :class="height ? 'grid-rows-[auto_minmax(0,1fr)] gap-2 overflow-hidden p-4 md:p-5' : 'overflow-auto'"
      :style="{ maxWidth: width, height }" :aria-describedby="undefined">
      <DialogTitle class="pr-6">{{ title }}</DialogTitle>
      <slot />
    </DialogContent>
  </Dialog>
</template>
