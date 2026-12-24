import { useCallback, useEffect, useMemo, useState } from 'react'
import { Button, Card, Drawer, Empty, Input, Popconfirm, Segmented, Skeleton, Tag, message } from 'antd'
import type { Page } from './appConfig'
import { fetchAssistantTasks, updateAssistantTask, type AssistantTask } from './assistantApi'
import { isTaskActive, taskNeedsAttention, taskNextAction, taskStatusLabel } from './assistantTaskStatus'
import AppIcon from './icons'

type Props = {
  onNavigate: (page: Page) => void
}

const FILTERS = [
  { label: '全部', value: 'all' },
  { label: '待处理', value: 'attention' },
  { label: '进行中', value: 'active' },
  { label: '已结束', value: 'closed' },
]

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

export default function AssistantTaskCenter({ onNavigate }: Props) {
  const [tasks, setTasks] = useState<AssistantTask[]>([])
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState('')
  const [filter, setFilter] = useState('all')
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState<AssistantTask | null>(null)
  const [cancelling, setCancelling] = useState('')

  const load = useCallback(async (quiet = false) => {
    if (quiet) setRefreshing(true)
    else setLoading(true)
    try {
      setTasks(await fetchAssistantTasks(50))
      setError('')
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setLoading(false)
      setRefreshing(false)
    }
  }, [])

  useEffect(() => { void load() }, [load])

  const visibleTasks = useMemo(() => {
    const needle = query.trim().toLowerCase()
    return tasks.filter(task => {
      const matchesFilter = filter === 'all'
        || (filter === 'attention' && taskNeedsAttention(task.status))
        || (filter === 'active' && isTaskActive(task.status) && !taskNeedsAttention(task.status))
        || (filter === 'closed' && !isTaskActive(task.status))
      const matchesQuery = !needle || `${task.goal} ${task.title} ${task.skillLabel}`.toLowerCase().includes(needle)
      return matchesFilter && matchesQuery
    })
  }, [tasks, filter, query])

  const attentionCount = tasks.filter(task => taskNeedsAttention(task.status)).length
  const openCount = tasks.filter(task => isTaskActive(task.status)).length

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
        <Segmented size="small" value={filter} options={FILTERS} onChange={value => setFilter(String(value))} />
        <Input size="small" allowClear value={query} onChange={event => setQuery(event.target.value)} placeholder="搜索任务目标或技能" aria-label="搜索 AI 任务" />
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
