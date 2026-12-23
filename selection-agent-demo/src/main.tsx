import React from 'react'
import ReactDOM from 'react-dom/client'
import { ConfigProvider, message, theme as antdTheme } from 'antd'
import type { ThemeConfig } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import AuthGate from './AuthGate'
import './tokens.css'
import './styles.css'

/**
 * Ant Design 深色算法映射到 tokens.css 的深蓝工作区，
 * 让组件库自带按钮/卡片/弹层与自定义工作台共用同一套视觉语言。
 */
const theme: ThemeConfig = {
  algorithm: antdTheme.darkAlgorithm,
  token: {
    colorPrimary: '#3a66c4',
    colorInfo: '#3a66c4',
    colorSuccess: '#49c08a',
    colorWarning: '#e4a445',
    colorError: '#f07070',
    colorText: '#e6eef8',
    colorTextSecondary: '#aebecd',
    colorTextTertiary: '#8497ab',
    colorBorder: 'rgba(154, 184, 220, 0.18)',
    colorBorderSecondary: 'rgba(154, 184, 220, 0.12)',
    colorBgLayout: '#0e1b29',
    colorBgContainer: '#152638',
    colorBgElevated: '#1a2c40',
    colorLink: '#93b4f7',
    colorLinkHover: '#bfd2ff',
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
      trackBg: '#0c1824',
      itemSelectedBg: '#1a2c40',
      itemColor: '#8497ab',
      itemSelectedColor: '#e6eef8',
    },
    Modal: {
      borderRadiusLG: 20,
      contentBg: '#152638',
      headerBg: '#152638',
    },
    Table: {
      headerBg: '#0f1d2b',
      borderColor: '#22344a',
      rowHoverBg: '#1a2c40',
      headerColor: '#8ea1b6',
    },
    Tag: {
      defaultBg: '#1a2c40',
      defaultColor: '#aebecd',
      borderRadiusSM: 999,
    },
    Input: {
      controlHeight: 40,
      colorBorder: 'rgba(154, 184, 220, 0.18)',
      activeBorderColor: '#4b7dff',
      hoverBorderColor: '#5c7396',
      activeShadow: '0 0 0 3px rgba(75, 125, 255, 0.18)',
    },
    Select: {
      controlHeight: 40,
      selectorBg: '#152638',
      optionSelectedBg: '#213a57',
    },
    Tooltip: {
      colorBgSpotlight: '#0a1420',
    },
    Message: {
      contentBg: '#152638',
    },
  },
}

// 成功 / 失败统一走轻量 toast，不用 alert 弹窗
message.config({ top: 16, duration: 2, maxCount: 2 })

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ConfigProvider locale={zhCN} theme={theme}>
      <AuthGate />
    </ConfigProvider>
  </React.StrictMode>,
)
