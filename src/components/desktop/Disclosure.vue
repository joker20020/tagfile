<script setup lang="ts">
import { useId } from 'vue'
import { AccordionItem, AccordionTrigger, AccordionContent } from '@/components/ui/accordion'
defineProps<{ value?: string | number; title?: string }>()
const id = useId()
</script>

<template>
  <AccordionItem :value="String(value ?? id)">
    <AccordionTrigger>
      <slot name="title">{{ title }}</slot>
    </AccordionTrigger>
    <AccordionContent><slot /></AccordionContent>
  </AccordionItem>
</template>
