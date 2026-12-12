<script setup lang="ts">
import { ref, watch } from 'vue'
import { bridge } from './bridge'

interface Model { endpoint: string; model: string; hasKey: boolean }
interface Suggestion { id: string; kind: string; key: string; value: unknown; evidence: unknown; status: string }
interface Preview { entryId: string; path?: string; model?: string; endpoint?: string; error?: string;
  segments?: { page?: number; segment: number; text: string }[];
  images?: { page?: number; width: number; height: number; data: string }[] }
const props = defineProps<{ workspaceId: string; entryIds: string[]; directoryId: string | null;
  targetLabel: string; canBindExternal: boolean }>()
const emit = defineEmits<{ changed: [] }>()
const settings = ref<Record<string, Model | null>>({})
const role = ref('text')
const endpoint = ref('')
const model = ref('')
const apiKey = ref('')
const error = ref('')
const notice = ref('')
const busy = ref(false)
const background = ref(false)
const autoWrite = ref(false)
const allowExternal = ref(false)
const previews = ref<Preview[]>([])
const previewToken = ref('')
const approved = ref(false)
const suggestions = ref<Suggestion[]>([])
const editing = ref('')
const editedValue = ref('')
const statuses: Record<string, string> = { pending: '待确认', committed: '已采纳', rejected: '已拒绝', stale: '已过期', undone: '已撤销' }

async function call<T>(action: string, values: Record<string, unknown> = {}, workspace = false) {
  const args = { scope: 'active', action, values, ...(workspace ? { workspaceId: props.workspaceId } : {}) }
  return bridge.invoke<T>(workspace ? 'ai.workspace' : 'ai.settings', args, { timeoutMs: 180_000 })
}

async function run(work: () => Promise<void>) {
  busy.value = true
  error.value = ''
  notice.value = ''
  try { await work() }
  catch { error.value = 'AI 操作未完成。请检查模型能力、凭据、文件状态及授权范围。' }
  finally { busy.value = false }
}

function showModel() {
  const config = settings.value[role.value]
  endpoint.value = config?.endpoint ?? ''
  model.value = config?.model ?? ''
  apiKey.value = ''
}

async function reload() {
  settings.value = await call<Record<string, Model | null>>('state')
  showModel()
  if (props.workspaceId) await refresh()
}

async function refresh() {
  suggestions.value = await call<Suggestion[]>('suggestions', {}, true)
}

async function configure() {
  await run(async () => {
    settings.value = await call('configure', { role: role.value, endpoint: endpoint.value, model: model.value,
      ...(apiKey.value ? { apiKey: apiKey.value } : {}) })
    showModel()
    notice.value = '模型配置已保存。'
  })
}

async function preview() {
  await run(async () => {
    approved.value = false
    const result = await call<{ entries: Preview[]; token: string }>('preview', {
      entryIds: props.entryIds, directoryId: props.directoryId,
    }, true)
    previews.value = result.entries
    previewToken.value = result.token
  })
}

async function analyze() {
  if (!approved.value || !previewToken.value) return
  await run(async () => {
    await call('analyze', { entryIds: previews.value.filter(item => !item.error).map(item => item.entryId),
      directoryId: props.directoryId, previewToken: previewToken.value }, true)
    approved.value = false
    previews.value = []
    notice.value = '已加入分析任务，完成后可刷新建议列表。'
  })
}

async function review(suggestion: Suggestion, decision: string, change = false) {
  await run(async () => {
    let value: unknown = editedValue.value
    if (change && typeof suggestion.value !== 'string') value = JSON.parse(editedValue.value)
    await call('review', { suggestionId: suggestion.id, decision, ...(change ? { value } : {}) }, true)
    editing.value = ''
    await refresh()
    emit('changed')
  })
}

async function savePermission() {
  if (props.directoryId === null) return
  await run(async () => {
    await call('permission', { directoryId: props.directoryId, background: background.value,
      autoWrite: autoWrite.value, allowExternal: allowExternal.value }, true)
    notice.value = '空间授权已保存。'
  })
}

watch(role, showModel)
watch(() => props.workspaceId, () => { previews.value = []; void run(reload) }, { immediate: true })
watch(() => [props.entryIds.join(','), props.directoryId], () => { approved.value = false; previewToken.value = ''; previews.value = [] })
</script>

<template>
  <section class="tool-panel" aria-label="AI 文件理解">
    <h2>AI 文件理解</h2>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="notice" aria-live="polite">{{ notice }}</p>
    <details><summary>模型配置</summary>
      <form @submit.prevent="configure">
        <label>模型用途 <select v-model="role"><option value="text">文本</option><option value="vision">多模态</option></select></label>
        <label>API 端点 <input v-model="endpoint" type="url" required placeholder="http://127.0.0.1:8000/v1"></label>
        <label>模型名称 <input v-model="model" required></label>
        <label>密钥 <input v-model="apiKey" type="password" autocomplete="off" :placeholder="settings[role]?.hasKey ? '已保存' : ''"></label>
        <button :disabled="busy">保存配置</button>
        <button type="button" class="secondary" :disabled="busy || !settings[role]" @click="run(async () => {
          const capabilities = await call<Record<string, boolean>>('test', { role });
          notice = '模型能力：' + Object.entries(capabilities).filter(([, value]) => value).map(([key]) => key).join('、')
        })">测试连接</button>
      </form>
    </details>
    <template v-if="workspaceId">
      <details><summary>目录或链接授权</summary>
        <p>{{ targetLabel }}</p>
        <label><input type="checkbox" v-model="background">后台分析</label>
        <label><input type="checkbox" v-model="autoWrite">自动填写缺失值</label>
        <label v-if="canBindExternal"><input type="checkbox" v-model="allowExternal">允许分析此链接的外部内容</label>
        <button :disabled="busy || directoryId === null" @click="savePermission">保存当前授权</button>
      </details>
      <div class="toolbar">
        <button :disabled="busy" @click="preview">预览分析输入</button>
        <button class="secondary" :disabled="busy" @click="run(refresh)">刷新建议</button>
      </div>
      <section v-if="previews.length" aria-label="将发送的文件内容">
        <details v-for="item in previews" :key="item.entryId" open>
          <summary>{{ item.path || item.entryId }}　{{ item.model }}</summary>
          <p>{{ item.error || item.endpoint }}</p>
          <pre v-for="segment in item.segments" :key="`${segment.page}-${segment.segment}`">{{ segment.text }}</pre>
          <figure v-for="image in item.images" :key="image.page">
            <img class="analysis-preview" :src="image.data" :alt="'待分析图像 ' + (image.page ?? '')">
            <figcaption>{{ image.width }} × {{ image.height }}<span v-if="image.page"> · 页 {{ image.page }}</span></figcaption>
          </figure>
        </details>
        <label><input type="checkbox" v-model="approved">将上述内容发送到所列模型</label>
        <button :disabled="busy || !approved || !previews.some(item => !item.error)" @click="analyze">开始分析</button>
      </section>
      <ul class="suggestions"><li v-for="suggestion in suggestions" :key="suggestion.id">
        <strong>{{ suggestion.key }}</strong> {{ suggestion.value }} · {{ statuses[suggestion.status] || suggestion.status }}
        <small v-if="suggestion.evidence">{{ suggestion.evidence }}</small>
        <div v-if="suggestion.status === 'pending'" class="inline-controls">
          <button :disabled="busy" @click="review(suggestion, 'accept')">采纳</button>
          <button class="secondary" :disabled="busy" @click="review(suggestion, 'reject')">拒绝</button>
          <button class="secondary" @click="editing = suggestion.id; editedValue = typeof suggestion.value === 'string' ? suggestion.value : JSON.stringify(suggestion.value)">编辑</button>
        </div>
        <form v-if="editing === suggestion.id" @submit.prevent="review(suggestion, 'accept', true)">
          <input v-model="editedValue" aria-label="修改建议值"><button :disabled="busy">采纳修改</button>
        </form>
        <button v-if="suggestion.status === 'committed'" class="secondary" :disabled="busy" @click="review(suggestion, 'undo')">撤销</button>
      </li></ul>
    </template>
  </section>
</template>
