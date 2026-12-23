export type ThemeId = 'blue' | 'teal' | 'violet' | 'rose' | 'amber' | 'slate'

export type AntdThemePreset = {
  primary: string
  primaryHover: string
  primaryActive: string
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
  '--page-bg': '#0e1b29',
  '--surface': '#152638',
  '--surface-subtle': '#112030',
  '--surface-muted': '#0c1824',
  '--sidebar-bg': '#070c12',
  '--sidebar-surface': '#0d141c',
  '--sidebar-surface-hover': '#121b26',
  '--brand': '#2f6bff',
  '--brand-50': '#172a4a',
  '--brand-100': '#1c335b',
  '--brand-200': '#27477c',
  '--brand-500': '#4b7dff',
  '--brand-600': '#1f55d6',
  '--brand-700': '#1743ad',
  '--brand-muted': '#3a66c4',
  '--brand-muted-600': '#2f55a8',
  '--brand-muted-700': '#23417e',
  '--brand-ink': '#93b4f7',
  '--brand-ink-strong': '#bfd2ff',
  '--brand-800': '#102f7d',
  '--border': 'rgba(154, 184, 220, 0.18)',
  '--border-strong': 'rgba(154, 184, 220, 0.28)',
  '--border-subtle': 'rgba(154, 184, 220, 0.12)',
  '--sidebar-active': 'rgba(47, 107, 255, 0.16)',
  '--sidebar-active-border': 'rgba(92, 141, 255, 0.30)',
  '--focus-ring': '0 0 0 3px rgba(75, 125, 255, 0.42)',
  '--ops-glow-a': 'rgba(65, 105, 185, 0.12)',
  '--ops-glow-b': 'rgba(47, 107, 255, 0.045)',
  '--sidebar-glow-a': 'rgba(47, 107, 255, 0.11)',
  '--sidebar-glow-b': 'rgba(79, 127, 150, 0.035)',
  '--sidebar-from': '#060b10',
  '--sidebar-mid': '#0a121b',
  '--sidebar-to': '#05090e',
  '--topbar-bg': 'rgba(16, 30, 46, 0.92)',
  '--tabs-bg': 'rgba(13, 25, 39, 0.72)',
  '--chip-pack-bg': 'rgba(47, 107, 255, 0.18)',
  '--chip-pack-border': 'rgba(93, 135, 235, 0.26)',
  '--status-bg': '#0d1927',
  '--chat-bg': '#132335',
  '--chat-head-from': 'rgba(21, 39, 57, 0.88)',
  '--chat-head-to': 'rgba(17, 32, 48, 0.42)',
  '--chat-history-from': '#112132',
  '--chat-history-to': '#0e1b29',
  '--chat-message': '#182b3e',
  '--chat-user': '#20364e',
  '--composer-bg': '#0f1d2c',
  '--input-bg': '#0b1724',
  '--example-bg': '#142437',
  '--hero-from': '#0d1a27',
  '--hero-mid': '#122235',
  '--hero-to': '#182d42',
  '--hero-glow-a': 'rgba(70, 105, 170, 0.22)',
  '--hero-glow-b': 'rgba(76, 108, 120, 0.08)',
  '--home-from': '#0d1a27',
  '--home-mid': '#122438',
  '--home-to': '#1a3048',
  '--home-glow-a': 'rgba(76, 118, 195, 0.24)',
  '--home-glow-b': 'rgba(76, 108, 120, 0.10)',
  '--metric-from': '#122233',
  '--metric-to': '#0f1d2b',
  '--workspace-latest': '#13263c',
  '--detail-bg': '#112030',
  '--auth-card-bg': 'rgba(21, 38, 56, 0.96)',
  '--auth-glow-a': 'rgba(64, 105, 190, 0.18)',
  '--auth-glow-b': 'rgba(47, 107, 255, 0.08)',
}

const DEFAULT_ANTD: AntdThemePreset = {
  primary: '#3a66c4',
  primaryHover: '#4b7dff',
  primaryActive: '#2f55a8',
  link: '#93b4f7',
  linkHover: '#bfd2ff',
  info: '#3a66c4',
  bgLayout: '#0e1b29',
  bgContainer: '#152638',
  bgElevated: '#1a2c40',
  border: 'rgba(154, 184, 220, 0.18)',
  borderSecondary: 'rgba(154, 184, 220, 0.12)',
  borderHover: '#5c7396',
  focusSoft: 'rgba(75, 125, 255, 0.18)',
  brand500: '#4b7dff',
  tableHeader: '#0f1d2b',
  tableBorder: '#22344a',
  tableRowHover: '#1a2c40',
  track: '#0c1824',
  optionSelected: '#213a57',
  tagBg: '#1a2c40',
  spotlight: '#0a1420',
}

function generatedTheme(id: ThemeId, label: string, description: string, hue: number, saturation: number, swatch: string): ThemePreset {
  const mix = (s: number, l: number) => `hsl(${hue} ${s}% ${l}%)`
  const alpha = (s: number, l: number, a: number) => `hsl(${hue} ${s}% ${l}% / ${a})`
  const mutedSaturation = Math.max(22, Math.round(saturation * 0.52))
  const brand = mix(saturation, 58)
  const muted = mix(mutedSaturation, 47)
  const ink = mix(Math.max(42, Math.round(saturation * 0.75)), 78)
  const inkStrong = mix(Math.max(48, Math.round(saturation * 0.82)), 90)
  const page = mix(Math.max(18, Math.round(saturation * 0.34)), 10)
  const surface = mix(Math.max(18, Math.round(saturation * 0.32)), 15)
  const elevated = mix(Math.max(18, Math.round(saturation * 0.32)), 19)
  const border = alpha(25, 65, 0.18)
  return {
    id,
    label,
    description,
    swatch,
    vars: {
      ...DEFAULT_VARS,
      '--brand': brand,
      '--brand-500': mix(saturation, 64),
      '--brand-600': mix(Math.round(saturation * 0.85), 44),
      '--brand-700': mix(Math.round(saturation * 0.85), 34),
      '--brand-50': mix(38, 18),
      '--brand-100': mix(38, 22),
      '--brand-200': mix(38, 30),
      '--brand-muted': muted,
      '--brand-muted-600': mix(mutedSaturation, 40),
      '--brand-muted-700': mix(mutedSaturation, 30),
      '--brand-ink': ink,
      '--brand-ink-strong': inkStrong,
      '--brand-800': mix(50, 25),
      '--page-bg': page,
      '--surface': surface,
      '--surface-subtle': mix(32, 12),
      '--surface-muted': mix(32, 8),
      '--sidebar-bg': mix(30, 4),
      '--sidebar-surface': mix(30, 8),
      '--sidebar-surface-hover': mix(30, 11),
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
      '--chat-bg': mix(32, 14),
      '--chat-head-from': alpha(32, 16, 0.88),
      '--chat-head-to': alpha(32, 12, 0.42),
      '--chat-history-from': mix(32, 12),
      '--chat-history-to': mix(32, 9),
      '--chat-message': mix(32, 18),
      '--chat-user': mix(32, 23),
      '--composer-bg': mix(30, 10),
      '--input-bg': mix(30, 7),
      '--example-bg': mix(30, 14),
      '--hero-from': mix(34, 8),
      '--hero-mid': mix(34, 11),
      '--hero-to': mix(34, 16),
      '--hero-glow-a': alpha(50, 45, 0.22),
      '--hero-glow-b': alpha(30, 40, 0.08),
      '--home-from': mix(34, 8),
      '--home-mid': mix(34, 12),
      '--home-to': mix(34, 18),
      '--home-glow-a': alpha(55, 50, 0.24),
      '--home-glow-b': alpha(30, 40, 0.10),
      '--metric-from': mix(34, 14),
      '--metric-to': mix(34, 10),
      '--workspace-latest': mix(34, 17),
      '--detail-bg': mix(34, 12),
      '--auth-card-bg': alpha(32, 15, 0.96),
      '--auth-glow-a': alpha(60, 45, 0.18),
      '--auth-glow-b': alpha(80, 55, 0.08),
    },
    antd: {
      primary: muted,
      primaryHover: brand,
      primaryActive: mix(mutedSaturation, 38),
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
    swatch: '#3a66c4',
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
