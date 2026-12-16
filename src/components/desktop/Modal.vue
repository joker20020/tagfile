<script setup lang="ts">
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
defineProps<{ title: string; width?: string }>()
const open = defineModel<boolean>()
</script>

<template>
  <Dialog v-model:open="open">
    <DialogContent class="max-h-[90vh] overflow-auto" :style="{ maxWidth: width }" :aria-describedby="undefined">
      <DialogTitle class="pr-6">{{ title }}</DialogTitle>
      <slot />
    </DialogContent>
  </Dialog>
</template>
