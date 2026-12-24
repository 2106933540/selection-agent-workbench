import { useEffect, useState } from 'react'
import { Button, Card, Input, Select, Table, Tag, message } from 'antd'
import { fetchAuditLogs, type AuditLog } from './auditApi'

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
}

function labelAction(action: string) {
  return ACTION_LABELS[action] || action
}

function formatTime(value: string) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN', { hour12: false })
}

export default function AuditPage() {
  const [logs, setLogs] = useState<AuditLog[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [action, setAction] = useState('')
  const [resourceId, setResourceId] = useState('')

  const load = async (nextAction = action, nextResourceId = resourceId) => {
    setLoading(true)
    setError('')
    try {
      setLogs(await fetchAuditLogs({ action: nextAction, resource_id: nextResourceId, limit: 200 }))
    } catch (err) {
      setError((err as Error).message)
      message.error((err as Error).message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { void load('', '') }, [])

  return <div className="wb-page-stack">
    <Card
      className="ops-panel"
      size="small"
      title="审计日志"
      extra={<Tag>{logs.length} 条最近记录</Tag>}
    >
      <p className="wb-note">记录登录、Copilot 对话、审批、确认、交接和 SLA 动作；每条记录保留 request id，便于从日志追踪到请求、工具调用和最终动作。</p>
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
    </Card>
  </div>
}
