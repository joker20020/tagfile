<script setup lang="ts">
import { t as tr } from '@/i18n'
import { computed } from 'vue'
import { Columns3, RotateCcw } from '@lucide/vue'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuTrigger,
  DropdownMenuItem,
  DropdownMenuCheckboxItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
} from '@/components/ui/dropdown-menu'
import { Button } from '@/components/ui/button'
import { defaultColumns, standardColumns, type Column } from '@/lib/fileColumns'
import { columnLabel, columnWidths, resetWidths, selectedColumns } from '@/services/columns'

const props = defineProps<{ fields: string[] }>()
const options = computed<Column[]>(() => [
  ...new Set<Column>([
    ...props.fields.map((name): Column => ('field:' + name) as Column),
    ...selectedColumns.value.filter((id) => id.startsWith('field:')),
  ]),
])
function toggle(id: Column, checked: boolean | 'indeterminate') {
  const next = new Set(selectedColumns.value)
  if (checked === true) next.add(id)
  else next.delete(id)
  selectedColumns.value = [...next]
}
</script>

<template>
  <DropdownMenu>
    <DropdownMenuTrigger as-child>
      <Button size="icon-sm" variant="ghost" :aria-label="tr('columns')" :title="tr('columns')" data-columns>
        <Columns3 />
      </Button>
    </DropdownMenuTrigger>
    <DropdownMenuContent align="end" class="w-56" :aria-label="tr('fileListColumns')">
      <DropdownMenuLabel>{{ tr('columns') }}</DropdownMenuLabel>
      <DropdownMenuCheckboxItem disabled :model-value="true">{{ tr('name') }}</DropdownMenuCheckboxItem>
      <DropdownMenuCheckboxItem
        v-for="id in standardColumns"
        :key="id"
        :data-column-option="id"
        :model-value="selectedColumns.includes(id)"
        @select.prevent
        @update:model-value="toggle(id, $event)"
      >
        {{ columnLabel(id) }}
      </DropdownMenuCheckboxItem>
      <template v-if="options.length">
        <DropdownMenuSeparator />
        <DropdownMenuLabel>{{ tr('customFields') }}</DropdownMenuLabel>
        <DropdownMenuCheckboxItem
          v-for="id in options"
          :key="id"
          :data-column-option="id"
          :model-value="selectedColumns.includes(id)"
          @select.prevent
          @update:model-value="toggle(id, $event)"
        >
          <span class="truncate" :title="columnLabel(id)">{{ columnLabel(id) }}</span>
        </DropdownMenuCheckboxItem>
      </template>
      <DropdownMenuSeparator />
      <DropdownMenuItem data-widths-reset :disabled="!Object.keys(columnWidths).length" @select="resetWidths">
        <Columns3 />
        {{ tr('resetWidths') }}
      </DropdownMenuItem>
      <DropdownMenuItem data-columns-reset @select="selectedColumns = [...defaultColumns]">
        <RotateCcw />
        {{ tr('resetColumns') }}
      </DropdownMenuItem>
    </DropdownMenuContent>
  </DropdownMenu>
</template>
