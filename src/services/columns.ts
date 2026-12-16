import { computed, ref, watch } from 'vue'
import { t, locale } from '@/i18n'
import type { Entry } from '@/types/entry'
import { defaultColumns, fileSize, orderedColumns, parseColumns, timestamp, type Column } from '@/lib/fileColumns'

const key = 'tagfile.columns.v1'
function load() {
  try {
    return parseColumns(JSON.parse(localStorage.getItem(key) ?? 'null'))
  } catch {
    return [...defaultColumns]
  }
}

export const selectedColumns = ref(load())
export const columns = computed(() => orderedColumns(selectedColumns.value))
watch(selectedColumns, (value) => {
  try {
    localStorage.setItem(key, JSON.stringify(value))
  } catch {
    /* Session only. */
  }
})

export function columnLabel(id: Column) {
  switch (id) {
    case 'tags':
      return t('tags')
    case 'modifiedAt':
      return t('modified')
    case 'createdAt':
      return t('created')
    case 'size':
      return t('size')
    case 'type':
      return t('type')
    case 'parent':
      return t('parentFolder')
    case 'description':
      return t('description')
    default:
      return id.slice(6)
  }
}

export function columnWidth(id: Column) {
  switch (id) {
    case 'tags':
      return 'minmax(54px, .45fr)'
    case 'modifiedAt':
    case 'createdAt':
      return '118px'
    case 'size':
      return '76px'
    case 'type':
      return '66px'
    default:
      return 'minmax(130px, .55fr)'
  }
}

const dates = computed(
  () =>
    new Intl.DateTimeFormat(locale.value, {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hourCycle: 'h23',
    }),
)
function fieldText(value: unknown): string {
  if (value == null || value === '') return '—'
  if (typeof value === 'boolean') return value ? t('yes') : t('no')
  if (Array.isArray(value)) return value.map(fieldText).join(', ')
  return typeof value === 'object' ? JSON.stringify(value) : String(value)
}

export function columnText(row: Entry, id: Column, type: string) {
  switch (id) {
    case 'size':
      return row.directory || row.kind === 'link' ? '—' : fileSize(row.size, locale.value)
    case 'modifiedAt':
    case 'createdAt':
      return timestamp(row[id], dates.value)
    case 'parent':
      return row.path.slice(0, Math.max(0, row.path.lastIndexOf('/'))) || '/'
    case 'description':
      return row.description || '—'
    case 'type':
      return type
    case 'tags':
      return row.tags.join(', ')
    default:
      return fieldText(row.fields[id.slice(6)])
  }
}
