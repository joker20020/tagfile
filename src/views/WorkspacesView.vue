<script setup lang="ts">
import { t as tr } from '@/i18n'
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
  <section class="workspace-settings" :aria-label="tr('manageWorkspaces')">
    <h1>{{ tr('workspaces') }}</h1>
    <header class="workspace-settings-header">
      <span class="text-muted-foreground">{{ tr('removableDrivesStayRegisteredWhenDisconnected') }}</span>
      <Button type="button" size="sm" variant="outline" :disabled="busy" @click="emit('refresh')">
        {{ tr('refreshStatus') }}
      </Button>
    </header>
    <EmptyState v-if="!workspaces.length" :description="tr('noRegisteredWorkspaces')" />
    <ul v-else class="workspace-settings-list">
      <li v-for="workspace in workspaces" :key="workspace.id" class="workspace-settings-row">
        <span class="grid size-9 shrink-0 place-items-center rounded-lg bg-accent text-primary">
          <HardDrive class="size-5" />
        </span>
        <div class="workspace-settings-info">
          <div class="workspace-settings-name">
            <strong :title="workspace.name">{{ workspace.name }}</strong>
            <Badge variant="secondary" :data-tone="workspace.available ? 'success' : 'info'">
              {{ workspace.available ? tr('online') : tr('offline') }}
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
            :aria-label="tr('locate', { name: workspace.name })"
            @click="emit('locate', workspace.id)"
          >
            {{ tr('locateFolder') }}
          </Button>
          <Button
            class="text-destructive"
            type="button"
            size="sm"
            variant="ghost"
            :disabled="busy"
            :aria-label="tr('removeWorkspaceNamed', { name: workspace.name })"
            @click="emit('forget', workspace.id)"
          >
            {{ tr('removeFromList') }}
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
  background: var(--background);
  border: 1px solid var(--border);
  border-radius: var(--radius);
}

.workspace-settings-row {
  padding: 14px 18px;
}

.workspace-settings-row + .workspace-settings-row {
  border-top: 1px solid var(--border);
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
  margin-inline-start: auto;
}
</style>
