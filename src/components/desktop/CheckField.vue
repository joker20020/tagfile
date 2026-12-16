<script setup lang="ts">
import { Checkbox } from '@/components/ui/checkbox'
defineProps<{ modelValue?: boolean; disabled?: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [checked: boolean]; change: [checked: boolean] }>()
function update(value: boolean | 'indeterminate') {
  emit('update:modelValue', value === true)
  emit('change', value === true)
}
</script>

<template>
  <label class="inline-flex items-center gap-2 text-[13px] cursor-pointer">
    <Checkbox :model-value="modelValue" :disabled="disabled" @update:model-value="update" />
    <slot />
  </label>
</template>
