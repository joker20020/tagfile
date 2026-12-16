<script setup lang="ts">
import EmptyState from '@/components/desktop/EmptyState.vue'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { HardDrive } from '@lucide/vue'
interface Workspace {
  id: string
  name: string
  path: string
  available: boolean
}

defineProps<{ workspaces: Workspace[]; busy?: boolean }>()
const emit = defineEmits<{
  refresh: []
  locate: [workspaceId: string]
  forget: [workspaceId: string]
}>()
</script>

<template>
  <section class="workspace-settings" aria-label="工作空间管理">
    <h1>工作空间</h1>
    <header class="workspace-settings-header">
      <span class="text-muted-foreground">移动盘断开后仍保留登记，可以重新定位。</span>
      <Button type="button" size="sm" variant="outline" :disabled="busy" @click="emit('refresh')">刷新状态</Button>
    </header>
    <EmptyState v-if="!workspaces.length" description="暂无已登记的工作空间" />
    <ul v-else class="workspace-settings-list">
      <li v-for="workspace in workspaces" :key="workspace.id" class="workspace-settings-row">
        <HardDrive class="size-5 text-primary" />
        <div class="workspace-settings-info">
          <div class="workspace-settings-name">
            <strong :title="workspace.name">{{ workspace.name }}</strong>
            <Badge variant="secondary" :data-tone="workspace.available ? 'success' : 'info'">
              {{ workspace.available ? '在线' : '离线' }}
            </Badge>
          </div>
          <span class="text-muted-foreground text-xs truncate workspace-settings-path" :title="workspace.path">
            {{ workspace.path }}
          </span>
        </div>
        <div class="workspace-settings-actions">
          <Button
            type="button"
            size="sm"
            variant="outline"
            v-if="!workspace.available"
            :disabled="busy"
            :aria-label="`重新定位 ${workspace.name}`"
            @click="emit('locate', workspace.id)"
          >
            重新定位
          </Button>
          <Button
            class="text-destructive"
            type="button"
            size="sm"
            variant="ghost"
            :disabled="busy"
            :aria-label="`从列表移除 ${workspace.name}`"
            @click="emit('forget', workspace.id)"
          >
            从列表移除
          </Button>
        </div>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.workspace-settings-header,
.workspace-settings-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
}

.workspace-settings-list {
  list-style: none;
  margin: 12px 0 0;
  padding: 0;
}

.workspace-settings-row {
  border-top: 1px solid var(--border);
  padding: 12px 0;
}

.workspace-settings-info {
  flex: 1 1 160px;
  min-width: 0;
}

.workspace-settings-name {
  display: flex;
  align-items: center;
  gap: 8px;
}

.workspace-settings-name strong {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.workspace-settings-path {
  display: block;
  margin-top: 3px;
}

.workspace-settings-actions {
  display: flex;
  flex: 0 0 auto;
}
</style>
