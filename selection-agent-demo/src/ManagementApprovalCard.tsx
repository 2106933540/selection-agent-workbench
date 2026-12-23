import { Button, Card, Empty, Input, Tag } from 'antd'
import type { ApprovalItem } from './workflowApi'
import AppIcon from './icons'

type Props = {
  approvals: ApprovalItem[]
  totalApprovals: number
  query: string
  limit?: number
  canDecide: boolean
  canRemind: boolean
  reminderBusy: string
  onQueryChange: (value: string) => void
  onShowAll: () => void
  onOpenApprovals: () => void
  onRemind: (approval: ApprovalItem) => void
}

export default function ManagementApprovalCard({ approvals, totalApprovals, query, limit, canDecide, canRemind, reminderBusy, onQueryChange, onShowAll, onOpenApprovals, onRemind }: Props) {
  const rows = limit ? approvals.slice(0, limit) : approvals
  return <Card className="ops-panel" size="small" title="待审批" extra={<div className="wb-card-actions"><Tag>{approvals.length} 条</Tag>{limit && totalApprovals > limit && <Button size="small" type="link" onClick={onShowAll}>查看全部</Button>}</div>}>
    <div className="wb-list-search"><Input size="small" value={query} onChange={event => onQueryChange(event.target.value)} prefix={<AppIcon name="selection" size={15} />} placeholder="搜索审批标题、SKU、类型或发起岗位" allowClear /></div>
    {rows.length ? <div className="wb-management-list">{rows.map(item => <div className="wb-handoff-row" key={item.id}><div><b>{item.workflow_title || item.title}</b><small>{item.workflow_type} · {item.sku || '—'} · 来源岗位 {item.owner_role || '—'}</small></div><div className="wb-row-actions">{canDecide && <Button size="small" onClick={onOpenApprovals}>去审批</Button>}{canRemind && <Button size="small" loading={reminderBusy === item.id} onClick={() => onRemind(item)}>催办</Button>}</div></div>)}</div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="没有待审批事项" />}
  </Card>
}
