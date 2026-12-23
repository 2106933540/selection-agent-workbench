import { Button, Card, Tag } from 'antd'
import type { SlaStatus } from './managementApi'

type Props = {
  sla: SlaStatus
  canEscalate: boolean
  busy: boolean
  onRunEscalation: () => void
}

const metrics: Array<[string, keyof Pick<SlaStatus, 'pending_selection_confirmations' | 'pending_approvals_overdue' | 'unassigned_handoffs' | 'pending_handoffs_overdue' | 'open_reminders_overdue'>]> = [
  ['待运营确认', 'pending_selection_confirmations'],
  ['审批超时', 'pending_approvals_overdue'],
  ['未分配交接', 'unassigned_handoffs'],
  ['交接超时', 'pending_handoffs_overdue'],
  ['催办超时', 'open_reminders_overdue'],
]

export default function ManagementSlaCard({ sla, canEscalate, busy, onRunEscalation }: Props) {
  return <Card
    className="ops-panel"
    size="small"
    title="SLA 自动升级"
    extra={<Tag color={sla.pending_handoffs_overdue || sla.pending_approvals_overdue ? 'orange' : 'green'}>{sla.auto_escalation_enabled ? `每 ${sla.interval_minutes} 分钟巡检` : '已关闭'}</Tag>}
  >
    <p className="wb-note">后台只生成催办提醒，不会自动审批或发布；对超时未审批、未分配/未接手交接和未处理催办进行幂等升级。</p>
    <div className="wb-metric-grid">
      {metrics.map(([label, key]) => <div key={key}><small>{label}</small><strong>{sla[key]}</strong></div>)}
    </div>
    {canEscalate && <div className="wb-home-actions">
      <Button size="small" loading={busy} onClick={onRunEscalation}>立即检查</Button>
      <span className="wb-note">审批 SLA {sla.approval_sla_hours}h · 交接 SLA {sla.handoff_sla_hours}h</span>
    </div>}
  </Card>
}
