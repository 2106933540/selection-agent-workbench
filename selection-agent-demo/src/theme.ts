export type ThemeId = 'blue' | 'teal' | 'violet' | 'rose' | 'amber' | 'slate'

export type AntdThemePreset = {
  primary: string
  primaryHover: string
  primaryActive: string
  primaryText: string
  link: string
  linkHover: string
  info: string
  bgLayout: string
  bgContainer: string
  bgElevated: string
  border: string
  borderSecondary: string
  borderHover: string
  focusSoft: string
  brand500: string
  tableHeader: string
  tableBorder: string
  tableRowHover: string
  track: string
  optionSelected: string
  tagBg: string
  spotlight: string
}

export type ThemePreset = {
  id: ThemeId
  label: string
  description: string
  swatch: string
  vars: Record<string, string>
  antd: AntdThemePreset
}

export const THEME_STORAGE_KEY = 'ops-agent.theme-color.v1'
export const DEFAULT_THEME_ID: ThemeId = 'blue'

const DEFAULT_VARS: Record<string, string> = {
  '--on-primary': '#061a33',
  '--page-bg': '#132b40',
  '--surface': '#1b3852',
  '--surface-subtle': '#173149',
  '--surface-muted': '#102436',
  '--sidebar-bg': '#0b1928',
  '--sidebar-surface': '#102335',
  '--sidebar-surface-hover': '#182e44',
  '--brand': '#4f82ff',
  '--brand-50': '#1b3452',
  '--brand-100': '#223f67',
  '--brand-200': '#31588f',
  '--brand-500': '#6fa1ff',
  '--brand-600': '#7aa7ff',
  '--brand-700': '#5b8cff',
  '--brand-muted': '#5b8cff',
  '--brand-muted-600': '#4f82f5',
  '--brand-muted-700': '#3f6fe0',
  '--brand-ink': '#a9c6ff',
  '--brand-ink-strong': '#d3e3ff',
  '--brand-800': '#1b3f8f',
  '--border': 'rgba(175, 205, 245, 0.24)',
  '--border-strong': 'rgba(175, 205, 245, 0.36)',
  '--border-subtle': 'rgba(175, 205, 245, 0.16)',
  '--sidebar-active': 'rgba(91, 140, 255, 0.22)',
  '--sidebar-active-border': 'rgba(123, 166, 255, 0.40)',
  '--focus-ring': '0 0 0 3px rgba(91, 140, 255, 0.48)',
  '--ops-glow-a': 'rgba(91, 140, 255, 0.16)',
  '--ops-glow-b': 'rgba(91, 140, 255, 0.07)',
  '--sidebar-glow-a': 'rgba(91, 140, 255, 0.15)',
  '--sidebar-glow-b': 'rgba(113, 166, 194, 0.06)',
  '--sidebar-from': '#081522',
  '--sidebar-mid': '#0d1d2e',
  '--sidebar-to': '#07111b',
  '--topbar-bg': 'rgba(23, 49, 73, 0.94)',
  '--tabs-bg': 'rgba(19, 43, 64, 0.82)',
  '--chip-pack-bg': 'rgba(91, 140, 255, 0.22)',
  '--chip-pack-border': 'rgba(123, 166, 255, 0.34)',
  '--status-bg': '#10263a',
  '--chat-bg': '#1b3a54',
  '--chat-head-from': 'rgba(27, 56, 82, 0.93)',
  '--chat-head-to': 'rgba(23, 49, 73, 0.52)',
  '--chat-history-from': '#173149',
  '--chat-history-to': '#132b40',
  '--chat-message': '#25465f',
  '--chat-user': '#2c526e',
  '--composer-bg': '#17354d',
  '--input-bg': '#0f2436',
  '--example-bg': '#1b3b55',
  '--hero-from': '#173149',
  '--hero-mid': '#1d3e59',
  '--hero-to': '#295878',
  '--hero-glow-a': 'rgba(91, 140, 255, 0.28)',
  '--hero-glow-b': 'rgba(101, 160, 190, 0.12)',
  '--home-from': '#173149',
  '--home-mid': '#1e405c',
  '--home-to': '#2b5d80',
  '--home-glow-a': 'rgba(91, 140, 255, 0.30)',
  '--home-glow-b': 'rgba(101, 160, 190, 0.14)',
  '--metric-from': '#1c3b55',
  '--metric-to': '#17324a',
  '--workspace-latest': '#1e425e',
  '--detail-bg': '#1a3750',
  '--auth-card-bg': 'rgba(27, 56, 82, 0.97)',
  '--auth-glow-a': 'rgba(91, 140, 255, 0.24)',
  '--auth-glow-b': 'rgba(91, 140, 255, 0.12)',
}

const DEFAULT_ANTD: AntdThemePreset = {
  primary: '#5b8cff',
  primaryHover: '#6b9bff',
  primaryActive: '#4f82f5',
  primaryText: '#061a33',
  link: '#a9c6ff',
  linkHover: '#d3e3ff',
  info: '#5b8cff',
  bgLayout: '#132b40',
  bgContainer: '#1b3852',
  bgElevated: '#21425e',
  border: 'rgba(175, 205, 245, 0.24)',
  borderSecondary: 'rgba(175, 205, 245, 0.16)',
  borderHover: '#7f9ac2',
  focusSoft: 'rgba(91, 140, 255, 0.22)',
  brand500: '#6b9bff',
  tableHeader: '#142e44',
  tableBorder: '#2b4a66',
  tableRowHover: '#21425e',
  track: '#10253a',
  optionSelected: '#274a6a',
  tagBg: '#21425e',
  spotlight: '#0d1a28',
}

function generatedTheme(id: ThemeId, label: string, description: string, hue: number, saturation: number, swatch: string): ThemePreset {
  const mix = (s: number, l: number) => `hsl(${hue} ${s}% ${l}%)`
  const alpha = (s: number, l: number, a: number) => `hsl(${hue} ${s}% ${l}% / ${a})`
  const mutedSaturation = Math.max(22, Math.round(saturation * 0.52))
  const brand = mix(saturation, 58)
  const muted = mix(mutedSaturation, 52)
  const primaryText = id === 'teal' || id === 'amber' || id === 'slate' ? '#061a33' : '#ffffff'
  const ink = mix(Math.max(42, Math.round(saturation * 0.75)), 78)
  const inkStrong = mix(Math.max(48, Math.round(saturation * 0.82)), 90)
  const page = mix(Math.max(18, Math.round(saturation * 0.34)), 13)
  const surface = mix(Math.max(18, Math.round(saturation * 0.32)), 18)
  const elevated = mix(Math.max(18, Math.round(saturation * 0.32)), 22)
  const border = alpha(25, 65, 0.18)
  return {
    id,
    label,
    description,
    swatch,
    vars: {
      ...DEFAULT_VARS,
      '--on-primary': primaryText,
      '--brand': brand,
      '--brand-500': mix(saturation, 66),
      '--brand-600': mix(Math.round(saturation * 0.85), 44),
      '--brand-700': mix(Math.round(saturation * 0.85), 34),
      '--brand-50': mix(38, 18),
      '--brand-100': mix(38, 22),
      '--brand-200': mix(38, 30),
      '--brand-muted': muted,
      '--brand-muted-600': mix(mutedSaturation, 45),
      '--brand-muted-700': mix(mutedSaturation, 38),
      '--brand-ink': ink,
      '--brand-ink-strong': inkStrong,
      '--brand-800': mix(50, 25),
      '--page-bg': page,
      '--surface': surface,
      '--surface-subtle': mix(32, 12),
      '--surface-muted': mix(32, 8),
      '--sidebar-bg': mix(30, 6),
      '--sidebar-surface': mix(30, 10),
      '--sidebar-surface-hover': mix(30, 14),
      '--border': border,
      '--border-strong': alpha(25, 65, 0.28),
      '--border-subtle': alpha(25, 65, 0.12),
      '--sidebar-active': alpha(80, 50, 0.16),
      '--sidebar-active-border': alpha(80, 60, 0.30),
      '--focus-ring': `0 0 0 3px ${alpha(95, 65, 0.36)}`,
      '--ops-glow-a': alpha(55, 45, 0.12),
      '--ops-glow-b': alpha(80, 55, 0.045),
      '--sidebar-glow-a': alpha(80, 50, 0.11),
      '--sidebar-glow-b': alpha(35, 55, 0.035),
      '--sidebar-from': mix(30, 4),
      '--sidebar-mid': mix(30, 8),
      '--sidebar-to': mix(30, 3),
      '--topbar-bg': alpha(36, 10, 0.92),
      '--tabs-bg': alpha(36, 8, 0.72),
      '--chip-pack-bg': alpha(80, 55, 0.18),
      '--chip-pack-border': alpha(80, 60, 0.26),
      '--status-bg': mix(34, 8),
      '--chat-bg': mix(32, 18),
      '--chat-head-from': alpha(32, 16, 0.88),
      '--chat-head-to': alpha(32, 12, 0.42),
      '--chat-history-from': mix(32, 12),
      '--chat-history-to': mix(32, 9),
      '--chat-message': mix(32, 22),
      '--chat-user': mix(32, 27),
      '--composer-bg': mix(30, 13),
      '--input-bg': mix(30, 10),
      '--example-bg': mix(30, 17),
      '--hero-from': mix(34, 12),
      '--hero-mid': mix(34, 15),
      '--hero-to': mix(34, 20),
      '--hero-glow-a': alpha(50, 45, 0.22),
      '--hero-glow-b': alpha(30, 40, 0.08),
      '--home-from': mix(34, 12),
      '--home-mid': mix(34, 16),
      '--home-to': mix(34, 22),
      '--home-glow-a': alpha(55, 50, 0.24),
      '--home-glow-b': alpha(30, 40, 0.10),
      '--metric-from': mix(34, 18),
      '--metric-to': mix(34, 14),
      '--workspace-latest': mix(34, 21),
      '--detail-bg': mix(34, 16),
      '--auth-card-bg': alpha(32, 20, 0.97),
      '--auth-glow-a': alpha(60, 45, 0.18),
      '--auth-glow-b': alpha(80, 55, 0.08),
    },
    antd: {
      primary: muted,
      primaryHover: muted,
      primaryActive: mix(mutedSaturation, 50),
      primaryText,
      link: ink,
      linkHover: inkStrong,
      info: muted,
      bgLayout: page,
      bgContainer: surface,
      bgElevated: elevated,
      border,
      borderSecondary: alpha(25, 65, 0.12),
      borderHover: alpha(25, 65, 0.36),
      focusSoft: alpha(95, 65, 0.18),
      brand500: mix(saturation, 64),
      tableHeader: mix(34, 9),
      tableBorder: alpha(30, 60, 0.18),
      tableRowHover: elevated,
      track: mix(32, 8),
      optionSelected: mix(35, 22),
      tagBg: elevated,
      spotlight: mix(30, 4),
    },
  }
}

export const THEME_PRESETS: ThemePreset[] = [
  {
    id: 'blue',
    label: '品牌蓝',
    description: '默认深蓝技术工作台',
    swatch: '#5b8cff',
    vars: DEFAULT_VARS,
    antd: DEFAULT_ANTD,
  },
  generatedTheme('teal', '松石青', '更冷静的蓝绿工作台', 174, 70, '#237f76'),
  generatedTheme('violet', '暮紫', '偏紫的夜间协作空间', 252, 72, '#6257c4'),
  generatedTheme('rose', '莓果', '偏暖的玫红工作台', 338, 64, '#b64a67'),
  generatedTheme('amber', '琥珀', '偏暖的琥珀工作台', 34, 70, '#b47b32'),
  generatedTheme('slate', '石墨', '低饱和中性石墨工作台', 210, 16, '#5f6f80'),
]

const THEME_BY_ID = new Map(THEME_PRESETS.map(item => [item.id, item]))

export function getTheme(themeId: ThemeId): ThemePreset {
  return THEME_BY_ID.get(themeId) ?? THEME_PRESETS[0]
}

export function readStoredTheme(): ThemeId {
  try {
    const stored = localStorage.getItem(THEME_STORAGE_KEY)
    if (stored && THEME_BY_ID.has(stored as ThemeId)) return stored as ThemeId
  } catch {
    // localStorage may be unavailable in privacy mode.
  }
  return DEFAULT_THEME_ID
}

export function applyTheme(themeId: ThemeId): ThemePreset {
  const theme = getTheme(themeId)
  const root = document.documentElement
  for (const [key, value] of Object.entries(theme.vars)) root.style.setProperty(key, value)
  root.dataset.theme = theme.id
  return theme
}
