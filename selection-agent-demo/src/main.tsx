import React from 'react'
import ReactDOM from 'react-dom/client'
import { message } from 'antd'
import AuthGate from './AuthGate'
import ErrorBoundary from './ErrorBoundary'
import { ThemeProvider } from './ThemeProvider'
import './tokens.css'
import './styles.css'

// 成功 / 失败统一走轻量 toast，不用 alert 弹窗
message.config({ top: 16, duration: 2, maxCount: 2 })

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ThemeProvider>
      <ErrorBoundary>
        <AuthGate />
      </ErrorBoundary>
    </ThemeProvider>
  </React.StrictMode>,
)
