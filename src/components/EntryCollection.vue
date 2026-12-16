<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { useVirtualizer } from '@tanstack/vue-virtual'
import type { Entry } from '@/types/entry'

const props = defineProps<{ entries: Entry[]; grid: boolean; compact: boolean }>()
const scroll = ref<HTMLElement>()
const height = computed(() => (props.compact ? 31 : 40))
const virtual = useVirtualizer(
  computed(() => ({
    count: props.entries.length,
    getScrollElement: () => scroll.value ?? null,
    estimateSize: () => height.value,
    enabled: !props.grid && props.entries.length > 40,
    overscan: 6,
  })),
)
watch(height, () => virtual.value.measure())
watch(
  () => props.entries[0]?.id,
  () => {
    if (scroll.value) scroll.value.scrollTop = 0
  },
)
</script>
<template>
  <div ref="scroll" class="entries" :class="grid ? 'pane-grid' : 'pane-list'">
    <div v-if="!grid" class="column-labels">
      <span></span>
      <span>名称</span>
      <span>标签</span>
      <span class="entry-type">类型</span>
    </div>
    <div v-if="!grid && entries.length > 40" class="relative" :style="{ height: virtual.getTotalSize() + 'px' }">
      <div
        v-for="item in virtual.getVirtualItems()"
        :key="item.index"
        class="absolute inset-x-0 top-0"
        :style="{ transform: 'translateY(' + item.start + 'px)' }"
      >
        <slot :row="entries[item.index]" />
      </div>
    </div>
    <template v-else>
      <template v-for="row in entries" :key="(row.workspaceId || '') + row.id"><slot :row="row" /></template>
    </template>
  </div>
</template>
