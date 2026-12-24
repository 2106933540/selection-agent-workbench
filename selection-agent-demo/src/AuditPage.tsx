import { useEffect, useState } from 'react'
import { Alert, Button, Card, Input, Popconfirm, Select, Table, Tag, message } from 'antd'
import { deleteAuditLogs, fetchAuditLogs, type AuditLog } from './auditApi'
import type { AuthUser } from './authApi'

const ACTION_LABELS: Record<string, string> = {
  'auth.login': '登录',
  'auth.logout': '退出',
  'copilot.chat': 'Copilot 对话',
  'workflow.approval.decide': '审批决策',
  'workflow.approval.batch_decide': '批量审批',
  'selection.confirm': '确认选品',
  'handoff.accept': '接手交接',
  'handoff.reassign': '改派交接',
  'handoff.prioritize': '交接优先级',
  'reminder.create': '创建催办',
  'reminder.ack': '确认催办',
  'workflow.pause': '暂停工作流',
  'workflow.resume': '恢复工作流',
  'workflow.takeover': '人工接管',
  'management.command': '管理指令',
  'sla.escalation': 'SLA 升级',
  'audit.logs.batch_delete': '批量删除审计日志',
}

function labelAction(action: string) {
  return ACTION_LABELS[action] || action
}

function formatTime(value: string) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN', { hour12: false })
}

export default function AuditPage({ user }: { user: AuthUser }) {
  const [logs, setLogs] = useState<AuditLog[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [action, setAction] = useState('')
  const [resourceId, setResourceId] = useState('')
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const [deleting, setDeleting] = useState(false)
  const [total, setTotal] = useState(0)
  const [deletionNotice, setDeletionNotice] = useState('')
  const canDelete = user.permissions.includes('audit:delete')

  const load = async (nextAction = action, nextResourceId = resourceId) => {
    setLoading(true)
    setError('')
    setDeletionNotice('')
    try {
      const page = await fetchAuditLogs({ action: nextAction, resource_id: nextResourceId, limit: 500 })
      setLogs(page.items); setTotal(page.total)
      setSelectedIds([])
      return page.total
    } catch (err) {
      setError((err as Error).message)
      message.error((err as Error).message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { void load('', '') }, [])
  const deleteSelected = async () => {
    if (!canDelete || !selectedIds.length || deleting) return
    setDeleting(true)
    try {
      const result = await deleteAuditLogs(selectedIds)
      message.success(`已删除 ${result.deleted} 条审计日志${result.skipped ? `，${result.skipped} 条不存在或不属于当前组织` : ''}`)
      setSelectedIds([])
      const totalAfter = await load(action, resourceId)
      setDeletionNotice(`已删除 ${result.deleted} 条日志${result.skipped ? `，跳过 ${result.skipped} 条` : ''}；当前筛选还剩 ${totalAfter} 条。更早的日志会向前补位，因此列表行数可能没变；删除动作本身已新增 1 条审计记录。`)
    } catch (err) { message.error((err as Error).message) }
    finally { setDeleting(false) }
  }

  return <div className="wb-page-stack">
    <Card
      className="ops-panel"
      size="small"
      title="审计日志"
      extra={<Tag>共 {total} 条 · 当前显示最近 {logs.length} 条</Tag>}
    >
      <p className="wb-note">记录登录、Copilot 对话、审批、确认、交接和 SLA 动作；每条记录保留 request id，便于从日志追踪到请求、工具调用和最终动作。</p>
      <p className="wb-note">为避免一次加载过多，这里只显示符合条件的最新 500 条；表头上方的总数是当前筛选下的完整数量。删除后更早的日志会向前补位，所以表格行数可能看起来没变，但总数会减少，并会显示下面的删除回执。</p>
      {deletionNotice && <Alert type="success" showIcon message={deletionNotice} />}
      {error && <p className="wb-error">{error}</p>}
      <div className="wb-audit-filters">
        <Select
          size="small"
          allowClear
          style={{ width: 200 }}
          value={action || undefined}
          placeholder="动作类型"
          options={Object.entries(ACTION_LABELS).map(([value, label]) => ({ value, label }))}
          onChange={value => { const next = value || ''; setAction(next); void load(next, resourceId) }}
        />
        <Input
          size="small"
          allowClear
          style={{ width: 240 }}
          value={resourceId}
          placeholder="资源 ID / 工作流 ID"
          onChange={event => setResourceId(event.target.value)}
          onPressEnter={() => void load(action, resourceId)}
        />
        <Button size="small" loading={loading} onClick={() => void load(action, resourceId)}>查询</Button>
      </div>
    </Card>

    <Card className="ops-panel" size="small" title="最近动作" extra={<span className="wb-note">按组织隔离 · 仅老板/决策和管理员可读</span>}>
      <Table<AuditLog>
        size="small"
        rowKey="id"
        loading={loading}
        dataSource={logs}
        pagination={{ pageSize: 20, showSizeChanger: false }}
        scroll={{ x: 860 }}
        locale={{ emptyText: '当前筛选下没有审计记录' }}
        rowSelection={canDelete ? { selectedRowKeys: selectedIds, onChange: keys => setSelectedIds(keys.map(String)) } : undefined}
        expandable={{
          expandedRowRender: record => <pre className="wb-audit-detail">{JSON.stringify(record.detail, null, 2)}</pre>,
          rowExpandable: record => Object.keys(record.detail || {}).length > 0,
        }}
        columns={[
          { title: '时间', dataIndex: 'created_at', width: 170, render: (value: string) => formatTime(value) },
          { title: '操作者', dataIndex: 'actor_name', width: 130, render: (value: string, record) => <div><b>{value || 'system'}</b><small className="wb-audit-sub">{record.user_id || '—'}</small></div> },
          { title: '动作', dataIndex: 'action', width: 150, render: (value: string) => <Tag>{labelAction(value)}</Tag> },
          { title: '资源', dataIndex: 'resource_id', width: 190, render: (value: string, record) => <div><b>{value || '—'}</b><small className="wb-audit-sub">{record.resource_type || '—'}</small></div> },
          { title: 'Request ID', dataIndex: 'request_id', width: 180, render: (value: string) => <code className="wb-audit-request">{value || '—'}</code> },
        ]}
      />
      {canDelete && <div className="wb-audit-delete"><Popconfirm title={`删除选中的 ${selectedIds.length} 条审计日志？`} description="删除后不可恢复；本次删除动作会留下一条新的审计记录。" okText="批量删除" cancelText="取消" okButtonProps={{ danger: true }} disabled={!selectedIds.length || deleting} onConfirm={() => void deleteSelected()}><Button danger disabled={!selectedIds.length} loading={deleting}>批量删除所选（{selectedIds.length}）</Button></Popconfirm><span className="wb-note">仅管理员可删除；只影响当前组织，删除动作本身写入审计。</span></div>}
    </Card>
  </div>
}
