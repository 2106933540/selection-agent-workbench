import { createContext, useContext, useLayoutEffect, useMemo, useState, type ReactNode } from 'react'
import { ConfigProvider, theme as antdTheme } from 'antd'
import type { ThemeConfig } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import { applyTheme, getTheme, readStoredTheme, THEME_STORAGE_KEY, type ThemeId } from './theme'

type ThemeContextValue = {
  themeId: ThemeId
  setThemeId: (themeId: ThemeId) => void
}

const ThemeContext = createContext<ThemeContextValue | null>(null)

export function useTheme(): ThemeContextValue {
  const context = useContext(ThemeContext)
  if (!context) throw new Error('useTheme must be used inside ThemeProvider')
  return context
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [themeId, setThemeId] = useState<ThemeId>(() => readStoredTheme())

  useLayoutEffect(() => {
    applyTheme(themeId)
    try {
      localStorage.setItem(THEME_STORAGE_KEY, themeId)
    } catch {
      // localStorage may be unavailable in privacy mode.
    }
  }, [themeId])

  const themeConfig = useMemo<ThemeConfig>(() => {
    const preset = getTheme(themeId)
    const antd = preset.antd
    return {
      algorithm: antdTheme.darkAlgorithm,
      token: {
        colorPrimary: antd.primary,
        colorInfo: antd.primary,
        colorSuccess: '#49c08a',
        colorWarning: '#e4a445',
        colorError: '#f07070',
        colorText: '#e6eef8',
        colorTextSecondary: '#aebecd',
        colorTextTertiary: '#8497ab',
        colorBorder: antd.border,
        colorBorderSecondary: antd.borderSecondary,
        colorBgLayout: antd.bgLayout,
        colorBgContainer: antd.bgContainer,
        colorBgElevated: antd.bgElevated,
        colorBgSpotlight: antd.spotlight,
        colorLink: antd.link,
        colorLinkHover: antd.linkHover,
        colorTextPlaceholder: '#6f8195',
        colorBgMask: 'rgba(2, 7, 13, 0.68)',
        borderRadius: 12,
        borderRadiusSM: 8,
        borderRadiusLG: 16,
        fontSize: 14,
        lineHeight: 1.6,
        fontFamily: "Inter, 'Segoe UI Variable', 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif",
        boxShadowSecondary: '0 16px 40px rgba(0, 0, 0, 0.35)',
        motionDurationFast: '0.15s',
        motionDurationMid: '0.2s',
        motionDurationSlow: '0.28s',
      },
      components: {
        Button: {
          controlHeight: 40,
          fontWeight: 500,
          borderRadius: 12,
          primaryShadow: '0 8px 20px rgba(0, 0, 0, 0.24)',
          defaultShadow: 'none',
          dangerShadow: 'none',
        },
        Card: {
          borderRadiusLG: 16,
          boxShadowTertiary: '0 1px 2px rgba(0, 0, 0, 0.2), 0 8px 24px rgba(0, 0, 0, 0.26)',
          headerBg: 'transparent',
          headerFontSize: 14,
          bodyPadding: 20,
        },
        Segmented: {
          trackBg: antd.track,
          itemSelectedBg: antd.bgElevated,
          itemColor: '#8497ab',
          itemSelectedColor: '#e6eef8',
        },
        Modal: {
          borderRadiusLG: 20,
          contentBg: antd.bgContainer,
          headerBg: antd.bgContainer,
        },
        Table: {
          headerBg: antd.tableHeader,
          borderColor: antd.tableBorder,
          rowHoverBg: antd.tableRowHover,
          headerColor: '#8ea1b6',
        },
        Tag: {
          defaultBg: antd.tagBg,
          defaultColor: '#aebecd',
          borderRadiusSM: 999,
        },
        Input: {
          controlHeight: 40,
          colorBorder: antd.border,
          activeBorderColor: antd.brand500,
          hoverBorderColor: antd.borderHover,
          activeShadow: `0 0 0 3px ${antd.focusSoft}`,
        },
        Select: {
          controlHeight: 40,
          selectorBg: antd.bgContainer,
          optionSelectedBg: antd.optionSelected,
        },
        Tooltip: {
          colorBgSpotlight: antd.spotlight,
        },
        Message: {
          contentBg: antd.bgContainer,
        },
      },
    }
  }, [themeId])

  return (
    <ThemeContext.Provider value={{ themeId, setThemeId }}>
      <ConfigProvider locale={zhCN} theme={themeConfig}>
        {children}
      </ConfigProvider>
    </ThemeContext.Provider>
  )
}

