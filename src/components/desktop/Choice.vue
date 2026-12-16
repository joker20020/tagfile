<script setup lang="ts">
import { t as tr } from '@/i18n'
import { Select, SelectContent, SelectTrigger, SelectValue } from '@/components/ui/select'
defineOptions({ inheritAttrs: false })
defineProps<{ modelValue?: string; disabled?: boolean; placeholder?: string; menuClass?: string }>()
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()
</script>

<template>
  <Select
    :model-value="modelValue || undefined"
    :disabled="disabled"
    @update:model-value="(v) => emit('update:modelValue', String(v))"
  >
    <SelectTrigger v-bind="$attrs" size="sm" class="min-w-0 w-full">
      <SelectValue :placeholder="placeholder || tr('selectPlaceholder')" />
    </SelectTrigger>
    <SelectContent position="popper" :class="menuClass"><slot /></SelectContent>
  </Select>
</template>
