import { locale } from '@/i18n'

export interface CleanupRule {
  name: string
  directory?: string
  patterns?: string[]
  id?: string
  category?: string
  description?: string
  risk?: 'L0' | 'L1' | 'L2'
  report?: boolean
  targets?: { paths: string[]; include: string[]; exclude: string[]; os: string[] }[]
  days: number
  minMiB: number
  recursive: boolean
  enabled: boolean
  permanent: boolean
}

const english: Record<string, [string, string]> = {
  'system.temp': ['User temporary files', 'Apps may recreate these files the next time they start.'],
  'system.crashes': ['Application crash dumps', 'Older crash reports will no longer be available for diagnostics.'],
  'system.logs': ['Workspace logs', 'Old logs in log and logs, excluding audit logs.'],
  'browser.chrome': ['Chrome web caches', 'Profile cache and code cache. Pages may load more slowly once.'],
  'browser.edge': ['Edge web caches', 'Pages may need to download resources again.'],
  'browser.firefox': ['Firefox web caches', 'Only resource files inside cache2/entries.'],
  'dev.npm': ['npm logs', 'Old installation logs only. Keeps packages and projects.'],
  'dev.pip': ['pip HTTP cache', 'Future installations may download packages again.'],
  'dev.build': ['Frontend build caches', 'Vite and build tool caches in this project and subprojects. Keeps dependencies.'],
  'dev.vscode': ['VS Code caches', 'Keeps extensions and user settings.'],
  'apps.discord': ['Discord resource caches', 'The client may download resources again.'],
  'apps.thumbnails': ['Linux thumbnail cache', 'Your file manager will regenerate thumbnails.'],
  'ai.cursor': ['Cursor UI caches', 'Keeps projects and conversations.'],
  'ai.models': ['Local models and datasets', 'Manage Ollama, Hugging Face and LM Studio models in their respective apps.'],
  'gpu.shaders': ['DirectX and NVIDIA shaders', 'Games may need to compile shaders on next launch.'],
  'dev.virtual_disks': ['Virtual disk usage', 'Manage disk images in your virtual machine manager.'],
}
export interface CleanupReport {
  id: string
  name: string
  directory: string
  count: number
  bytes: number
}

export function ruleText(rule: Pick<CleanupRule, 'id' | 'name' | 'description'>, description = false) {
  const translated = locale.value === 'en-US' && rule.id ? english[rule.id] : undefined
  return translated?.[description ? 1 : 0] ?? (description ? rule.description : rule.name) ?? ''
}
