import { useEffect, useState } from 'react'
import { Button, Card, Input, Tag, message } from 'antd'
import type { AuthUser } from './authApi'
import type { CompetitorAnalysis, CompetitorSnapshot } from './singleAgentsApi'
import { analyzeCompetitor, fetchCompetitorOverview, syncCompetitorFeed } from './singleAgentsApi'

export default function CompetitorPage({ user, onOpenWorkflow }: { user: AuthUser; onOpenWorkflow: (id: string) => void }) {
  const [snapshots, setSnapshots] = useState<CompetitorSnapshot[]>([])
  const [analysis, setAnalysis] = useState<CompetitorAnalysis | null>(null)
  const [feed, setFeed] = useState<{ configured: boolean; mode: string; description: string } | null>(null)
  const [latestWorkflow, setLatestWorkflow] = useState<{ id: string; title: string; status: string } | null>(null)
  const [ownPrice, setOwnPrice] = useState('')
  const [ownSku, setOwnSku] = useState('')
  const [loading, setLoading] = useState(false)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')

  const load = async () => {
    setLoading(true)
    setError('')
    try {
      const payload = await fetchCompetitorOverview()
      setSnapshots(payload.snapshots)
      setAnalysis(payload.analysis)
      setFeed(payload.feed)
      setLatestWorkflow(payload.latest_workflow)
    } catch (err) {
      const detail = (err as Error).message
      setError(detail)
      message.error(detail)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { void load() }, [])

  const analyze = async (sync: boolean) => {
    setBusy(sync ? 'sync' : 'analyze')
    setError('')
    try {
      const result = await analyzeCompetitor({ sync, own_price: ownPrice ? Number(ownPrice) : null, own_sku: ownSku.trim() })
      setAnalysis(result)
      if (result.workflow_id) setLatestWorkflow({ id: result.workflow_id, title: '竞品监控 · 价格带与变化', status: 'completed' })
      message.success(result.status === 'empty' ? '还没有竞品快照，请先同步 feed 或导入快照' : `竞品检查完成：${result.alerts.length} 条变化`)
    } catch (err) {
      const detail = (err as Error).message
      setError(detail)
      message.error(detail)
    } finally {
      setBusy('')
    }
  }

  const sync = async () => {
    setBusy('sync')
    try {
      const result = await syncCompetitorFeed()
      if (result.status === 'disabled') message.warning(result.reason || '竞品 feed 未配置')
      else { message.success(`已同步 ${result.count ?? 0} 条竞品快照`); await analyze(false) }
    } catch (err) {
      message.error((err as Error).message)
    } finally {
      setBusy('')
    }
  }

  const canManage = user.permissions.includes('connector:manage')
  const rows = analysis?.latest_snapshots ?? snapshots
  return <div className="wb-page-stack">
    <Card className="ops-panel" size="small" title="竞品监控 Agent" extra={<div className="wb-card-actions"><Tag color={analysis?.alerts?.length ? 'orange' : 'green'}>{analysis?.alerts?.length ?? 0} 条变化</Tag><Button size="small" loading={loading} onClick={() => void load()}>刷新</Button></div>}>
      <p className="wb-note">保留每次竞品抓取历史，比较价格、评分和评价数变化，输出价格带、竞争位置、提醒和可回放工作流。不会自动改价或发布。</p>
      {error && <p className="wb-error">{error}</p>}
      <div className="wb-competitor-controls">
        <Input size="small" style={{ width: 150 }} value={ownPrice} onChange={event => setOwnPrice(event.target.value)} placeholder="自有商品售价（可选）" aria-label="自有商品售价" />
        <Input size="small" style={{ width: 150 }} value={ownSku} onChange={event => setOwnSku(event.target.value)} placeholder="自有 SKU（可选）" aria-label="自有 SKU" />
        <Button size="small" type="primary" loading={busy === 'analyze'} onClick={() => void analyze(false)}>运行监控</Button>
        {canManage && <Button size="small" loading={busy === 'sync'} onClick={() => void sync()}>同步竞品 feed</Button>}
        <Tag>{feed?.configured ? `feed ${feed.mode}` : 'feed 未配置'}</Tag>
      </div>
    </Card>

    {analysis && <>
      <Card className="ops-panel" size="small" title="Agent 结论" extra={<Tag>{analysis.history_count} 条历史快照</Tag>}>
        <p className="wb-agent-summary">{analysis.summary}</p>
        <div className="wb-agent-metrics">
          <div><small>快照</small><b>{analysis.snapshot_count}</b></div>
          <div><small>价格带</small><b>{analysis.price_band.low ?? '—'}–{analysis.price_band.high ?? '—'}</b></div>
          <div><small>中位价</small><b>{analysis.price_band.median ?? '—'}</b></div>
          <div><small>竞争位置</small><b>{analysis.position}</b></div>
        </div>
        <ul>{analysis.recommendations.map((item, index) => <li key={index}>{item}</li>)}</ul>
        {latestWorkflow && <div className="wb-report-links"><Button size="small" type="link" onClick={() => onOpenWorkflow(latestWorkflow.id)}>查看最近监控工作流</Button></div>}
      </Card>
      {analysis.alerts.length > 0 && <Card className="ops-panel" size="small" title="变化提醒" extra={<Tag color={analysis.severity === 'high' ? 'red' : 'gold'}>{analysis.alerts.length} 条</Tag>}>
        {analysis.alerts.map(alert => <div className="ops-run" key={`${alert.key}-${alert.type}`}><Tag color={alert.severity === 'high' ? 'red' : alert.severity === 'warning' ? 'gold' : 'blue'}>{alert.severity}</Tag><span>{alert.message}<small>{alert.sku} · {alert.type}</small></span></div>)}
      </Card>}
      <Card className="ops-panel" size="small" title="竞品快照" extra={<Tag>{rows.length} 个</Tag>}>
        <div className="wb-table-wrap"><table className="wb-mini-table"><thead><tr><th>SKU</th><th>名称</th><th>价格</th><th>评分</th><th>评价数</th><th>来源</th><th>抓取时间</th></tr></thead><tbody>{rows.map(item => <tr key={item.id}><td>{item.sku || '—'}</td><td>{item.name || '—'}</td><td>{item.price ?? '—'}</td><td>{item.rating ?? '—'}</td><td>{item.reviews_count ?? '—'}</td><td>{item.source}</td><td>{item.captured_at}</td></tr>)}</tbody></table></div>
      </Card>
    </>}
  </div>
}
