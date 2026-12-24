import { useCallback, useEffect, useState } from 'react'
import { Button, Card, Drawer, Empty, Input, Pagination, Popconfirm, Segmented, Skeleton, Tag, message } from 'antd'
import type { Page } from './appConfig'
import { continueAssistantTask, fetchAssistantTaskPage, updateAssistantTask, type AssistantTask } from './assistantApi'
import { isTaskActive, taskNextAction, taskStatusLabel } from './assistantTaskStatus'
import AppIcon from './icons'

type Props = {
  onNavigate: (page: Page) => void
  context?: Record<string, unknown>
}

const FILTERS = [
  { label: '全部', value: 'all' },
  { label: '待处理', value: 'attention' },
  { label: '进行中', value: 'active' },
  { label: '已结束', value: 'closed' },
]

const STATUS_GROUPS: Record<string, string> = {
  attention: 'needs_input,waiting_confirmation,waiting_approval,waiting_handoff',
  active: 'routed',
  closed: 'completed,failed,cancelled',
}

const STATUS_TONE: Record<string, string> = {
  routed: 'blue',
  needs_input: 'gold',
  waiting_confirmation: 'cyan',
  waiting_approval: 'orange',
  waiting_handoff: 'purple',
  completed: 'green',
  failed: 'red',
  cancelled: 'default',
}

export default function AssistantTaskCenter({ onNavigate, context = {} }: Props) {
  const [tasks, setTasks] = useState<AssistantTask[]>([])
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState('')
  const [filter, setFilter] = useState('all')
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState<AssistantTask | null>(null)
  const [cancelling, setCancelling] = useState('')
  const [followUp, setFollowUp] = useState('')
  const [continuing, setContinuing] = useState(false)
  const [page, setPage] = useState(1)
  const [total, setTotal] = useState(0)
  const [summary, setSummary] = useState({ open: 0, attention: 0, total: 0 })
  const pageSize = 15

  const load = useCallback(async (quiet = false) => {
    if (quiet) setRefreshing(true)
    else setLoading(true)
    try {
      const payload = await fetchAssistantTaskPage({
        page,
        pageSize,
        status: STATUS_GROUPS[filter],
        q: query.trim() || undefined,
      })
      setTasks(payload.tasks)
      setTotal(payload.total)
      setSummary(payload.summary)
      setError('')
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setLoading(false)
      setRefreshing(false)
    }
  }, [page, filter, query])

  useEffect(() => { void load() }, [load])

  const visibleTasks = tasks
  const attentionCount = summary.attention
  const openCount = summary.open

  const continueTask = async (task: AssistantTask) => {
    const text = followUp.trim()
    if (!text || continuing) return
    setContinuing(true)
    try {
      const result = await continueAssistantTask(task.id, text, context)
      setTasks(current => current.map(item => item.id === task.id ? result.task : item))
      setSelected(current => current?.id === task.id ? result.task : current)
      setFollowUp('')
      message.success(result.task.status === 'needs_input' ? '已记录补充，继续等待必要资料' : '补充已接收，AI 已继续处理')
      await load(true)
    } catch (err) {
      message.error((err as Error).message)
    } finally {
      setContinuing(false)
    }
  }

  const go = (task: AssistantTask) => {
    setSelected(null)
    onNavigate(task.route)
  }

  const cancelTask = async (task: AssistantTask) => {
    setCancelling(task.id)
    try {
      const updated = await updateAssistantTask(task.id, { status: 'cancelled' })
      setTasks(current => current.map(item => item.id === task.id ? updated : item))
      setSelected(current => current?.id === task.id ? updated : current)
      message.success('已取消 AI 任务')
    } catch (err) {
      message.error((err as Error).message)
    } finally {
      setCancelling('')
    }
  }

  return <>
    <Card
      className="ops-panel wb-ai-task-center"
      size="small"
      title={<span className="wb-ai-task-title"><AppIcon name="assistant" size={16} />AI 任务</span>}
      extra={<div className="wb-ai-task-extra">
        <Tag color={attentionCount ? 'gold' : 'default'}>{attentionCount} 条待处理</Tag>
        <Tag>{openCount} 条未结束</Tag>
        <Button size="small" loading={refreshing} onClick={() => void load(true)}>刷新</Button>
      </div>}
    >
      <p className="wb-note">AI 任务由实际流程事件推进：选品结果生成后待运营确认，运营确认后待主决策审批，审批通过后待上新接手。状态变更写入任务记录与审计。</p>
      <div className="wb-ai-task-tools">
        <Segmented size="small" value={filter} options={FILTERS} onChange={value => { setPage(1); setFilter(String(value)) }} />
        <Input size="small" allowClear value={query} onChange={event => { setPage(1); setQuery(event.target.value) }} placeholder="搜索任务目标或技能" aria-label="搜索 AI 任务" />
      </div>
      {error && <p className="wb-error">{error}</p>}
      {loading ? <Skeleton active paragraph={{ rows: 4 }} /> : visibleTasks.length ? <div className="wb-ai-task-list">
        {visibleTasks.map(task => <button type="button" key={task.id} className="wb-ai-task-row" onClick={() => setSelected(task)}>
          <span className="wb-ai-task-icon"><AppIcon name="assistant" size={16} /></span>
          <span className="wb-ai-task-copy">
            <b>{task.goal}</b>
            <small>{task.skillLabel}{task.status === 'needs_input' && task.requiredInputs.length ? ` · 待补充：${task.requiredInputs.slice(0, 2).join('、')}` : ''}</small>
          </span>
          <span className="wb-ai-task-action">{taskNextAction(task.status)}</span>
          <Tag color={STATUS_TONE[task.status] ?? 'default'}>{taskStatusLabel(task.status)}</Tag>
        </button>)}
      </div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={tasks.length ? '没有匹配的 AI 任务' : '还没有 AI 任务。从 AI 助理首页输入目标开始。'} />}
      {!loading && total > pageSize && <div className="wb-ai-task-pagination">
        <span className="wb-note">共 {total} 条</span>
        <Pagination size="small" current={page} pageSize={pageSize} total={total} showSizeChanger={false} onChange={setPage} />
      </div>}
    </Card>

    <Drawer
      open={Boolean(selected)}
      onClose={() => setSelected(null)}
      width={440}
      title="AI 任务详情"
      className="wb-ai-task-drawer"
    >
      {selected && <>
        <div className="wb-ai-task-detail-head">
          <Tag color={STATUS_TONE[selected.status] ?? 'default'}>{taskStatusLabel(selected.status)}</Tag>
          <small>{selected.id}</small>
        </div>
        <h3>{selected.goal}</h3>
        <p className="wb-note">{selected.skillLabel} · {selected.message}</p>
        <dl className="wb-ai-task-facts">
          <div><dt>创建时间</dt><dd>{new Date(selected.createdAt).toLocaleString('zh-CN', { hour12: false })}</dd></div>
          <div><dt>更新时间</dt><dd>{new Date(selected.updatedAt).toLocaleString('zh-CN', { hour12: false })}</dd></div>
          <div><dt>自动执行</dt><dd>{selected.autoRun ? '是' : '否'}</dd></div>
          <div><dt>关联流程</dt><dd>{selected.workflowId || '尚未关联'}</dd></div>
        </dl>
        {selected.requiredInputs.length > 0 && <div className="wb-ai-task-block">
          <b>{selected.status === 'needs_input' ? '还需要补充' : '所需资料'}</b>
          <ul>{selected.requiredInputs.map(item => <li key={item}>{item}</li>)}</ul>
        </div>}
        {selected.result && <div className="wb-ai-task-block">
          <b>流程结果</b>
          <pre>{JSON.stringify(selected.result, null, 2)}</pre>
        </div>}
        {selected.status === 'needs_input' && <div className="wb-ai-task-followup">
          <b>补充输入</b>
          <Input.TextArea rows={3} value={followUp} onChange={event => setFollowUp(event.target.value)} placeholder="补充缺失的商品资料、SKU、渠道或实际数据" aria-label="补充 AI 任务输入" />
          <Button type="primary" size="small" loading={continuing} disabled={!followUp.trim()} onClick={() => void continueTask(selected)}>提交补充</Button>
        </div>}
        <div className="wb-ai-task-detail-actions">
          <Button type="primary" onClick={() => go(selected)}>{taskNextAction(selected.status)}</Button>
          {isTaskActive(selected.status) && <Popconfirm title="确认取消这个 AI 任务？" description="取消后不会继续执行，已产生的业务结果仍保留。" onConfirm={() => void cancelTask(selected)}>
            <Button danger loading={cancelling === selected.id}>取消任务</Button>
          </Popconfirm>}
        </div>
        <p className="wb-note">任务状态由流程事件和权限边界决定，不提供手动跳过审批或直接标记完成的入口。</p>
      </>}
    </Drawer>
  </>
}
