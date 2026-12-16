export const standardColumns = ['tags', 'modifiedAt', 'size', 'type', 'createdAt', 'parent', 'description'] as const
export type StandardColumn = (typeof standardColumns)[number]
export type Column = StandardColumn | `field:${string}`
export const defaultColumns: Column[] = ['tags', 'modifiedAt', 'size', 'type']
export type Header = 'name' | Column
export type Widths = Partial<Record<Header, number>>
export const maxColumnWidth = 8192

function isColumn(key: unknown): key is Column {
  return (
    typeof key === 'string' &&
    (standardColumns.includes(key as StandardColumn) ||
      (key.startsWith('field:') && key.length > 6 && key.length <= 134))
  )
}

export function parseColumns(value: unknown): Column[] {
  if (!Array.isArray(value)) return [...defaultColumns]
  const valid = value.filter(isColumn)
  return value.length && !valid.length ? [...defaultColumns] : [...new Set(valid)]
}

export function parseWidths(value: unknown): Widths {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return {}
  return Object.fromEntries(
    Object.entries(value).filter(
      ([id, width]) =>
        (id === 'name' || isColumn(id)) && Number.isInteger(width) && width > 0 && width <= maxColumnWidth,
    ),
  )
}

// Preferred width and share of spare space before a column is resized.
function preferred(id: Header): [number, number] {
  switch (id) {
    case 'name':
      return [112, 1]
    case 'tags':
      return [54, 0.45]
    case 'modifiedAt':
    case 'createdAt':
      return [118, 0]
    case 'size':
      return [76, 0]
    case 'type':
      return [66, 0]
    default:
      return [130, 0.55]
  }
}

export function layoutColumns(ids: Header[], available: number, minimums: Widths, widths: Widths) {
  const columns = ids.map((id) => {
    const [base, weight] = preferred(id)
    const min = Math.max(id === 'name' ? 56 : 32, minimums[id] ?? 0)
    return { id, min, base: Math.max(min, base), weight }
  })
  // Allocate left to right so dragging a divider never shifts the columns before it.
  let spare = Math.floor(available) - columns.reduce((sum, item) => sum + item.base, 0)
  let remaining = columns.reduce((sum, item) => sum + item.weight, 0)
  return columns.map(({ id, min, base, weight }) => {
    const extra = weight ? Math.round((Math.max(0, spare) * weight) / remaining) : 0
    const width = Math.max(min, widths[id] ?? base + extra)
    spare -= width - base
    remaining -= weight
    return { id, min, width }
  })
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
