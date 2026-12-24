import { useCallback, useEffect, useState } from 'react'
import { Button, Card, Drawer, Empty, Input, Modal, Segmented, Skeleton, Tag, message } from 'antd'
import type { AuthUser } from './authApi'
import type { Page } from './appConfig'
import { createCaseComment, fetchCase, fetchCases, fetchMentionableUsers, nudgeCase, type CaseDetail, type CaseSummary, type MentionableUser } from './caseApi'
import { confirmSelection, decideApproval } from './workflowApi'
import AppIcon from './icons'
import './case.css'

type Props = {
  user: AuthUser
  onNavigate: (page: Page) => void
  onOpenWorkflow: (workflowId: string) => void | Promise<void>
  onStartListing: (handoff: Record<string, any>) => Promise<void>
  focusCaseId?: string
  onFocusHandled?: () => void
}

const STEPS = ['选品分析', '运营确认', '主决策审批', '上新准备', '上线复盘']
const ROLE_LABEL: Record<string, string> = { operator: '运营', manager: '主决策', listing: '上新', admin: '管理员' }

function stageIndex(key: string): number {
  if (key === 'operator_confirm') return 1
  if (key === 'manager_selection') return 2
  if (['listing_handoff', 'listing_generate', 'manager_listing', 'manager_handoff', 'listing_publish'].includes(key)) return 3
  if (['manager_review', 'review', 'completed'].includes(key)) return 4
  return 0
}

function stageTone(item: CaseSummary): string {
  if (item.status === 'completed') return 'green'
  if (item.status === 'rejected') return 'red'
  if (item.next_role === 'manager') return 'orange'
  if (item.next_role === 'listing') return 'purple'
  return 'gold'
}

function pct(value: number | null | undefined): string {
  return typeof value === 'number' ? `${(value * 100).toFixed(1)}%` : '—'
}

function diffValue(value: unknown): string {
  if (value === null || value === undefined) return '—'
  if (typeof value === 'string') return value || '—'
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  return JSON.stringify(value)
}

function ApprovalDiff({ approval }: { approval: Record<string, any> }) {
  const diff = approval.diff || {}
  const items = Array.isArray(diff.items) ? diff.items : []
  const kind = diff.kind === 'update' ? '重新生成' : diff.kind === 'review' ? '上线复盘' : diff.kind === 'new' ? '首次生成' : ''
  return <div className="case-approval-diff">
    {kind && <Tag>{kind}</Tag>}
    {items.length ? items.map((item: Record<string, any>, index: number) => <div className="wb-diff-item" key={`${approval.id}-${index}`}>
      <b>{item.field}</b>
      <span><span className="wb-diff-before">{diffValue(item.before)}</span><span className="wb-diff-arrow">→</span><span>{diffValue(item.after)}</span></span>
    </div>) : <p className="wb-note">该审批项没有字段差异，请结合证据和关联工作流判断。</p>}
  </div>
}

function MentionText({ text }: { text: string }) {
  const parts = text.split(/(@[^\s@，。,.!?;:]+)/g).filter(Boolean)
  return <>{parts.map((part, index) => part.startsWith('@') ? <mark className="case-mention" key={index}>{part}</mark> : <span key={index}>{part}</span>)}</>
}

export default function CaseWorkbenchPage({ user, onNavigate, onOpenWorkflow, onStartListing, focusCaseId, onFocusHandled }: Props) {
  const [cases, setCases] = useState<CaseSummary[]>([])
  const [summary, setSummary] = useState({ mine: 0, overdue: 0, open: 0, completed: 0, total: 0 })
  const [scope, setScope] = useState<'mine' | 'all'>(user.role === 'admin' ? 'all' : 'mine')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [selectedId, setSelectedId] = useState('')
  const [detail, setDetail] = useState<CaseDetail | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [actionBusy, setActionBusy] = useState(false)
  const [decisionApproval, setDecisionApproval] = useState<Record<string, any> | null>(null)
  const [decisionKind, setDecisionKind] = useState<'approved' | 'rejected'>('approved')
  const [decisionComment, setDecisionComment] = useState('')
  const [decisionBusy, setDecisionBusy] = useState(false)
  const canDecide = user.permissions.includes('approval:decide')
  const canNudge = user.permissions.includes('task:remind')
  const [mentionable, setMentionable] = useState<MentionableUser[]>([])
  const [commentBody, setCommentBody] = useState('')
  const [commentBusy, setCommentBusy] = useState(false)
  const [nudgeBusy, setNudgeBusy] = useState(false)
  const [lineageOpen, setLineageOpen] = useState(false)

  const load = useCallback(async (quiet = false) => {
    if (!quiet) setLoading(true)
    try {
      const payload = await fetchCases(scope)
      setCases(payload.cases)
      setSummary(payload.summary)
      setError('')
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setLoading(false)
    }
  }, [scope])

  useEffect(() => { void load() }, [load])
  useEffect(() => { fetchMentionableUsers().then(payload => setMentionable(payload.users)).catch(() => setMentionable([])) }, [])

  const openCase = async (caseId: string) => {
    setSelectedId(caseId)
    setDetail(null)
    setDetailLoading(true)
    try { setDetail(await fetchCase(caseId)) }
    catch (err) { message.error((err as Error).message) }
    finally { setDetailLoading(false) }
  }

  useEffect(() => {
    if (!focusCaseId) return
    setScope('all')
    void openCase(focusCaseId)
    onFocusHandled?.()
  }, [focusCaseId])

  const reloadDetail = async () => {
    if (!selectedId) return
    setDetail(await fetchCase(selectedId))
    await load(true)
  }

  const closeDetail = () => { setSelectedId(''); setDetail(null) }

  const openDecision = (approval: Record<string, any>, kind: 'approved' | 'rejected') => {
    setDecisionApproval(approval)
    setDecisionKind(kind)
    setDecisionComment('')
  }

  const submitDecision = async () => {
    if (!decisionApproval || decisionBusy) return
    const comment = decisionComment.trim()
    if (decisionKind === 'rejected' && !comment) { message.warning('驳回必须填写原因'); return }
    if (decisionKind === 'approved' && detail?.policy_status === 'fail' && !comment) { message.warning('策略例外必须填写特批说明'); return }
    setDecisionBusy(true)
    try {
      await decideApproval(decisionApproval.id, decisionKind, comment)
      message.success(decisionKind === 'approved' ? '已批准，案件状态已更新' : '已驳回，原因已记录')
      setDecisionApproval(null)
      setDecisionComment('')
      await reloadDetail()
    } catch (err) { message.error((err as Error).message) }
    finally { setDecisionBusy(false) }
  }

  const submitComment = async () => {
    if (!selectedId || !commentBody.trim() || commentBusy) return
    setCommentBusy(true)
    try {
      await createCaseComment(selectedId, commentBody.trim())
      setCommentBody('')
      message.success('评论已发布，被提及的成员会收到提醒')
      await reloadDetail()
    } catch (err) { message.error((err as Error).message) }
    finally { setCommentBusy(false) }
  }

  const insertMention = (name: string) => {
    setCommentBody(current => `${current}${current && !current.endsWith(' ') ? ' ' : ''}@${name} `)
  }

  const submitNudge = async () => {
    if (!detail || nudgeBusy) return
    setNudgeBusy(true)
    try {
      await nudgeCase(detail.id, { urgent: Boolean(detail.overdue) })
      message.success(detail.overdue ? '已发送紧急催办并升级提醒' : '已催办下一责任岗位')
      await reloadDetail()
    } catch (err) { message.error((err as Error).message) }
    finally { setNudgeBusy(false) }
  }

  const pendingApprovals = detail ? detail.approvals.filter(item => item.status === 'pending') : []

  const runAction = async () => {
    if (!detail || actionBusy) return
    const action = detail.action_type
    if (action === 'confirm_selection') {
      if (!detail.selection_session_id) { message.error('缺少选品会话'); return }
      setActionBusy(true)
      try {
        await confirmSelection(detail.selection_session_id)
        message.success('已确认选品结论，案件进入主决策审批')
        await reloadDetail()
      } catch (err) { message.error((err as Error).message) }
      finally { setActionBusy(false) }
      return
    }
    if (action === 'open_approvals' && canDecide && detail.next_role === 'manager' && pendingApprovals.length) {
      document.getElementById('case-approval-panel')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
      return
    }
    if (action === 'accept_handoff' || action === 'open_listing') {
      if (detail.handoff && onStartListing) {
        closeDetail()
        try { await onStartListing(detail.handoff) }
        catch (err) { message.error((err as Error).message) }
        return
      }
      if (action === 'accept_handoff') { message.error('缺少交接单'); return }
    }
    closeDetail()
    if (action === 'open_approvals') onNavigate('approvals')
    else if (action === 'open_listing') onNavigate('listing')
    else if (action === 'open_review') onNavigate('review')
    else if (action === 'open_workflow') {
      void onOpenWorkflow(detail.listing_workflow_id || detail.review_workflow_id || detail.selection_workflow_id || detail.id)
    }
  }

  return <div className="wb-case-page">
    <div className="case-page-head">
      <div>
        <p className="case-role-context"><b>{ROLE_LABEL[user.role] || user.role}视角</b> · 先看待我处理的案件，再进入证据、审批和交接。</p>
      </div>
      <div className="case-summary-strip">
        <div className="primary"><small>待我处理</small><strong>{summary.mine}</strong></div>
        <div className={summary.overdue ? 'warning' : ''}><small>已超时</small><strong>{summary.overdue}</strong></div>
        <div><small>全组未结</small><strong>{summary.open}</strong></div>
        <div><small>已完成</small><strong>{summary.completed}</strong></div>
      </div>
    </div>

    <Card className="ops-panel case-panel" size="small" title={<span className="case-panel-title"><AppIcon name="workbench" size={16} />案件队列</span>} extra={<Button size="small" onClick={() => void load(true)}>刷新</Button>}>
      <div className="case-toolbar">
        <Segmented size="small" value={scope} options={[{ label: `待我处理 ${summary.mine}`, value: 'mine' }, { label: `全部案件 ${summary.total}`, value: 'all' }]} onChange={value => setScope(value as 'mine' | 'all')} />
        <span className="case-toolbar-note">按超时、处理状态和最近活动排序</span>
      </div>
      {error && <p className="wb-error">{error}</p>}
      {loading ? <Skeleton active paragraph={{ rows: 5 }} /> : cases.length ? <div className="case-table-wrap">
        <table className="case-table">
          <thead><tr><th>案件 / SKU</th><th>当前阶段</th><th>下一步</th><th>关键指标</th><th>证据</th><th>时效</th><th /></tr></thead>
          <tbody>
            {cases.map(item => <tr key={item.id} onClick={() => void openCase(item.id)} tabIndex={0} onKeyDown={event => { if (event.key === 'Enter') void openCase(item.id) }}>
              <td><div className="case-name"><strong>{item.title}</strong><small>{item.id} · {item.channel || '未指定渠道'} · {item.kind} · {item.comment_count} 评论{item.dataset ? ` · 数据集 ${item.dataset.name}` : ''}</small></div></td>
              <td><Tag color={stageTone(item)}>{item.stage}</Tag>{item.overdue && <Tag color="red">超时</Tag>}{item.policy_status === 'fail' && <Tag color="red">策略例外</Tag>}{item.mentions_me > 0 && <Tag color="blue">@我 {item.mentions_me}</Tag>}</td>
              <td><strong>{item.next_action}</strong><small>{item.next_role_label} · {item.pending_approval_count} 个待审批</small></td>
              <td><div className="case-inline-metrics"><span>毛利 <b>{pct(item.key_metrics.gross_margin_rate)}</b></span><span>风险 <b>{item.key_metrics.risk_total ?? '—'}</b></span><span>准备度 <b>{item.key_metrics.readiness_score ?? '—'}</b></span></div></td>
              <td>{item.evidence_count} 条<small>{item.artifact_count} 个产物</small></td>
              <td><span>{item.age_hours}h</span><small>SLA {item.sla_hours}h</small></td>
              <td><Button size="small" type={item.my_action ? 'primary' : 'default'}>打开案件</Button></td>
            </tr>)}
          </tbody>
        </table>
      </div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={scope === 'mine' ? '这个角色暂时没有待处理的案件' : '还没有业务案件。去 AI 助理发起一个任务，或生成样例案件。'} />}
    </Card>

    <Drawer open={Boolean(selectedId)} onClose={closeDetail} width={760} title="案件详情" className="case-detail-drawer">
      {detailLoading || !detail ? <Skeleton active paragraph={{ rows: 8 }} /> : <>
        <div className="case-detail-head">
          <div><span className="case-eyebrow">CASE · {detail.id}</span><h2>{detail.title}</h2><p>{detail.summary || '暂无 AI 摘要'}</p></div>
          <div className="case-detail-tags"><Tag color={stageTone(detail)}>{detail.stage}</Tag>{detail.overdue && <Tag color="red">超时</Tag>}</div>
        </div>
        <div className="case-detail-facts">
          <div><small>当前下一步</small><strong>{detail.next_action}</strong><span>{detail.next_role_label}负责</span></div>
          <div><small>截止时间 / SLA</small><strong>{new Date(detail.due_at).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false })}</strong><span>已等待 {detail.age_hours}h · SLA {detail.sla_hours}h</span></div>
          <div><small>关键业务指标</small><strong>毛利 {pct(detail.key_metrics.gross_margin_rate)} · 风险 {detail.key_metrics.risk_total ?? '—'}</strong><span>准备度 {detail.key_metrics.readiness_score ?? '—'} · 证据 {detail.evidence_count} 条</span></div>
        </div>

        <div className="case-stage-strip">
          {STEPS.map((label, index) => <div key={label} className={`case-stage-step ${index < stageIndex(detail.stage_key) ? 'done' : ''} ${index === stageIndex(detail.stage_key) && detail.status === 'open' ? 'current' : ''}`}><span>{index < stageIndex(detail.stage_key) ? '✓' : index + 1}</span><b>{label}</b></div>)}
        </div>

        <Card size="small" className="case-next-card" title={<span><AppIcon name="assistant" size={15} /> 下一步 · {detail.next_action}</span>}>
          <div className="case-action-row">
            <p>当前责任角色：<b>{detail.next_role_label}</b>。{detail.my_action ? '这是你应该处理的案件。' : '你可以查看案件记录，但不能代替该角色执行操作。'}</p>
            <div className="case-action-buttons">
              {canNudge && detail.status === 'open' && detail.next_role && detail.next_role !== user.role && <Button size="small" loading={nudgeBusy} onClick={() => void submitNudge()}>{detail.overdue ? '超时升级催办' : '催办'}</Button>}
              <Button type="primary" loading={actionBusy} disabled={!detail.my_action && detail.action_type !== 'open_workflow'} onClick={() => void runAction()}>{detail.my_action ? detail.next_action : detail.action_type === 'open_workflow' ? '查看工作流' : `等待${detail.next_role_label}处理`}</Button>
            </div>
          </div>
        </Card>

        {(detail.datasets?.length > 0 || detail.dataset) && <Card size="small" className="case-dataset-card" title={<span><AppIcon name="layers" size={15} /> 数据来源 <Tag color="blue">{detail.dataset_ids?.length || 1} 个数据集</Tag></span>} extra={<Button size="small" onClick={() => { closeDetail(); onNavigate('data') }}>查看数据集</Button>}>
          {(detail.datasets?.length ? detail.datasets : detail.dataset ? [detail.dataset] : []).map((dataset: any) => <div className="case-dataset-info" key={dataset.id}><div><b>{dataset.name}</b><small>{dataset.kind_label || (dataset.kind === 'review' ? '商品评价' : dataset.kind === 'return_reason' ? '退货原因' : '商品主数据')} · v{dataset.version || 1} · {dataset.file_name} · {dataset.valid_count} 条有效数据 / {dataset.row_count} 行</small></div><div><span>质量</span><b>{dataset.quality_score.toFixed(1)}%</b></div></div>)}
          <p className="wb-note">本 Case 只使用已校验数据集生成的标准资料；重导新版本不会改写这个 Case 的原引用。</p>
        </Card>}

        <Card size="small" className={`case-policy-card ${detail.policy_status === 'fail' ? 'policy-exception' : ''}`} title={<span>策略检查 <Tag color={detail.policy_status === 'pass' ? 'green' : detail.policy_status === 'fail' ? 'red' : 'default'}>{detail.policy_status === 'pass' ? '通过' : detail.policy_status === 'fail' ? '例外 · 需特批' : '待补数据'}</Tag></span>}>
          <p className="wb-note">按当前组织策略实时检查；策略例外不会自动放行，主决策批准时必须填写特批说明。</p>
          {detail.policy_checks.map(check => <div className="case-policy-row" key={check.key}>
            <span><b>{check.label}</b><small>当前 {check.actual === null ? '未提供' : check.key === 'gross_margin' ? `${(Number(check.actual) * 100).toFixed(1)}%` : check.actual}{check.key === 'gross_margin' && detail.lineage?.gross_margin_rate?.sources?.length ? <button type="button" className="case-lineage-link" onClick={() => setLineageOpen(true)}>追溯原始行</button> : null}</small></span>
            <span>要求 <b>{check.expected}</b></span>
            <Tag color={check.passed === true ? 'green' : check.passed === false ? 'red' : 'default'}>{check.passed === true ? '通过' : check.passed === false ? '不通过' : '缺数据'}</Tag>
          </div>)}
        </Card>

        <Card size="small" title={<span>讨论<span className="case-count">{detail.comments.length}</span></span>} className="case-comments-card">
          {detail.comments.length ? <div className="case-comments">{detail.comments.map(comment => <div className="case-comment" key={comment.id}>
            <div className="case-comment-head"><b>{comment.author_name}</b><Tag>{ROLE_LABEL[comment.author_role] || comment.author_role}</Tag><small>{new Date(comment.created_at).toLocaleString('zh-CN', { hour12: false })}</small></div>
            <p><MentionText text={comment.body} /></p>
          </div>)}</div> : <p className="wb-note">还没有讨论。补充事实、风险或下一步建议，或 @ 成员一起确认。</p>}
          <div className="case-comment-compose">
            <div className="case-mention-row"><span>提及成员</span>{mentionable.filter(member => member.id !== user.id).map(member => <button type="button" key={member.id} className="case-mention-pick" onClick={() => insertMention(member.name)}>@{member.name}</button>)}</div>
            <Input.TextArea id="case-comment-input" value={commentBody} onChange={event => setCommentBody(event.target.value)} rows={3} maxLength={2000} placeholder="写下你的判断，或 @成员 请对方确认…" />
            <div className="case-comment-actions"><small>输入 @ 可提及成员；被提及者会在通知中心收到提醒</small><Button type="primary" size="small" loading={commentBusy} disabled={!commentBody.trim()} onClick={() => void submitComment()}>发表评论</Button></div>
          </div>
        </Card>

        {detail.reminders.length > 0 && <Card size="small" title={<span>催办与提醒<span className="case-count">{detail.reminders.length}</span></span>}>
          {detail.reminders.slice(0, 8).map(item => <div className="case-reminder-row" key={item.id}>
            <Tag color={item.level === 'urgent' ? 'red' : item.level === 'attention' ? 'orange' : 'blue'}>{item.source === 'case_mention' ? '提及' : item.source === 'case_nudge' ? '催办' : '提醒'}</Tag>
            <div><b>{item.message}</b><small>{item.created_by} · {ROLE_LABEL[item.target_role] || item.target_role} · {item.status === 'open' ? '待处理' : '已确认'} · {new Date(item.created_at).toLocaleString('zh-CN', { hour12: false })}</small></div>
          </div>)}
        </Card>}

        {detail.next_role === 'manager' && pendingApprovals.length > 0 && <Card id="case-approval-panel" size="small" className="case-approval-panel" title={<span>待主决策审批 <Tag color="orange">{pendingApprovals.length}</Tag></span>}>
          <p className="wb-note">审批只针对下方列出的变更；驳回必须写明原因，批准和驳回都会写入审批记录与审计日志。</p>
          {pendingApprovals.map(approval => <div className="case-approval-item" key={approval.id}>
            <div className="case-approval-head">
              <div><b>{approval.title}</b><small>{approval.requested_by || '系统'} 发起 · {approval.created_at ? new Date(approval.created_at).toLocaleString('zh-CN', { hour12: false }) : '—'}</small></div>
              <Tag color="orange">待审批</Tag>
            </div>
            <ApprovalDiff approval={approval} />
            <div className="case-approval-actions">
              {canDecide ? <>
                <Button size="small" type="primary" onClick={() => openDecision(approval, 'approved')}>批准</Button>
                <Button size="small" danger onClick={() => openDecision(approval, 'rejected')}>驳回</Button>
              </> : <span className="wb-note">等待主决策处理</span>}
            </div>
          </div>)}
        </Card>}

        <div className="case-detail-grid">
          <Card size="small" title="审批记录"><span className="case-count">{detail.approvals.length}</span>
            {detail.approvals.length ? detail.approvals.slice(0, 6).map(item => <div className="case-list-row" key={item.id}><span><b>{item.title}</b><small>{item.requested_by} 发起{item.decided_by ? ` · ${item.decided_by} 处理` : ''}</small>{item.comment && <small className="case-approval-comment">意见：{item.comment}</small>}</span><Tag color={item.status === 'approved' ? 'green' : item.status === 'rejected' ? 'red' : 'orange'}>{item.status === 'pending' ? '待审批' : item.status === 'approved' ? '已批准' : '已驳回'}</Tag></div>) : <p className="wb-note">还没有审批记录。</p>}
          </Card>
          <Card size="small" title="交接记录"><span className="case-count">{detail.handoffs.length}</span>
            {detail.handoffs.length ? detail.handoffs.map(item => <div className="case-list-row" key={item.id}><span><b>{item.to_role === 'listing' ? '上新交接' : item.to_role}</b><small>{item.status} · {item.assignee || '未分配'}</small></span><Tag color={item.status === 'completed' ? 'green' : 'purple'}>{item.status}</Tag></div>) : <p className="wb-note">还没有交接待办。</p>}
          </Card>
        </div>

        <Card size="small" title="证据与产物"><span className="case-count">{detail.evidence_count} 证据 / {detail.artifact_count} 产物</span>
          {detail.evidence.length ? detail.evidence.slice(0, 8).map(item => <div className="case-evidence-row" key={item.id}><AppIcon name="clip" size={14} /><span><b>{item.snippet || item.source_id || item.source_type}</b><small>{item.source_type} · {item.location || '来源已记录'}</small></span></div>) : <p className="wb-note">还没有证据条目。</p>}
        </Card>

        <Card size="small" title="关联工作流">
          <div className="case-workflows">{detail.workflows.map(item => <Button size="small" key={item.id} onClick={() => { closeDetail(); void onOpenWorkflow(item.id) }}>{item.type === 'selection' ? '选品报告' : item.type === 'listing' ? '上新方案' : item.type === 'post_launch_review' ? '上线复盘' : item.title}<small>{item.status}</small></Button>)}</div>
        </Card>

        <Card size="small" title="活动时间线">
          <div className="case-timeline">{detail.timeline.slice(0, 16).map((item, index) => <div className="case-timeline-row" key={`${item.at}-${index}`}><span className="case-timeline-dot" /><div><b>{item.title}</b><small>{item.by || '系统'} · {new Date(item.at).toLocaleString('zh-CN', { hour12: false })}</small></div></div>)}</div>
        </Card>
      </>}
    </Drawer>

    <Modal open={Boolean(decisionApproval)} onCancel={() => { if (!decisionBusy) setDecisionApproval(null) }} title={decisionKind === 'approved' ? '批准审批项' : '驳回审批项'} footer={<>
      <Button onClick={() => setDecisionApproval(null)} disabled={decisionBusy}>取消</Button>
      <Button type="primary" danger={decisionKind === 'rejected'} loading={decisionBusy} onClick={() => void submitDecision()}>{decisionKind === 'approved' ? '确认批准' : '确认驳回'}</Button>
    </>}>
      <div className="case-decision-modal">
        <p><b>{decisionApproval?.title}</b></p>
        <p className="wb-note">审批对象：{detail?.title}。{decisionKind === 'approved' ? detail?.policy_status === 'fail' ? '该选品未通过组织风险策略，批准属于策略例外，必须写明特批理由。' : '批准后流程会按既有规则继续推进。' : '驳回后流程会停止并回到可修改岗位，原因会保留在审批记录中。'}</p>
        {decisionApproval && <ApprovalDiff approval={decisionApproval} />}
        <label htmlFor="case-decision-comment" className="case-decision-label">审批意见 {decisionKind === 'rejected' ? '（驳回必填）' : decisionKind === 'approved' && detail?.policy_status === 'fail' ? '（策略例外，特批说明必填）' : '（可选）'}</label>
        <Input.TextArea id="case-decision-comment" value={decisionComment} onChange={event => setDecisionComment(event.target.value)} rows={4} maxLength={2000} showCount placeholder={decisionKind === 'rejected' ? '请写明需要补充或修改的内容…' : decisionKind === 'approved' && detail?.policy_status === 'fail' ? '请写明为什么接受这次策略例外…' : '可以补充审批意见（可选）…'} />
        {decisionKind === 'rejected' && !decisionComment.trim() && <p className="wb-note">驳回必须填写原因，否则无法提交。</p>}
        {decisionKind === 'approved' && detail?.policy_status === 'fail' && !decisionComment.trim() && <p className="wb-note">策略例外必须填写特批说明，否则无法提交。</p>}
      </div>
    </Modal>

    <Modal open={lineageOpen} onCancel={() => setLineageOpen(false)} title="指标血缘 · 预估毛利率" width={780} footer={<Button onClick={() => setLineageOpen(false)}>关闭</Button>}>
      {detail?.lineage?.gross_margin_rate ? <div className="case-lineage-modal">
        <p className="wb-note">公式：{detail.lineage.gross_margin_rate.formula}。来源为导入时通过校验的原始行；当前 Case 保留启动时的数据集版本。</p>
        <div className="data-preview-wrap"><table className="data-preview-table"><thead><tr><th>数据集 / 版本</th><th>原始行</th><th>SKU</th><th>实际售价</th><th>成本价</th><th>计算毛利率</th></tr></thead><tbody>{detail.lineage.gross_margin_rate.sources.slice(0, 30).map(source => <tr key={`${source.dataset_id}-${source.row}`}><td>{source.dataset_name} · v{source.dataset_version}</td><td>{source.row}</td><td>{source.sku}</td><td>¥{source.price}</td><td>¥{source.cost}</td><td><b>{(source.computed * 100).toFixed(1)}%</b></td></tr>)}</tbody></table></div>
        {detail.lineage.gross_margin_rate.sources.length > 30 && <p className="wb-note">仅展示前 30 条。</p>}
      </div> : <p className="wb-note">当前 Case 没有可追溯的数据集价格/成本行。</p>}
    </Modal>
  </div>
}
