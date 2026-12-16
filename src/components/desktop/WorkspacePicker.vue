<script setup lang="ts">
import { t as tr } from '@/i18n'
import { ref, computed } from 'vue'
import {
  ComboboxRoot,
  ComboboxAnchor,
  ComboboxInput,
  ComboboxTrigger,
  ComboboxPortal,
  ComboboxContent,
  ComboboxItem,
} from 'reka-ui'
import { ChevronDown } from '@lucide/vue'
const props = defineProps<{
  spaces: { id: string; name: string; path: string; available: boolean }[]
  disabled: boolean
  value: string
}>()
defineEmits<{ select: [id: string] }>()
const query = ref('')
const matches = computed(() =>
  props.spaces.filter((s) => (s.name + ' ' + s.path).toLowerCase().includes(query.value.toLowerCase())),
)
</script>

<template>
  <ComboboxRoot
    :model-value="value"
    :disabled="disabled"
    ignore-filter
    @update:model-value="$emit('select', String($event))"
    @update:open="query = ''"
  >
    <ComboboxAnchor class="flex items-center rounded-md border border-input h-8 px-2 gap-2">
      <ComboboxInput
        v-model="query"
        class="min-w-0 flex-1"
        :aria-label="tr('syncWorkspace')"
        :placeholder="tr('selectOrSearchWorkspaces')"
        :display-value="(id) => spaces.find((s) => s.id === id)?.name ?? ''"
      />
      <ComboboxTrigger :aria-label="tr('chooseAWorkspaceToSync')"><ChevronDown class="size-4" /></ComboboxTrigger>
    </ComboboxAnchor>
    <ComboboxPortal>
      <ComboboxContent
        class="sync-spaces z-50 p-1 bg-popover shadow-md rounded-md border w-[var(--reka-combobox-trigger-width)] max-h-64 overflow-y-auto"
        position="popper"
        :side-offset="4"
      >
        <ComboboxItem
          v-for="s in matches"
          :key="s.id"
          :value="s.id"
          :disabled="!s.available"
          :title="s.path"
          class="flex flex-col p-2 rounded-sm data-highlighted:bg-accent data-disabled:opacity-60"
        >
          {{ s.name }}{{ s.available ? '' : tr('offlineSuffix') }}
          <span class="text-xs truncate text-muted-foreground">{{ s.path }}</span>
        </ComboboxItem>
        <p v-if="!matches.length" class="p-2">{{ tr('noMatchingWorkspaces') }}</p>
      </ComboboxContent>
    </ComboboxPortal>
  </ComboboxRoot>
</template>
