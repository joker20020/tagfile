<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { HardDrive, Plus, Unplug, X } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { t } from '@/i18n'

const props = defineProps<{
  spaces: { id: string; name: string; path: string; available: boolean }[]
  active: string
  label: string
  busy: boolean
}>()
const emit = defineEmits<{ select: [id: string]; close: [id: string]; add: [] }>()
const strip = ref<HTMLElement>()

function revealActive() {
  strip.value?.querySelector('[aria-selected="true"]')?.parentElement?.scrollIntoView({
    inline: 'nearest',
    block: 'nearest',
  })
}
onMounted(revealActive)
watch(() => props.active, revealActive, { flush: 'post' })

function scrollTabs(event: WheelEvent) {
  const el = strip.value
  if (!el || event.deltaX || event.ctrlKey || el.scrollWidth <= el.clientWidth) return
  event.preventDefault()
  el.scrollLeft += event.deltaY
}
</script>

<template>
  <div class="pane-workspace border-b bg-muted/50">
    <div ref="strip" class="min-w-0 overflow-x-auto [scrollbar-width:none]" @wheel="scrollTabs">
      <Tabs :model-value="active" activation-mode="manual" @update:model-value="emit('select', String($event))">
        <TabsList :aria-label="label" class="h-9 gap-1 bg-transparent p-0.5">
          <div
            v-for="space in spaces"
            :key="space.id"
            class="workspace-tab group relative flex h-8 items-center rounded-md pr-1"
            :class="space.id === active ? 'text-primary' : 'hover:bg-accent'"
            :title="space.path"
            @auxclick.middle.prevent="emit('close', space.id)"
          >
            <TabsTrigger
              :value="space.id"
              :data-workspace-tab="space.id"
              :disabled="busy"
              class="min-w-0 px-2 text-xs"
              @click="!$event.detail && emit('select', space.id)"
              @keydown.delete.stop.prevent="emit('close', space.id)"
            >
              <component :is="space.available ? HardDrive : Unplug" class="size-3.5" />
              <span class="max-w-[min(38cqw,12rem)] truncate">
                {{ space.name }}{{ space.available ? '' : t('offlineSuffix') }}
              </span>
            </TabsTrigger>
            <Button
              variant="ghost"
              size="icon-xs"
              class="size-5 text-muted-foreground opacity-60 group-hover:opacity-100 focus-visible:opacity-100"
              :disabled="busy"
              :aria-label="t('closeWorkspaceTab', { name: space.name })"
              :title="t('closeWorkspaceTab', { name: space.name })"
              @click="emit('close', space.id)"
            >
              <X class="size-3.5" />
            </Button>
          </div>
        </TabsList>
      </Tabs>
    </div>
    <Button
      data-new-tab
      size="icon-sm"
      variant="ghost"
      class="shrink-0 text-muted-foreground"
      :disabled="busy"
      :title="t('newWorkspaceTab')"
      :aria-label="t('newWorkspaceTab')"
      @click="emit('add')"
    >
      <Plus />
    </Button>
  </div>
</template>

<style scoped>
/* The label and close button share one selection indicator. */
.workspace-tab [data-workspace-tab] {
  height: 100%;
  color: inherit;
  background: transparent;
  border: 0;
  box-shadow: none;
  outline: none;
}
.workspace-tab:has([aria-selected='true'])::after {
  content: '';
  position: absolute;
  inset: auto 5px 0;
  height: 2px;
  border-radius: 2px;
  background: var(--primary);
  pointer-events: none;
}
.workspace-tab:has([data-workspace-tab]:focus-visible) {
  outline: 2px solid var(--ring);
  outline-offset: -2px;
}
</style>
