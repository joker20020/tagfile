<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { bridge } from './bridge'
import Icon from './Icon.vue'

interface Model { endpoint: string; model: string; hasKey: boolean }
interface Suggestion {
  id: string; kind: string; key: string; value: unknown; status: string
  evidence?: { excerpt?: string; page?: number | null; segment?: number | null }
  source?: { model?: string }
}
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
const modelCount = computed(() => Object.values(settings.value).filter(Boolean).length)
const pendingCount = computed(() => suggestions.value.filter(suggestion => suggestion.status === 'pending').length)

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
    const result = await call<{ entries: Preview[]; token: string | null }>('preview', {
      entryIds: props.entryIds, directoryId: props.directoryId,
    }, true)
    previews.value = result.entries
    previewToken.value = result.token ?? ''
  })
}

async function analyze() {
  if (!approved.value || !previewToken.value) return
  await run(async () => {
    await call('analyze', { entryIds: previews.value.filter(item => !item.error).map(item => item.entryId),
      directoryId: props.directoryId, previewToken: previewToken.value }, true)
    clearPreview()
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

function clearPreview() {
  approved.value = false
  previewToken.value = ''
  previews.value = []
}

watch(role, showModel)
watch(() => props.workspaceId, () => {
  clearPreview()
  suggestions.value = []
  editing.value = ''
  void run(reload)
}, { immediate: true })
watch(() => [props.entryIds.join(','), props.directoryId], clearPreview)
</script>

<template>
  <section class="ai-view" aria-label="AI 文件理解" :aria-busy="busy">
    <div class="ai-heading">
      <span class="ai-glyph ai-glyph--hero"><Icon name="sparkles" /></span>
      <div>
        <h2>AI 文件理解</h2>
        <p>预览分析输入，审阅模型生成的标签与字段建议</p>
      </div>
    </div>
    <p v-if="error" class="ai-message ai-message--error" role="alert"><Icon name="alert" />{{ error }}</p>
    <p v-if="notice" class="ai-message" role="status"><Icon name="check" />{{ notice }}</p>

    <details class="ai-card ai-settings" :open="modelCount === 0">
      <summary>
        <span class="ai-glyph"><Icon name="settings" /></span>
        <strong>模型配置</strong>
        <span class="ai-badge" :class="{ 'ai-badge--ready': modelCount }">{{ modelCount ? '已配置 ' + modelCount + ' 种' : '未配置' }}</span>
        <Icon name="chevron-down" class="summary-chevron" />
      </summary>
      <div class="ai-card-body">
        <form class="ai-config-form" @submit.prevent="configure">
          <label class="ai-field">模型用途
            <select v-model="role" :disabled="busy">
              <option value="text">文本</option>
              <option value="vision">多模态</option>
            </select>
          </label>
          <label class="ai-field">模型名称 <input v-model="model" required></label>
          <label class="ai-field ai-span">API 端点 <input v-model="endpoint" type="url" required placeholder="http://127.0.0.1:8000/v1"></label>
          <label class="ai-field ai-span">密钥
            <input v-model="apiKey" type="password" autocomplete="off" :placeholder="settings[role]?.hasKey ? '已保存' : ''">
          </label>
          <div class="ai-actions ai-span">
            <button :disabled="busy">保存配置</button>
            <button type="button" class="secondary" :disabled="busy || !settings[role]" @click="run(async () => {
              const capabilities = await call<Record<string, boolean>>('test', { role })
              notice = '模型能力：' + Object.entries(capabilities).filter(([, value]) => value).map(([key]) => key).join('、')
            })"><Icon name="bolt" /> 测试连接</button>
          </div>
        </form>
      </div>
    </details>

    <template v-if="workspaceId">
      <section class="ai-card analysis-card" aria-labelledby="ai-analysis-target">
        <div class="analysis-heading">
          <span class="ai-glyph"><Icon :name="entryIds.length ? 'file' : 'folder'" /></span>
          <div>
            <h3 id="ai-analysis-target">分析范围</h3>
            <p v-if="entryIds.length" class="analysis-target">已选 {{ entryIds.length }} 个文件</p>
            <p v-else class="analysis-target" :title="targetLabel">{{ targetLabel || '当前工作空间' }}</p>
          </div>
          <button type="button" :disabled="busy" @click="preview"><Icon name="eye" /> 预览分析输入</button>
        </div>
        <details class="ai-permission">
          <summary><Icon name="shield" /> 目录或链接授权 <Icon name="chevron-down" class="summary-chevron" /></summary>
          <div class="ai-permission-body">
            <p v-if="targetLabel" class="ai-muted">{{ targetLabel }}</p>
            <label class="ai-option"><input type="checkbox" v-model="background">后台分析</label>
            <label class="ai-option"><input type="checkbox" v-model="autoWrite">自动填写缺失值</label>
            <label v-if="canBindExternal" class="ai-option"><input type="checkbox" v-model="allowExternal">允许分析此链接的外部内容</label>
            <div class="ai-actions">
              <button type="button" class="secondary" :disabled="busy || directoryId === null" @click="savePermission">保存当前授权</button>
            </div>
          </div>
        </details>
      </section>

      <section v-if="previews.length" class="ai-card ai-preview" aria-label="将发送的文件内容">
        <div class="ai-card-heading">
          <span class="ai-glyph"><Icon name="eye" /></span>
          <h3>将发送的文件内容</h3>
          <span class="ai-badge">{{ previews.length }} 个文件</span>
        </div>
        <div class="preview-list">
          <details v-for="item in previews" :key="item.entryId" class="preview-file" open>
            <summary>
              <Icon :name="item.error ? 'alert' : 'file'" />
              <strong>{{ item.path || item.entryId }}</strong>
              <span v-if="item.model" class="ai-badge">{{ item.model }}</span>
              <Icon name="chevron-down" class="summary-chevron" />
            </summary>
            <div class="preview-file-body">
              <p v-if="item.error" class="preview-error">{{ item.error }}</p>
              <p v-else-if="item.endpoint" class="preview-endpoint"><span>发送至</span> <code>{{ item.endpoint }}</code></p>
              <pre v-for="segment in item.segments" :key="segment.segment">{{ segment.text }}</pre>
              <div v-if="item.images?.length" class="preview-images">
                <figure v-for="(image, index) in item.images" :key="index">
                  <img class="analysis-preview" :src="image.data" :alt="'待分析图像 ' + (image.page ?? index + 1)">
                  <figcaption>{{ image.width }} × {{ image.height }}<span v-if="image.page"> · 页 {{ image.page }}</span></figcaption>
                </figure>
              </div>
            </div>
          </details>
        </div>
        <div class="ai-approval">
          <label class="ai-option"><input type="checkbox" v-model="approved">将上述内容发送到所列模型</label>
          <button type="button" :disabled="busy || !approved || !previews.some(item => !item.error)" @click="analyze">
            <Icon name="sparkles" /> 开始分析
          </button>
        </div>
      </section>

      <section class="ai-card ai-suggestions" aria-labelledby="ai-suggestions-title">
        <div class="ai-card-heading">
          <span class="ai-glyph"><Icon name="list" /></span>
          <h3 id="ai-suggestions-title">分析建议</h3>
          <span v-if="pendingCount" class="ai-badge ai-badge--ready">{{ pendingCount }} 项待确认</span>
          <button class="secondary ai-refresh" type="button" :disabled="busy" @click="run(refresh)">
            <Icon name="refresh" /> 刷新建议
          </button>
        </div>
        <div v-if="!suggestions.length" class="ai-empty">
          <Icon name="list" />
          <strong>暂无建议</strong>
          <p>分析完成后可在这里采纳、编辑或拒绝建议。</p>
        </div>
        <ul v-else class="suggestions">
          <li v-for="suggestion in suggestions" :key="suggestion.id">
            <div class="suggestion-heading">
              <span class="ai-badge">{{ suggestion.kind === 'tag' ? '标签' : '字段' }}</span>
              <strong>{{ suggestion.key }}</strong>
              <span class="suggestion-value" v-if="suggestion.kind !== 'tag' || suggestion.value !== suggestion.key">{{ suggestion.value ?? '空值' }}</span>
              <span class="ai-badge suggestion-status"
                    :class="{ 'ai-badge--ready': suggestion.status === 'pending' || suggestion.status === 'committed' }">
                {{ statuses[suggestion.status] || suggestion.status }}
              </span>
            </div>
            <div v-if="suggestion.evidence || suggestion.source?.model" class="suggestion-evidence">
              <div class="evidence-meta">
                <Icon name="file" />
                <span v-if="suggestion.evidence?.page != null">第 {{ suggestion.evidence.page }} 页</span>
                <span v-if="suggestion.evidence?.segment != null">第 {{ suggestion.evidence.segment }} 段</span>
                <span v-if="suggestion.source?.model">{{ suggestion.source.model }}</span>
              </div>
              <blockquote v-if="suggestion.evidence?.excerpt">{{ suggestion.evidence.excerpt }}</blockquote>
            </div>
            <form v-if="editing === suggestion.id" class="ai-edit" @submit.prevent="review(suggestion, 'accept', true)">
              <input v-model="editedValue" aria-label="修改建议值">
              <button :disabled="busy">采纳修改</button>
              <button class="secondary" type="button" :disabled="busy" @click="editing = ''">取消</button>
            </form>
            <div v-else-if="suggestion.status === 'pending'" class="ai-actions">
              <button type="button" :disabled="busy" @click="review(suggestion, 'accept')"><Icon name="check" /> 采纳</button>
              <button type="button" class="secondary" :disabled="busy"
                      @click="editing = suggestion.id; editedValue = typeof suggestion.value === 'string' ? suggestion.value : JSON.stringify(suggestion.value)">编辑</button>
              <button type="button" class="secondary" :disabled="busy" @click="review(suggestion, 'reject')">拒绝</button>
            </div>
            <button v-else-if="suggestion.status === 'committed'" type="button" class="secondary"
                    :disabled="busy" @click="review(suggestion, 'undo')">撤销</button>
          </li>
        </ul>
      </section>
    </template>
    <div v-else class="ai-empty ai-no-workspace">
      <Icon name="folder" />
      <strong>尚未选择工作空间</strong>
      <p>打开工作空间后可以分析文件。</p>
    </div>
  </section>
</template>

<style scoped>
.ai-view { display: grid; gap: 16px; min-width: 0; color: var(--ink, #18312f); }
.ai-heading, .analysis-heading, .ai-card-heading, .ai-actions, .ai-message { display: flex; align-items: center; gap: 10px; }
.ai-heading { gap: 13px; min-height: 54px; margin-bottom: 4px; }
.ai-heading h2 { margin: 0; font-size: 1.55rem; letter-spacing: -.025em; line-height: 1.2; }
.ai-heading p { margin: 4px 0 0; color: var(--muted, #52615f); font-size: .84rem; }
.ai-glyph {
  display: inline-grid; place-items: center; flex: 0 0 auto; width: 34px; height: 34px;
  border-radius: 9px; color: var(--accent-ink, #116558); background: var(--accent-soft, #dff3e9);
}
.ai-glyph--hero { width: 46px; height: 46px; border-radius: 12px; }
.ai-glyph :deep(svg) { width: 17px; height: 17px; }
.ai-glyph--hero :deep(svg) { width: 23px; height: 23px; }
.ai-card {
  display: grid; gap: 12px; min-width: 0; padding: 16px 17px;
  border-radius: 12px; border: 1px solid var(--line, #dfe8e4); background: var(--surface, #fff);
}
.ai-card-heading { flex-wrap: wrap; }
.ai-card h3 { margin: 0; font-size: 1.02rem; }
.ai-card-heading h3 { flex: 1; }
.ai-settings { padding: 0; }
.ai-settings > summary { display: flex; gap: 10px; align-items: center; min-height: 60px; padding: 0 17px; }
.ai-settings > summary strong { flex: 1; font-size: 1rem; }
.ai-settings > summary:focus-visible { border-radius: 10px; }
.ai-card-body { padding: 13px 17px 16px; border-top: 1px solid var(--line, #dfe8e4); }
.ai-config-form { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 2fr); gap: 12px; align-items: end; }
.ai-span { grid-column: 1 / -1; }
.ai-field { display: grid; gap: 5px; font-size: .8rem; font-weight: 600; min-width: 0; }
.ai-field input, .ai-field select { width: 100%; box-sizing: border-box; min-width: 0; font-weight: 400; }
.ai-badge {
  flex: 0 0 auto; width: fit-content; max-width: 100%; overflow-wrap: anywhere; padding: 3px 8px;
  border-radius: 999px; color: var(--muted, #52615f); background: var(--tint, #edf3ef); font-size: .77rem;
}
.ai-badge--ready, .ai-message { color: var(--accent-ink, #116558); background: var(--accent-soft, #dff3e9); }
.ai-message { margin: 0; padding: 9px 12px; border-radius: 8px; font-size: .84rem; }
.ai-message--error { color: var(--danger, #a63035); background: var(--surface, #fff); border: 1px solid currentColor; }
.analysis-heading { display: flex; flex-wrap: wrap; row-gap: 10px; align-items: center; }
.analysis-heading > div { flex: 1 1 10rem; min-width: 0; }
.analysis-target, .ai-muted { color: var(--muted, #52615f); font-size: .81rem; margin: 4px 0 0; overflow-wrap: anywhere; }
.ai-permission { min-width: 0; border-top: 1px solid var(--line, #dfe8e4); }
.ai-settings summary, .ai-permission summary, .preview-file summary { cursor: pointer; list-style: none; }
.ai-settings summary::-webkit-details-marker, .ai-permission summary::-webkit-details-marker, .preview-file summary::-webkit-details-marker { display: none; }
.ai-permission summary, .preview-file summary { display: flex; align-items: center; min-height: 39px; gap: 8px; font-size: .83rem; font-weight: 600; }
.ai-permission-body { display: grid; gap: 9px; padding: 6px 0 2px; }
.ai-permission-body p { margin: 0; }
.summary-chevron { margin-left: auto; flex: 0 0 auto; color: var(--muted, #52615f); }
details[open] > summary .summary-chevron { transform: rotate(180deg); }
.ai-option { display: flex; align-items: center; gap: 8px; font-size: .82rem; }
.ai-option input { margin: 0; flex: 0 0 auto; }
.ai-actions { flex-wrap: wrap; gap: 7px; }
.ai-view button { display: inline-flex; align-items: center; gap: 6px; }
.ai-view button :deep(svg), .ai-permission summary :deep(svg), .preview-file summary :deep(svg),
.ai-settings summary .summary-chevron, .evidence-meta :deep(svg), .ai-message :deep(svg) {
  width: 15px; height: 15px; flex: 0 0 auto;
}
.preview-list { display: grid; gap: 8px; }
.preview-file { min-width: 0; background: var(--tint, #edf3ef); border-radius: 9px; border: 1px solid var(--line, #dfe8e4); }
.preview-file summary { padding: 7px 10px; flex-wrap: wrap; }
.preview-file summary strong { flex: 1; overflow-wrap: anywhere; min-width: 0; }
.preview-file-body { display: grid; gap: 8px; padding: 6px 10px 10px; }
.preview-file-body > p { margin: 0; font-size: .8rem; }
.preview-error { color: var(--danger, #a63035); }
.preview-endpoint { color: var(--muted, #52615f); overflow-wrap: anywhere; }
.preview-endpoint span { margin-right: 5px; }
.preview-file-body pre {
  margin: 0; padding: 9px; overflow: auto; max-height: 11rem; white-space: pre-wrap; overflow-wrap: anywhere;
  border-radius: 7px; background: var(--surface, #fff); font-size: .8rem;
}
.preview-images { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 12rem), 1fr)); gap: 8px; }
.preview-images figure { margin: 0; background: var(--surface, #fff); padding: 7px; border-radius: 8px; text-align: center; }
.preview-images img { display: block; width: 100%; height: 9rem; object-fit: contain; }
.preview-images figcaption { margin-top: 4px; font-size: .74rem; color: var(--muted, #52615f); }
.ai-approval {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px;
  background: var(--tint, #edf3ef); padding: 10px; border-radius: 8px;
}
.ai-empty {
  display: grid; justify-items: center; gap: 4px; padding: 20px 12px; border-radius: 8px; text-align: center;
  color: var(--muted, #52615f); background: var(--tint, #edf3ef);
}
.ai-empty :deep(svg) { width: 23px; height: 23px; color: var(--accent-ink, #116558); margin-bottom: 3px; }
.ai-empty strong { color: var(--ink, #18312f); font-size: .85rem; }
.ai-empty p { margin: 0; font-size: .8rem; }
.ai-no-workspace { padding-block: 27px; }
.suggestions { margin: 0; padding: 0; list-style: none; display: grid; gap: 10px; }
.suggestions li { display: grid; gap: 9px; padding: 11px; border: 1px solid var(--line, #dfe8e4); border-radius: 8px; min-width: 0; }
.suggestions li > button { justify-self: start; }
.suggestion-heading { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; min-width: 0; overflow-wrap: anywhere; }
.suggestion-heading strong { min-width: 0; font-size: .88rem; }
.suggestion-value { font-size: .83rem; min-width: 0; }
.suggestion-status { margin-left: auto; }
.suggestion-evidence { display: grid; gap: 4px; min-width: 0; color: var(--muted, #52615f); overflow-wrap: anywhere; }
.evidence-meta { display: flex; flex-wrap: wrap; align-items: center; gap: 7px; font-size: .75rem; }
.suggestion-evidence blockquote { margin: 1px 0; padding: 5px 8px; border-left: 2px solid var(--line, #dfe8e4); font-size: .83rem; }
.ai-edit { display: flex; flex-wrap: wrap; align-items: center; gap: 7px; }
.ai-edit input { flex: 1 1 11rem; min-width: 0; }
@media (min-width: 1130px) {
  .ai-view:has(.analysis-card) { grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr); align-items: start; }
  .ai-view > :not(.ai-settings, .analysis-card) { grid-column: 1 / -1; }
}
@media (max-width: 480px) {
  .ai-card { padding-inline: 12px; }
  .ai-settings { padding: 0; }
  .ai-settings > summary, .ai-card-body { padding-inline: 12px; }
  .ai-heading h2 { font-size: 1.28rem; }
}
</style>
