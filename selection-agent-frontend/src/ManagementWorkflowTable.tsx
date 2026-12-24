import { Button, Card, Empty, Input, Select, Tag } from 'antd'
import type { WorkflowSummary } from './workflowApi'
import AppIcon from './icons'

type Props = {
  workflows: WorkflowSummary[]
  query: string
  status: string
  onQueryChange: (value: string) => void
  onStatusChange: (value: string) => void
  onOpen: (workflowId: string) => void
}

export default function ManagementWorkflowTable({ workflows, query, status, onQueryChange, onStatusChange, onOpen }: Props) {
  const statuses = Array.from(new Set(workflows.map(item => item.status).filter(Boolean)))
  const term = query.trim().toLowerCase()
  const filteredWorkflows = workflows.filter(item => {
    if (status !== 'all' && item.status !== status) return false
    if (!term) return true
    return [item.title, item.sku, item.owner_role, item.id].some(value => String(value || '').toLowerCase().includes(term))
  })

  return <Card className="ops-panel" size="small" title="工作流与报告" extra={<Tag>{filteredWorkflows.length} / {workflows.length} 条</Tag>}>
    <div className="wb-workflow-filters">
      <Input size="small" value={query} onChange={event => onQueryChange(event.target.value)} prefix={<AppIcon name="selection" size={15} />} placeholder="搜索标题、SKU、岗位或工作流 ID" allowClear />
      <Select size="small" value={status} onChange={onStatusChange} options={[{ value: 'all', label: '全部状态' }, ...statuses.map(value => ({ value, label: value }))]} />
    </div>
    {filteredWorkflows.length ? <>
      <div className="wb-table-wrap wb-workflow-table-wrap"><table className="wb-table"><thead><tr><th>工作流</th><th>类型</th><th>状态</th><th>SKU</th><th>岗位</th><th>报告</th><th>操作</th></tr></thead><tbody>{filteredWorkflows.slice(0, 50).map(item => <tr key={item.id}><td>{item.title}</td><td>{item.type}</td><td><Tag>{item.status}</Tag></td><td>{item.sku || '—'}</td><td>{item.owner_role || '—'}</td><td>{item.type === 'selection' && item.result.selection_session_id ? <a className="wb-report-link" href={`/api/sessions/${encodeURIComponent(item.result.selection_session_id)}/report.md`} target="_blank" rel="noreferrer">下载报告</a> : '—'}</td><td><Button size="small" onClick={() => onOpen(item.id)}>查看</Button></td></tr>)}</tbody></table></div>
      <div className="wb-workflow-cards">{filteredWorkflows.slice(0, 50).map(item => <div className="wb-workflow-card" key={item.id}>
        <div className="wb-workflow-card-head"><b>{item.title}</b><Tag>{item.status}</Tag></div>
        <small>{item.type} · SKU {item.sku || '—'} · 岗位 {item.owner_role || '—'}</small>
        <div className="wb-workflow-card-actions">
          {item.type === 'selection' && item.result.selection_session_id ? <a className="wb-report-link" href={`/api/sessions/${encodeURIComponent(item.result.selection_session_id)}/report.md`} target="_blank" rel="noreferrer">下载报告</a> : <span className="wb-note">无报告</span>}
          <Button size="small" onClick={() => onOpen(item.id)}>查看</Button>
        </div>
      </div>)}</div>
    </> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="没有匹配的工作流" />}
  </Card>
}
