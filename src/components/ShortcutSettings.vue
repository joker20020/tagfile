<script setup lang="ts">
import { t as tr } from '@/i18n'
import SectionPanel from '@/components/desktop/SectionPanel.vue'
import Disclosure from '@/components/desktop/Disclosure.vue'
import { Accordion } from '@/components/ui/accordion'
import { Button } from '@/components/ui/button'
import { confirmAction } from '@/services/notify'
import { ref } from 'vue'
import {
  combination,
  commands,
  conflict,
  defaults,
  valid,
  type Bindings,
  type Shortcut,
} from '../services/shortcuts'
import { notify } from '../services/notify'

const labels: Bindings = {
  get folder() {
    return tr('openWorkspaceFolder')
  },
  get search() {
    return tr('searchFiles')
  },
  get settings() {
    return tr('settings')
  },
  get devices() {
    return tr('devices')
  },
  get refresh() {
    return tr('refreshActivePane')
  },
  get parent() {
    return tr('goToParentFolder')
  },
  get dual() {
    return tr('toggleDualPane')
  },
  get switchPane() {
    return tr('switchPanes')
  },
  get catalog() {
    return tr('tagLibrary')
  },
  get create() {
    return tr('newFolder')
  },
  get selectAll() {
    return tr('selectPage')
  },
  get copy() {
    return tr('copy')
  },
  get cut() {
    return tr('cut')
  },
  get paste() {
    return tr('paste')
  },
  get rename() {
    return tr('rename')
  },
  get recycle() {
    return tr('moveToTrash')
  },
  get details() {
    return tr('viewDetails')
  },
  get analyze() {
    return tr('aiAnalysis')
  },
}

const bindings = defineModel<Bindings>({ required: true })
const recording = ref<Shortcut>()
const groups = [
  {
    get title() {
      return tr('global')
    },
    ids: commands.slice(0, 4),
  },
  {
    get title() {
      return tr('browseFiles')
    },
    ids: commands.slice(4, 9),
  },
  {
    get title() {
      return tr('fileActions')
    },
    ids: commands.slice(9),
  },
]

function assign(id: Shortcut, value: string) {
  const other = conflict(bindings.value, id, value)
  if (other) return notify('warning', tr('isAssignedToClearItFirst', { value, other: labels[other] }))
  bindings.value = { ...bindings.value, [id]: value }
  recording.value = undefined
}

function record(event: KeyboardEvent, id: Shortcut) {
  if (recording.value !== id || event.key === 'Tab') return
  event.preventDefault()
  event.stopPropagation()
  if (event.repeat) return
  if (event.key === 'Escape') {
    recording.value = undefined
    return
  }
  const value = combination(event)
  if (!value) return
  if (!valid(value)) return notify('warning', tr('useAFunctionKeyOrCombine'))
  assign(id, value)
}

async function reset() {
  try {
    await confirmAction(tr('allCustomShortcutsWillBeReset'), tr('resetShortcuts'), tr('reset'))
    bindings.value = { ...defaults }
  } catch {
    /* cancelled */
  }
}
</script>

<template>
  <SectionPanel class="shortcuts">
    <template #header>
      <div class="shortcut-row">
        <strong>{{ tr('shortcuts') }}</strong>
        <Button class="text-primary" type="button" size="sm" variant="ghost" @click="reset">
          {{ tr('resetAll') }}
        </Button>
      </div>
    </template>
    <span class="text-muted-foreground text-xs">{{ tr('clickAShortcutAndPressA') }}</span>
    <Accordion type="single" collapsible>
      <Disclosure v-for="group in groups" :key="group.title" :title="group.title" :value="group.title">
        <div v-for="id in group.ids" :key="id" class="shortcut-row">
          <span>{{ labels[id] }}</span>
          <Button
            type="button"
            size="sm"
            :variant="recording === id ? 'default' : 'outline'"
            :data-shortcut="id"
            :aria-label="tr('changeShortcut') + ' ' + labels[id]"
            @click="
              recording = id
              ;($event.currentTarget as HTMLElement).focus()
            "
            @blur="recording = undefined"
            @keydown="record($event, id)"
          >
            {{ recording === id ? tr('pressKeys') : bindings[id] || tr('unassigned') }}
          </Button>
          <Button
            class="px-1.5 h-7"
            type="button"
            size="sm"
            variant="ghost"
            :disabled="!bindings[id]"
            @click="assign(id, '')"
          >
            {{ tr('clearShortcut') }}
          </Button>
          <Button
            class="text-primary px-1.5 h-7"
            type="button"
            size="sm"
            variant="ghost"
            :disabled="bindings[id] === defaults[id]"
            @click="assign(id, defaults[id])"
          >
            {{ tr('reset') }}
          </Button>
        </div>
      </Disclosure>
    </Accordion>
  </SectionPanel>
</template>

<style scoped>
.shortcut-row {
  display: flex;
  align-items: center;
  gap: 12px;
  padding-block: 4px;
  flex-wrap: wrap;
}
.shortcut-row span {
  flex: 1;
}
.shortcut-row button {
  margin: 0;
}
.shortcut-row [data-shortcut] {
  min-width: 136px;
}
[data-slot='accordion'] {
  margin-top: 10px;
}
</style>
