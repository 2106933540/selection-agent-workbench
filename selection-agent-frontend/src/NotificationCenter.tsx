import { Button, Drawer, Empty, Tag } from 'antd'
import type { Page } from './appConfig'
import type { AssistantTask } from './assistantApi'
import type { ApprovalItem } from './workflowApi'
import type { Handoff, Reminder } from './managementApi'
import { taskNeedsAttention, taskStatusLabel } from './assistantTaskStatus'
import AppIcon from './icons'

type Props = {
  open: boolean
  approvals: ApprovalItem[]
  reminders: Reminder[]
  handoffs: Handoff[]
  tasks: AssistantTask[]
  loading: boolean
  onClose: () => void
  onRefresh: () => void
  onNavigate: (page: Page) => void
  onOpenCase: (caseId: string) => void
}

export default function NotificationCenter({ open, approvals, reminders, handoffs, tasks, loading, onClose, onRefresh, onNavigate, onOpenCase }: Props) {
  const attentionTasks = tasks.filter(task => taskNeedsAttention(task.status))
  const pendingHandoffs = handoffs.filter(item => item.status === 'pending')
  const total = approvals.length + reminders.length + pendingHandoffs.length + attentionTasks.length

  const go = (page: Page) => { onClose(); onNavigate(page) }

  return <Drawer
    open={open}
    onClose={onClose}
    width={420}
    title={<span className="wb-notification-title"><AppIcon name="bell" size={17} />通知中心{total > 0 && <Tag color="gold">{total}</Tag>}</span>}
    className="wb-notification-drawer"
    extra={<Button size="small" loading={loading} onClick={onRefresh}>刷新</Button>}
  >
    {!total && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="现在没有需要处理的通知" />}
    {approvals.length > 0 && <section className="wb-notification-section">
      <div className="wb-notification-head"><b>待审批</b><Tag>{approvals.length}</Tag></div>
      {approvals.slice(0, 6).map(item => <button type="button" key={item.id} className="wb-notification-row" onClick={() => go('approvals')}>
        <span><b>{item.title}</b><small>{item.workflow_id} · {item.status}</small></span>
        <AppIcon name="chevron" size={14} />
      </button>)}
    </section>}
    {reminders.length > 0 && <section className="wb-notification-section">
      <div className="wb-notification-head"><b>催办与提及</b><Tag color="gold">{reminders.length}</Tag></div>
      {reminders.slice(0, 6).map(item => <button type="button" key={item.id} className="wb-notification-row" onClick={() => {
        if ((item.source === 'case_mention' || item.source === 'case_nudge') && item.workflow_id) { onClose(); onOpenCase(item.workflow_id) }
        else go('workspace')
      }}>
        <span><b>{item.source === 'case_mention' ? '提及 · ' : item.source === 'case_nudge' ? '催办 · ' : ''}{item.message}</b><small>{item.level === 'urgent' ? '紧急' : item.level === 'attention' ? '待关注' : '提示'} · {item.created_at}</small></span>
        <AppIcon name="chevron" size={14} />
      </button>)}
    </section>}
    {attentionTasks.length > 0 && <section className="wb-notification-section">
      <div className="wb-notification-head"><b>AI 任务</b><Tag color="gold">{attentionTasks.length}</Tag></div>
      {attentionTasks.slice(0, 6).map(task => <button type="button" key={task.id} className="wb-notification-row" onClick={() => go('workspace')}>
        <span><b>{task.goal}</b><small>{task.skillLabel} · {taskStatusLabel(task.status)}</small></span>
        <AppIcon name="chevron" size={14} />
      </button>)}
    </section>}
    {pendingHandoffs.length > 0 && <section className="wb-notification-section">
      <div className="wb-notification-head"><b>待接手上新</b><Tag>{pendingHandoffs.length}</Tag></div>
      {pendingHandoffs.slice(0, 6).map(item => <button type="button" key={item.id} className="wb-notification-row" onClick={() => go('management')}>
        <span><b>{(item.selection as any)?.sku || item.selection_workflow_id}</b><small>等待上新岗接手 · {item.created_at}</small></span>
        <AppIcon name="chevron" size={14} />
      </button>)}
    </section>}
  </Drawer>
}
