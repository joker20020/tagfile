<script setup lang="ts">
import { t as tr } from '@/i18n'
import { ChevronLeft, ChevronRight } from '@lucide/vue'
import { Button } from '@/components/ui/button'
defineProps<{ total: number; page: number; pageSize: number; disabled: boolean }>()
defineEmits<{ go: [page: number] }>()
</script>

<template>
  <div class="pager flex items-center gap-1 text-xs tabular-nums text-muted-foreground">
    {{ tr('totalItems', { total }) }}
    <template v-if="total > pageSize || page > 1">
      <Button
        type="button"
        size="icon-xs"
        variant="ghost"
        :aria-label="tr('previousPage')"
        :disabled="disabled || page <= 1"
        @click="$emit('go', page - 1)"
      >
        <ChevronLeft />
      </Button>
      <input
        type="number"
        :aria-label="tr('pageNumber')"
        min="1"
        :max="Math.ceil(total / pageSize)"
        class="w-12 text-center"
        :value="page"
        :disabled="disabled"
        @change="
          ($event.target as HTMLInputElement).checkValidity() &&
          $emit('go', Number(($event.target as HTMLInputElement).value) || 1)
        "
      />
      / {{ Math.ceil(total / pageSize) }}
      <Button
        type="button"
        size="icon-xs"
        variant="ghost"
        :aria-label="tr('nextPage')"
        :disabled="disabled || page * pageSize >= total"
        @click="$emit('go', page + 1)"
      >
        <ChevronRight />
      </Button>
    </template>
  </div>
</template>
