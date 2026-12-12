<script setup lang="ts">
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
    <header class="workspace-settings-header">
      <el-text type="info">移动盘断开后仍保留登记，可以重新定位。</el-text>
      <el-button :disabled="busy" @click="emit('refresh')">刷新状态</el-button>
    </header>
    <el-empty v-if="!workspaces.length" description="暂无已登记的工作空间" :image-size="56" />
    <ul v-else class="workspace-settings-list">
      <li v-for="workspace in workspaces" :key="workspace.id" class="workspace-settings-row">
        <div class="workspace-settings-info">
          <div class="workspace-settings-name">
            <strong :title="workspace.name">{{ workspace.name }}</strong>
            <el-tag size="small" :type="workspace.available ? 'success' : 'info'">
              {{ workspace.available ? '在线' : '离线' }}
            </el-tag>
          </div>
          <el-text class="workspace-settings-path" size="small" type="info" truncated :title="workspace.path">
            {{ workspace.path }}
          </el-text>
        </div>
        <div class="workspace-settings-actions">
          <el-button v-if="!workspace.available" :disabled="busy" :aria-label="`重新定位 ${workspace.name}`"
                     @click="emit('locate', workspace.id)">重新定位</el-button>
          <el-button :disabled="busy" :aria-label="`从列表移除 ${workspace.name}`" type="danger" plain
                     @click="emit('forget', workspace.id)">从列表移除</el-button>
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
  border-top: 1px solid var(--el-border-color-light);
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
