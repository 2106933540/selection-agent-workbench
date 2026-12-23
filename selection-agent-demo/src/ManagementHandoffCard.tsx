import { Button, Card, Empty, Input, Select, Tag } from 'antd'
import type { Handoff, TeamMember } from './managementApi'
import AppIcon from './icons'

type Props = {
  handoffs: Handoff[]
  totalHandoffs: number
  query: string
  limit?: number
  canReassign: boolean
  canRemind: boolean
  team: TeamMember[]
  reassignTargets: Record<string, string>
  reminderBusy: string
  onQueryChange: (value: string) => void
  onShowAll: () => void
  onTargetChange: (id: string, value: string) => void
  onReassign: (id: string) => void
  onRemind: (handoff: Handoff) => void
  onPrioritize: (handoff: Handoff) => void
}

export default function ManagementHandoffCard({ handoffs, totalHandoffs, query, limit, canReassign, canRemind, team, reassignTargets, reminderBusy, onQueryChange, onShowAll, onTargetChange, onReassign, onRemind, onPrioritize }: Props) {
  const rows = limit ? handoffs.slice(0, limit) : handoffs
  return <Card className="ops-panel" size="small" title="上新交接" extra={<div className="wb-card-actions"><Tag>{handoffs.length} 个</Tag>{limit && totalHandoffs > limit && <Button size="small" type="link" onClick={onShowAll}>查看全部</Button>}</div>}>
    <div className="wb-list-search"><Input size="small" value={query} onChange={event => onQueryChange(event.target.value)} prefix={<AppIcon name="selection" size={15} />} placeholder="搜索交接标题、SKU、负责人或状态" allowClear /></div>
    {rows.length ? rows.map(item => <div className="wb-handoff-row" key={item.id}>
      <div><b>{item.selection?.title || item.selection?.sku || '选品结论'}</b><small>SKU {item.selection?.sku || '—'} · {item.status} · 优先级 {item.priority} · 负责人 {item.assignee || '未分配'}</small></div>
      <div className="wb-row-actions">
        {canReassign && item.status !== 'completed' && <>
          <Select size="small" value={reassignTargets[item.id] || undefined} placeholder="改派给" style={{ width: 128 }} options={team.filter(member => member.role === item.to_role).map(member => ({ value: member.username, label: `${member.name} · ${member.username}` }))} onChange={value => onTargetChange(item.id, value)} />
          <Button size="small" loading={reminderBusy === item.id} disabled={!reassignTargets[item.id]} onClick={() => onReassign(item.id)}>改派</Button>
        </>}
        {canRemind && <Button size="small" loading={reminderBusy === item.id} onClick={() => onRemind(item)}>催办上新</Button>}
        {canRemind && item.status === 'pending' && <Button size="small" loading={reminderBusy === item.id} onClick={() => onPrioritize(item)}>提优先级</Button>}
      </div>
    </div>) : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无上新交接" />}
  </Card>
}
