export const presets = {
  mint: { name: '薄荷', accent: '#087d6b', tint: '#719e97' },
  iris: { name: '鸢尾', accent: '#7054cd', tint: '#9890bb' },
  paper: { name: '暖纸', accent: '#ab581e', tint: '#cca86f' },
  ocean: { name: '海蓝', accent: '#2465cb', tint: '#7098ce' },
  ink: { name: '石墨', accent: '#505966', tint: '#888888' },
}
export type Palette = { accent: string; tint: string }
export type Appearance = {
  preset: keyof typeof presets | 'custom'
  custom: Palette
  radius: number
  compact: boolean
}

export function parseAppearance(value: unknown): Appearance {
  const input = value as Partial<Appearance> | null
  const color = (s: unknown, fallback: string) =>
    typeof s === 'string' && /^#[0-9a-f]{6}$/i.test(s) ? s : fallback
  const preset = input?.preset
  return {
    preset: preset === 'custom' || (typeof preset === 'string' && Object.hasOwn(presets, preset)) ? preset : 'mint',
    custom: {
      accent: color(input?.custom?.accent, presets.mint.accent),
      tint: color(input?.custom?.tint, presets.mint.tint),
    },
    radius:
      typeof input?.radius === 'number' && input.radius >= 0 && input.radius <= 16 ? Math.round(input.radius) : 10,
    compact: input?.compact === true,
  }
}

function channels(color: string) {
  return [1, 3, 5].map((index) => parseInt(color.slice(index, index + 2), 16))
}

function mix(a: string, b: string, weight: number) {
  const target = channels(b)
  return (
    '#' +
    channels(a)
      .map((v, i) =>
        Math.round(v + (target[i] - v) * weight)
          .toString(16)
          .padStart(2, '0'),
      )
      .join('')
  )
}

function luminance(color: string) {
  const [r, g, b] = channels(color)
    .map((v) => v / 255)
    .map((x) => (x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4))
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

export function contrast(a: string, b: string) {
  const l1 = luminance(a),
    l2 = luminance(b)
  return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05)
}

// Keep custom accents legible on the selection, the sidebar and the primary button.
export function tokens({ preset, custom, radius }: Appearance, dark: boolean) {
  const { accent, tint } = preset === 'custom' ? custom : presets[preset]
  const background = mix(dark ? '#101114' : '#ffffff', tint, dark ? 0.035 : 0.008)
  const sidebar = mix(background, tint, dark ? 0.09 : 0.075)
  const foreground = dark ? '#f1f4f5' : '#1c2429'
  const inverse = dark ? '#101114' : '#ffffff'
  const target = dark ? '#ffffff' : '#000000'
  let primary = accent
  const selection = () => mix(sidebar, primary, dark ? 0.14 : 0.1)
  while ([sidebar, selection(), inverse, background].some((color) => contrast(primary, color) < 4.55)) {
    const next = mix(primary, target, 0.06)
    if (next === primary) break
    primary = next
  }
  return {
    background,
    foreground,
    sidebar,
    primary,
    'primary-foreground': inverse,
    'muted-foreground': dark ? '#b7bdc8' : '#535e6b',
    muted: sidebar,
    secondary: sidebar,
    accent: selection(),
    border: mix(sidebar, foreground, dark ? 0.12 : 0.11),
    input: mix(sidebar, foreground, dark ? 0.21 : 0.16),
    popover: dark ? mix(background, '#ffffff', 0.055) : '#ffffff',
    destructive: dark ? '#ff9898' : '#bd3142',
    radius: radius + 'px',
  }
}
