import { Component, type ErrorInfo, type ReactNode } from 'react'
import { Button, Card } from 'antd'

type Props = { children: ReactNode }
type State = { error: Error | null }

export default class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null }

  static getDerivedStateFromError(error: Error): State {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('Application render error', error, info.componentStack)
  }

  render() {
    if (!this.state.error) return this.props.children
    const message = this.state.error.message || '页面渲染时发生未知错误'
    return <div className="wb-fatal">
      <Card className="ops-panel wb-fatal-card" title="页面遇到问题">
        <p className="wb-fatal-copy">页面的一部分没有成功加载。可以先重新加载；如果问题持续出现，请检查本机服务是否正常，并查看浏览器控制台。</p>
        <pre className="wb-fatal-detail">{message}</pre>
        <div className="wb-home-actions">
          <Button type="primary" onClick={() => window.location.reload()}>重新加载</Button>
          <Button onClick={() => window.location.assign('/')}>返回入口</Button>
        </div>
      </Card>
    </div>
  }
}
