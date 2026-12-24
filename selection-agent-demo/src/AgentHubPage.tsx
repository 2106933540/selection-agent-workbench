import { useEffect, useState } from 'react'
import { Button, Card, Tag, message } from 'antd'
import type { Page } from './appConfig'
import { fetchAgentOverview, type SingleAgentSummary } from './singleAgentsApi'

export default function AgentHubPage({ onOpenPage }: { onOpenPage: (page: Page) => void }) {
  const [agents, setAgents] = useState<SingleAgentSummary[]>([])
  const [model, setModel] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const load = async () => {
    setLoading(true)
    setError('')
    try {
      const payload = await fetchAgentOverview()
      setAgents(payload.agents)
      setModel(payload.llm_mode === 'deepseek' ? `模型 ${payload.model}` : `模型 ${payload.llm_mode}`)
    } catch (err) {
      const detail = (err as Error).message
      setError(detail)
      message.error(detail)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { void load() }, [])

  return <div className="wb-page-stack">
    <Card className="ops-panel" size="small" title="Agent 中心" extra={<div className="wb-card-actions"><Tag>{agents.length} 个单 Agent</Tag><Button size="small" loading={loading} onClick={() => void load()}>刷新</Button></div>}>
      <p className="wb-note">五个单 Agent 共享当前角色、行业包、工作流和审批边界。竞品、复盘和自动化任务不自动审批，也不会自动发布或改规则；{model || '模型检测中'}。</p>
      {error && <p className="wb-error">{error}</p>}
    </Card>
    <div className="wb-agent-hub-grid">
      {agents.map(item => <Card
        key={item.id}
        className="ops-panel wb-agent-hub-card"
        size="small"
        title={<span>{item.name}<Tag color={item.status === '已接入' ? 'green' : 'default'} style={{ marginLeft: 8 }}>{item.status}</Tag></span>}
        extra={<Button size="small" type="primary" disabled={!item.available} onClick={() => onOpenPage(item.page as Page)}>打开 Agent</Button>}
      >
        <p>{item.description}</p>
        {item.metrics && Object.keys(item.metrics).length > 0 && <div className="wb-agent-metrics">{Object.entries(item.metrics).map(([key, value]) => <div key={key}><small>{key}</small><b>{value}</b></div>)}</div>}
        {item.latest?.title ? <div className="wb-agent-latest"><small>最近运行</small><b>{item.latest.title}</b><span>{item.latest.status || '—'} · {item.latest.updated_at ? new Date(item.latest.updated_at).toLocaleString('zh-CN', { hour12: false }) : '—'}</span></div> : <p className="wb-note">还没有运行记录。</p>}
        {item.schedule && <p className="wb-note">定时：{item.schedule.enabled ? `每 ${item.schedule.interval_minutes} 分钟` : '关闭'} · 调度模式 {item.schedule.mode}</p>}
        {!item.available && <p className="wb-note">当前岗位没有此 Agent 权限，请由主决策/管理员查看。</p>}
      </Card>)}
    </div>
  </div>
}
