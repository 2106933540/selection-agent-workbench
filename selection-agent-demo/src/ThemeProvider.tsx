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
        colorSuccess: '#5ed3a0',
        colorWarning: '#f2b85b',
        colorError: '#ff8f8f',
        colorText: '#edf4fd',
        colorTextSecondary: '#c0d1e2',
        colorTextTertiary: '#9bb0c6',
        colorTextLightSolid: antd.primaryText,
        colorTextDisabled: '#6f8499',
        colorBorder: antd.border,
        colorBorderSecondary: antd.borderSecondary,
        colorBgLayout: antd.bgLayout,
        colorBgContainer: antd.bgContainer,
        colorBgElevated: antd.bgElevated,
        colorBgSpotlight: antd.spotlight,
        colorLink: antd.link,
        colorLinkHover: antd.linkHover,
        colorTextPlaceholder: '#8ea3b8',
        colorBgMask: 'rgba(2, 7, 13, 0.62)',
        borderRadius: 14,
        borderRadiusSM: 10,
        borderRadiusLG: 18,
        fontSize: 14,
        lineHeight: 1.6,
        fontFamily: "Inter, 'Segoe UI Variable', 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif",
        boxShadowSecondary: '0 18px 44px rgba(2, 10, 24, 0.42)',
        motionDurationFast: '0.16s',
        motionDurationMid: '0.2s',
        motionDurationSlow: '0.24s',
      },
      components: {
        Button: {
          controlHeight: 40,
          fontWeight: 600,
          borderRadius: 13,
          primaryShadow: '0 10px 24px rgba(37, 92, 220, 0.30)',
          defaultShadow: 'none',
          dangerShadow: 'none',
        },
        Card: {
          borderRadiusLG: 18,
          boxShadowTertiary: '0 2px 4px rgba(2, 10, 24, 0.18), 0 10px 28px rgba(2, 10, 24, 0.24)',
          headerBg: 'transparent',
          headerFontSize: 14,
          bodyPadding: 20,
        },
        Segmented: {
          trackBg: antd.track,
          itemSelectedBg: antd.bgElevated,
          itemColor: '#9bb0c6',
          itemSelectedColor: '#edf4fd',
        },
        Modal: {
          borderRadiusLG: 22,
          contentBg: antd.bgContainer,
          headerBg: antd.bgContainer,
        },
        Table: {
          headerBg: antd.tableHeader,
          borderColor: antd.tableBorder,
          rowHoverBg: antd.tableRowHover,
          headerColor: '#a9bdd2',
        },
        Tag: {
          defaultBg: antd.tagBg,
          defaultColor: '#c0d1e2',
          borderRadiusSM: 999,
        },
        Input: {
          controlHeight: 40,
          colorBorder: antd.border,
          activeBorderColor: antd.brand500,
          hoverBorderColor: antd.borderHover,
          activeShadow: `0 0 0 3px ${antd.focusSoft}`,
          hoverBg: antd.bgElevated,
        },
        Select: {
          controlHeight: 40,
          selectorBg: antd.bgContainer,
          optionSelectedBg: antd.optionSelected,
        },
        Switch: {
          colorPrimary: antd.primary,
          colorPrimaryHover: antd.primaryHover,
          handleBg: '#f7fbff',
          handleShadow: '0 2px 5px rgba(2, 12, 27, 0.32)',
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

