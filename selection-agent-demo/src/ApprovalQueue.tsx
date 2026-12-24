import type { ReactNode } from 'react'
import { Button, Card, Checkbox, Empty, Input, Skeleton, Tag } from 'antd'
import type { ApprovalItem } from './workflowApi'
import AppIcon from './icons'

type Props = {
  approvals: ApprovalItem[]
  totalApprovals: number
  approvalsLoading: boolean
  approvalBusy: boolean
  approvalComments: Record<string, string>
  batchComment: string
  approvalQuery: string
  approvalSelection: string[]
  guide: ReactNode
  onQueryChange: (value: string) => void
  onBatchCommentChange: (value: string) => void
  onCommentChange: (id: string, value: string) => void
  onSelectionChange: (ids: string[]) => void
  onRefresh: () => void
  onDecision: (approval: ApprovalItem, decision: 'approved' | 'rejected') => void
  onBatch: (decision: 'approved' | 'rejected', ids: string[]) => void
  onOpenWorkflow: (workflowId: string) => void
  onGoSelection: () => void
  onGoListing: () => void
}

function formatValue(value: unknown): string {
  if (value === null || value === undefined) return '—'
  if (typeof value === 'string') return value
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  try {
    return JSON.stringify(value)
  } catch {
    return String(value)
  }
}

export default function ApprovalQueue({
  approvals,
  totalApprovals,
  approvalsLoading,
  approvalBusy,
  approvalComments,
  batchComment,
  approvalQuery,
  approvalSelection,
  guide,
  onQueryChange,
  onBatchCommentChange,
  onCommentChange,
  onSelectionChange,
  onRefresh,
  onDecision,
  onBatch,
  onOpenWorkflow,
  onGoSelection,
  onGoListing,
}: Props) {
  const visibleIds = approvals.map(approval => approval.id)
  const allVisibleSelected = visibleIds.length > 0 && visibleIds.every(id => approvalSelection.includes(id))
  const someVisibleSelected = visibleIds.some(id => approvalSelection.includes(id))

  return <div className="wb-page-stack">
    <Card className="ops-panel" size="small" title="人工审批队列" extra={<><Tag>{approvals.length} / {totalApprovals} 待处理</Tag><Button size="small" onClick={onRefresh}>刷新</Button></>}>
      <p className="wb-note">这里汇总选品结论、上新计划、内容/合规和上线复盘的待审批项；审批动作写入工作流状态，不会自动发布。</p>
      <div className="wb-result-actions">
        <Input size="small" value={approvalQuery} onChange={event => onQueryChange(event.target.value)} prefix={<AppIcon name="selection" size={15} />} placeholder="搜索审批标题、SKU、类型或发起岗位" allowClear />
        <Input size="small" value={batchComment} onChange={event => onBatchCommentChange(event.target.value)} placeholder="批量审批意见（通过可选，驳回必填）" aria-label="批量审批意见" />
      </div>
      <div className="wb-batch-toolbar">
        <Checkbox
          checked={allVisibleSelected}
          indeterminate={someVisibleSelected && !allVisibleSelected}
          disabled={!visibleIds.length}
          onChange={event => onSelectionChange(event.target.checked ? Array.from(new Set([...approvalSelection, ...visibleIds])) : approvalSelection.filter(id => !visibleIds.includes(id)))}
        >全选当前 {visibleIds.length} 项</Checkbox>
        <span className="wb-note">已选 {approvalSelection.length} 项</span>
        <Button size="small" type="primary" loading={approvalBusy} disabled={!approvalSelection.length} onClick={() => onBatch('approved', approvalSelection)}>通过所选</Button>
        <Button size="small" danger loading={approvalBusy} disabled={!approvalSelection.length} onClick={() => onBatch('rejected', approvalSelection)}>拒绝所选</Button>
      </div>
      {approvalsLoading ? <Skeleton active paragraph={{ rows: 4 }} /> : approvals.length ? approvals.map(approval => (
        <div className="wb-approval" key={approval.id}>
          <div className="wb-approval-head">
            <Checkbox className="wb-approval-select" checked={approvalSelection.includes(approval.id)} onChange={event => onSelectionChange(event.target.checked ? Array.from(new Set([...approvalSelection, approval.id])) : approvalSelection.filter(id => id !== approval.id))} aria-label={`选择审批 ${approval.title}`} />
            <div><b>{approval.title}</b><small>{approval.workflow_title} · {approval.workflow_type} · {approval.sku || '—'} · {approval.channel || '—'} · 发起：{approval.requested_by || 'system'}</small></div>
            <Tag color="gold">{approval.status}</Tag>
          </div>
          <div className="wb-diff">
            {approval.diff?.kind === 'new' && <Tag>首次生成</Tag>}
            {approval.diff?.kind === 'update' && <Tag>重新生成</Tag>}
            {(approval.diff?.items ?? []).map((item, index) => <div className="wb-diff-item" key={`${approval.id}-${index}`}>
              <b>{item.field}</b><span><span className="wb-diff-before">{formatValue(item.before)}</span><span className="wb-diff-arrow">→</span><span>{formatValue(item.after)}</span></span>
            </div>)}
          </div>
          <div className="wb-result-actions">
            <Input size="small" value={approvalComments[approval.id] ?? ''} onChange={event => onCommentChange(approval.id, event.target.value)} placeholder="审批意见（通过可选，驳回必填）" aria-label={`${approval.title}审批意见`} />
            <Button type="primary" size="small" loading={approvalBusy} onClick={() => onDecision(approval, 'approved')}>通过</Button>
            <Button danger size="small" loading={approvalBusy} onClick={() => onDecision(approval, 'rejected')}>拒绝</Button>
            <Button size="small" onClick={() => onOpenWorkflow(approval.workflow_id)}>查看步骤</Button>
          </div>
        </div>
      )) : <Empty className="wb-empty-state" image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无待审批项">
        <p className="wb-note">运行选品分析、生成上新方案或完成上线复盘后，审批项会出现在这里。</p>
        <div className="wb-empty-actions">
          <Button size="small" type="primary" onClick={onGoSelection}>去运行选品分析</Button>
          <Button size="small" onClick={onGoListing}>去生成上新方案</Button>
        </div>
      </Empty>}
    </Card>
    {guide}
  </div>
}
