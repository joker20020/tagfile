export const standardColumns = ['tags', 'modifiedAt', 'size', 'type', 'createdAt', 'parent', 'description'] as const
export type StandardColumn = (typeof standardColumns)[number]
export type Column = StandardColumn | `field:${string}`
export const defaultColumns: Column[] = ['tags', 'modifiedAt', 'size', 'type']

export function parseColumns(value: unknown): Column[] {
  if (!Array.isArray(value)) return [...defaultColumns]
  const valid = value.filter(
    (key): key is Column =>
      typeof key === 'string' &&
      (standardColumns.includes(key as StandardColumn) ||
        (key.startsWith('field:') && key.length > 6 && key.length <= 134)),
  )
  return value.length && !valid.length ? [...defaultColumns] : [...new Set(valid)]
}

export function orderedColumns(selected: Column[]): Column[] {
  return [
    ...standardColumns.filter((key) => selected.includes(key)),
    ...selected.filter((key) => key.startsWith('field:')),
  ]
}

const formatters = new Map<string, Intl.NumberFormat>()

export function fileSize(bytes: number | null | undefined, locale: string) {
  if (bytes == null || !Number.isFinite(bytes) || bytes < 0) return '—'
  const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB', 'PiB']
  let i = 0
  while (bytes >= 1024 && i < units.length - 1) {
    bytes /= 1024
    i++
  }
  if (!formatters.has(locale)) formatters.set(locale, new Intl.NumberFormat(locale, { maximumFractionDigits: 1 }))
  return formatters.get(locale)!.format(bytes) + ' ' + units[i]
}

export function timestamp(value: number | null | undefined, formatter: Intl.DateTimeFormat) {
  return value != null && Number.isFinite(new Date(value).getTime()) ? formatter.format(value) : '—'
}
