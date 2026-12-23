import { THEME_PRESETS } from './theme'
import { useTheme } from './ThemeProvider'

export default function ThemeSwatches({ className = '' }: { className?: string }) {
  const { themeId, setThemeId } = useTheme()
  return <div className={`theme-swatches ${className}`} role="radiogroup" aria-label="页面主题颜色">
    {THEME_PRESETS.map(theme => <button
      key={theme.id}
      type="button"
      role="radio"
      aria-checked={theme.id === themeId}
      aria-label={`${theme.label}：${theme.description}`}
      title={`${theme.label} · ${theme.description}`}
      className={`theme-swatch ${theme.id === themeId ? 'active' : ''}`}
      style={{ background: theme.swatch }}
      onClick={() => setThemeId(theme.id)}
    />)}
  </div>
}
