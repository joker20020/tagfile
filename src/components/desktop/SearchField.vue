<script setup lang="ts">
import { t as tr } from '@/i18n'
import { Search, X } from '@lucide/vue'
import { Input } from '@/components/ui/input'
import { Button } from '@/components/ui/button'
defineOptions({ inheritAttrs: false })
const value = defineModel<string>({ required: true })
defineEmits<{ clear: [] }>()
</script>

<template>
  <div class="search-field relative flex items-center min-w-0">
    <Search class="pointer-events-none absolute left-2.5 size-4 text-muted-foreground" />
    <Input v-model="value" v-bind="$attrs" type="text" class="px-8" />
    <Button
      v-if="value && !$attrs.disabled"
      type="button"
      variant="ghost"
      size="icon-xs"
      class="absolute right-1"
      :aria-label="tr('clearSearch')"
      @click="
        value = '';
        $emit('clear')
      "
    >
      <X />
    </Button>
  </div>
</template>
