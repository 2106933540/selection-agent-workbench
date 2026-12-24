import { useMemo, type ReactNode } from 'react'
import { ConfigProvider, theme as antdTheme } from 'antd'
import type { ThemeConfig } from 'antd'
import zhCN from 'antd/locale/zh_CN'

/**
 * 全站只保留一套浅色主题。页面视觉通过 tokens.css 与 assistant.css 控制，
 * 这里只负责把同一套浅色 token 交给 Ant Design，不再提供深色切换。
 */
export function ThemeProvider({ children }: { children: ReactNode }) {
  const themeConfig = useMemo<ThemeConfig>(() => ({
    algorithm: antdTheme.defaultAlgorithm,
    token: {
      colorPrimary: '#4f82ff',
      colorInfo: '#4f82ff',
      colorSuccess: '#2f9e6f',
      colorWarning: '#b7791f',
      colorError: '#c25555',
      colorText: '#1c3049',
      colorTextSecondary: '#5c7088',
      colorTextTertiary: '#8a9bb1',
      colorTextQuaternary: '#a9b7c8',
      colorTextLightSolid: '#ffffff',
      colorTextDisabled: '#a9b7c8',
      colorTextPlaceholder: '#98a8bc',
      colorBorder: '#dbe5f3',
      colorBorderSecondary: '#e8eff9',
      colorBgLayout: '#f4f8ff',
      colorBgContainer: '#ffffff',
      colorBgElevated: '#ffffff',
      colorBgSpotlight: '#1c3049',
      colorBgMask: 'rgba(25, 51, 94, 0.34)',
      colorLink: '#2f5fc4',
      colorLinkHover: '#234a9e',
      colorFillAlter: '#f7faff',
      colorFillSecondary: '#eef5ff',
      borderRadius: 14,
      borderRadiusSM: 10,
      borderRadiusLG: 18,
      fontSize: 14,
      lineHeight: 1.6,
      fontFamily: "Inter, 'Segoe UI Variable', 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif",
      boxShadowSecondary: '0 18px 44px rgba(30, 61, 110, 0.14)',
      motionDurationFast: '0.16s',
      motionDurationMid: '0.2s',
      motionDurationSlow: '0.24s',
    },
    components: {
      Button: {
        controlHeight: 40,
        fontWeight: 600,
        borderRadius: 13,
        primaryShadow: '0 8px 20px rgba(63, 111, 230, 0.20)',
        defaultShadow: 'none',
        dangerShadow: 'none',
      },
      Card: {
        borderRadiusLG: 18,
        boxShadowTertiary: '0 2px 4px rgba(30, 61, 110, 0.03), 0 10px 28px rgba(30, 61, 110, 0.07)',
        headerBg: 'transparent',
        headerFontSize: 14,
        bodyPadding: 20,
      },
      Segmented: {
        trackBg: '#f1f6ff',
        itemSelectedBg: '#ffffff',
        itemColor: '#6b7f99',
        itemSelectedColor: '#2f5fc4',
      },
      Modal: {
        borderRadiusLG: 22,
        contentBg: '#ffffff',
        headerBg: '#ffffff',
      },
      Table: {
        headerBg: '#f5f9ff',
        borderColor: '#e8eff9',
        rowHoverBg: '#f7fbff',
        headerColor: '#5c7088',
      },
      Tag: {
        defaultBg: '#f1f6ff',
        defaultColor: '#5c7088',
        borderRadiusSM: 999,
      },
      Input: {
        controlHeight: 40,
        colorBorder: '#dbe5f3',
        activeBorderColor: '#6b9bff',
        hoverBorderColor: '#a9c1ef',
        activeShadow: '0 0 0 3px rgba(79, 130, 255, 0.16)',
        hoverBg: '#ffffff',
      },
      Select: {
        controlHeight: 40,
        selectorBg: '#ffffff',
        optionSelectedBg: '#edf4ff',
      },
      Switch: {
        colorPrimary: '#4f82ff',
        colorPrimaryHover: '#3f6fe0',
        handleBg: '#ffffff',
        handleShadow: '0 2px 5px rgba(30, 61, 110, 0.18)',
      },
      Tooltip: {
        colorBgSpotlight: '#1c3049',
      },
      Message: {
        contentBg: '#ffffff',
      },
    },
  }), [])

  return <ConfigProvider locale={zhCN} theme={themeConfig}>{children}</ConfigProvider>
}
