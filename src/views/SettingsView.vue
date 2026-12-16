<script setup lang="ts">
import SectionPanel from '@/components/desktop/SectionPanel.vue'
import Notice from '@/components/desktop/Notice.vue'
import { Button } from '@/components/ui/button'
import { Switch } from '@/components/ui/switch'
import {
  Monitor,
  Moon,
  RefreshCw as Refresh,
  Sun as Sunny,
  Check,
  RotateCcw,
  Palette,
  AppWindow,
  Keyboard,
  Download,
} from '@lucide/vue'
import { computed } from 'vue'
import { presets, parseAppearance, type Appearance, type Palette as Colors } from '@/lib/palette'
import UpdatePanel from '../components/UpdatePanel.vue'
import ShortcutSettings from '../components/ShortcutSettings.vue'
import type { Bindings } from '../services/shortcuts'
import { trayEnabled, trayBusy, trayError, updateTrayPreference } from '../services/tray'
import { type ThemePreference } from '../types/preferences'

defineProps<{ theme: ThemePreference }>()
const design = defineModel<Appearance>('appearance', { required: true })
const sections = [
  { id: 'appearance', label: '外观', icon: Palette },
  { id: 'behavior', label: '窗口行为', icon: AppWindow },
  { id: 'updates', label: '应用更新', icon: Download },
  { id: 'bindings', label: '快捷键', icon: Keyboard },
]
const colors = computed(() =>
  design.value.preset === 'custom' ? design.value.custom : presets[design.value.preset],
)
function updateColor(key: keyof Colors, event: Event) {
  const { accent, tint } = colors.value
  design.value = {
    ...design.value,
    preset: 'custom',
    custom: { accent, tint, [key]: (event.target as HTMLInputElement).value },
  }
}
function jump(id: string) {
  document.getElementById(id)?.scrollIntoView({ block: 'start' })
}
const shortcuts = defineModel<Bindings>('shortcuts', { required: true })
const emit = defineEmits<{ theme: [preference: ThemePreference] }>()

const themes = [
  { value: 'system', label: '跟随系统', icon: Monitor },
  { value: 'light', label: '浅色', icon: Sunny },
  { value: 'dark', label: '深色', icon: Moon },
] as const
</script>
<template>
  <section class="settings-page" aria-label="应用设置">
    <nav class="settings-index" aria-label="设置分区">
      <h1>设置</h1>
      <Button v-for="item in sections" :key="item.id" variant="ghost" class="justify-start" @click="jump(item.id)">
        <component :is="item.icon" />
        {{ item.label }}
      </Button>
    </nav>
    <div class="grid gap-6 min-w-0">
      <SectionPanel id="appearance">
        <template #header>
          <div class="settings-row">
            <h2>外观</h2>
            <Button
              variant="ghost"
              size="sm"
              @click="
                design = parseAppearance(null);
                emit('theme', 'system')
              "
            >
              <RotateCcw />
              恢复默认
            </Button>
          </div>
        </template>
        <div class="settings-row">
          <strong>颜色模式</strong>
          <div class="segments" role="radiogroup" aria-label="颜色主题">
            <label v-for="item in themes" :key="item.value" :class="{ selected: theme === item.value }">
              <input
                class="sr-only"
                type="radio"
                name="mode"
                :value="item.value"
                :checked="theme === item.value"
                @change="emit('theme', item.value)"
              />
              <component :is="item.icon" class="size-4" />
              {{ item.label }}
            </label>
          </div>
        </div>
        <div class="mt-5 mb-2 font-semibold">主题配色</div>
        <div class="grid grid-cols-[repeat(auto-fit,minmax(80px,1fr))] gap-2">
          <button
            v-for="(palette, name) in { ...presets, custom: { ...design.custom, name: '自定义' } }"
            :key="name"
            :data-preset="name"
            :aria-pressed="design.preset === name"
            class="palette-option"
            @click="design = { ...design, preset: name }"
          >
            <span class="miniature" :style="{ '--swatch': palette.accent, '--tint': palette.tint }">
              <i></i>
              <b></b>
              <em></em>
            </span>
            <span class="flex items-center justify-center gap-1">
              {{ palette.name }}
              <Check v-if="design.preset === name" class="size-3" />
            </span>
          </button>
        </div>
        <div class="settings-row mt-5">
          <label>
            强调色
            <input aria-label="强调色" type="color" :value="colors.accent" @input="updateColor('accent', $event)" />
          </label>
          <label>
            背景色调
            <input aria-label="背景色调" type="color" :value="colors.tint" @input="updateColor('tint', $event)" />
          </label>
          <label>
            圆角 {{ design.radius }} px
            <input
              aria-label="圆角"
              class="w-24"
              type="range"
              min="0"
              max="16"
              :value="design.radius"
              @input="design = { ...design, radius: Number(($event.target as HTMLInputElement).value) }"
            />
          </label>
        </div>
        <p class="mt-3 text-xs text-muted-foreground">
          修改颜色会保存为自定义主题。明暗模式会自动调整文字和背景的对比度。
        </p>
        <div class="settings-row pt-4 mt-4 border-t">
          <strong>紧凑布局</strong>
          <Switch
            aria-label="紧凑布局"
            :model-value="design.compact"
            @update:model-value="design = { ...design, compact: $event }"
          />
        </div>
      </SectionPanel>
      <SectionPanel heading="窗口行为" id="behavior">
        <div class="settings-row">
          <div class="flex-1 min-w-40">
            <strong>关闭窗口时收起到托盘</strong>
            <p class="text-xs text-muted-foreground mt-1">
              关闭后继续在后台运行，右键托盘图标可退出。最小化始终保留在任务栏。
            </p>
          </div>
          <Button v-if="trayError" variant="outline" @click="updateTrayPreference()">
            <Refresh />
            重试
          </Button>
          <Switch
            v-else
            aria-label="关闭窗口时收起到托盘"
            :model-value="trayEnabled ?? false"
            :disabled="trayBusy || trayEnabled === undefined"
            @update:model-value="updateTrayPreference($event)"
          />
        </div>
        <Notice v-if="trayError" tone="error" :title="trayError" />
      </SectionPanel>
      <UpdatePanel id="updates" />
      <ShortcutSettings id="bindings" v-model="shortcuts" />
    </div>
  </section>
</template>
<style scoped>
.settings-page {
  display: grid;
  grid-template-columns: 144px minmax(0, 1fr);
  gap: 28px;
}
.settings-index {
  position: sticky;
  top: 0;
  align-self: start;
  display: grid;
  gap: 4px;
}
.settings-row,
.settings-row label {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  justify-content: space-between;
}
.palette-option {
  padding: 5px;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  font-size: 12px;
}
.palette-option:hover,
.palette-option[aria-pressed='true'] {
  color: var(--primary);
  border-color: var(--primary);
  background: var(--accent);
}
.miniature {
  display: grid;
  grid-template-columns: 28% auto;
  grid-template-rows: 1fr 1fr;
  height: 52px;
  margin-bottom: 7px;
  background: var(--background);
  border: 1px solid var(--border);
  border-radius: calc(var(--radius) * 0.65);
  overflow: hidden;
}
.miniature i {
  grid-row: span 2;
  background: color-mix(in srgb, var(--tint) 35%, var(--background));
}
.miniature b,
.miniature em {
  background: var(--swatch);
  margin: 10px 9px 6px;
  border-radius: 4px;
}
.miniature em {
  opacity: 0.25;
  margin-top: 0;
  margin-bottom: 14px;
}
@media (max-width: 900px) {
  .settings-page {
    grid-template-columns: 100%;
    gap: 12px;
  }
  .settings-index {
    position: static;
    display: flex;
    flex-wrap: wrap;
  }
  .settings-index h1 {
    width: 100%;
  }
}
</style>
