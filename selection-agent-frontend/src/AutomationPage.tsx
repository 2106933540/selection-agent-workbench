import { useEffect, useState } from 'react'
import { Button, Card, Tag, message } from 'antd'
import { fetchAutomationOverview, runAutomation, type AutomationRule, type AutomationRun } from './singleAgentsApi'

export default function AutomationPage({ onOpenWorkflow }: { onOpenWorkflow: (id: string) => void }) {
  const [rules, setRules] = useState<AutomationRule[]>([])
  const [latest, setLatest] = useState<{ id: string; title: string; status: string; result?: Record<string, any>; updated_at?: string } | null>(null)
  const [schedule, setSchedule] = useState<{ enabled: boolean; interval_minutes: number; scheduler_mode: string } | null>(null)
  const [result, setResult] = useState<AutomationRun | null>(null)
  const [loading, setLoading] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const load = async () => {
    setLoading(true)
    setError('')
    try {
      const payload = await fetchAutomationOverview()
      setRules(payload.rules)
      setLatest(payload.latest_workflow)
      setSchedule(payload.schedule)
    } catch (err) {
      const detail = (err as Error).message
      setError(detail)
      message.error(detail)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { void load() }, [])

  const run = async () => {
    setBusy(true)
    setError('')
    try {
      const payload = await runAutomation()
      setResult(payload)
      message.success('自动化检查完成：只生成提醒和工作流产物')
      await load()
    } catch (err) {
      const detail = (err as Error).message
      setError(detail)
      message.error(detail)
    } finally {
      setBusy(false)
    }
  }

  return <div className="wb-page-stack">
    <Card className="ops-panel" size="small" title="自动化任务 Agent" extra={<div className="wb-card-actions"><Tag color={schedule?.enabled ? 'green' : 'default'}>{schedule?.enabled ? `每 ${schedule.interval_minutes} 分钟` : '已关闭'}</Tag><Button size="small" loading={loading} onClick={() => void load()}>刷新</Button></div>}>
      <p className="wb-note">定时检查选品确认、审批待办、上新资料缺口、催办超时和竞品变化。只创建提醒/工作流产物；不会自动审批、改规则或发布。调度模式：{schedule?.scheduler_mode || '—'}。</p>
      {error && <p className="wb-error">{error}</p>}
      <div className="wb-home-actions"><Button size="small" type="primary" loading={busy} onClick={() => void run()}>立即运行自动化检查</Button></div>
    </Card>
    <div className="wb-agent-hub-grid">
      {rules.map(rule => <Card className="ops-panel" size="small" title={rule.label} key={rule.id}><p>{rule.description}</p><Tag color="green">已接入</Tag></Card>)}
    </div>
    {result && <Card className="ops-panel" size="small" title="本次自动化结果" extra={<Tag color="green">不自动发布</Tag>}>
      <p className="wb-agent-summary">{result.summary}</p>
      <div className="wb-agent-metrics">
        <div><small>SLA 升级</small><b>{result.sla_created}</b></div>
        <div><small>资料提醒</small><b>{result.material_reminders.length}</b></div>
        <div><small>竞品变化</small><b>{result.competitor.alerts}</b></div>
        <div><small>工作流</small><b><Button size="small" type="link" onClick={() => onOpenWorkflow(result.workflow_id)}>{result.workflow_id.slice(0, 18)}</Button></b></div>
      </div>
      {result.material_reminders.length > 0 && <ul>{result.material_reminders.map(item => <li key={item.reminder_id}>{item.sku}：{item.missing}</li>)}</ul>}
      <p className="wb-note">no_auto_publish = {String(result.no_auto_publish)}；所有动作需人工审批或领取。</p>
    </Card>}
    {latest?.result && <Card className="ops-panel" size="small" title="最近一次定时运行" extra={<Button size="small" type="link" onClick={() => onOpenWorkflow(latest.id)}>查看工作流</Button>}>
      <p className="wb-note">{latest.updated_at ? new Date(latest.updated_at).toLocaleString('zh-CN', { hour12: false }) : '—'} · {String(latest.result.summary || latest.status)}</p>
    </Card>}
  </div>
}
