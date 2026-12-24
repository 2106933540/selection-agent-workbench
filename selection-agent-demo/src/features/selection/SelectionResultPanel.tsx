import { lazy, Suspense, type ReactNode } from 'react'
import { Button, Card, Empty, Skeleton, Tag } from 'antd'
import type { AuthUser } from '../../authApi'
import type { SelectionTraceEvent } from '../../selectionApi'
import { numText, pctText, riskColor, usageText } from './format'

const SelectionCharts = lazy(() => import('../../charts'))

export type SelectionResult = { sessionId: string; status: string; finalAnswer: string; report: Record<string, any>; usage?: Record<string, any>; trace: SelectionTraceEvent[]; inputLabel: string; packId?: string; createdAt: number }

type SelectionResultPanelProps = {
  selectionResult: SelectionResult | null
  selectionLoading: boolean
  selectionProgress: string
  selectionError: string | null
  selectionConfirmed: boolean
  role: AuthUser['role']
  packName: (id?: string) => string
  onRun: () => void
  onConfirm: () => void
  onOpenWorkflow: (workflowId: string) => void
  onAddSelectionTodos: () => void
  footer?: ReactNode
}

export default function SelectionResultPanel({
  selectionResult,
  selectionLoading,
  selectionProgress,
  selectionError,
  selectionConfirmed,
  role,
  packName,
  onRun,
  onConfirm,
  onOpenWorkflow,
  onAddSelectionTodos,
  footer,
}: SelectionResultPanelProps) {
  const report = selectionResult?.report ?? {}
  const metrics = report.metrics ?? {}
  const conclusions = Array.isArray(report.conclusions) ? report.conclusions as Record<string, any>[] : []
  const findings = Array.isArray(report.findings) ? report.findings as Record<string, any>[] : []
  const todos = Array.isArray(report.todos) ? report.todos as Record<string, any>[] : []
  const dataGaps = Array.isArray(report.data_gaps) ? report.data_gaps as unknown[] : []
  const supplements = Array.isArray(report.supplement_checklist) ? report.supplement_checklist as unknown[] : []
  const channelFit = Array.isArray(report.channel_fit) ? report.channel_fit as Record<string, any>[] : []
  const sessionId = selectionResult?.sessionId ?? ''
  return (
    <div className="wb-page-stack">
      <Card className="ops-panel" size="small" title="选品分析结果" extra={<Tag>{selectionResult ? selectionResult.status : '未运行'}</Tag>}>
        <div className="wb-result-actions">
          <Button size="small" type={selectionResult ? 'default' : 'primary'} loading={selectionLoading} onClick={() => void onRun()}>{selectionResult ? '重新运行选品分析' : '运行选品分析'}</Button>
          {selectionResult && role === 'operator' && !selectionConfirmed && <Button size="small" type="primary" onClick={() => void onConfirm()}>确认选品结论</Button>}
          {selectionResult && role === 'operator' && selectionConfirmed && <Tag color="green">已确认，等待主决策审批</Tag>}
          {selectionResult && <span className="wb-note">输入：{selectionResult.inputLabel}{report.generated_at ? ` · ${String(report.generated_at)}` : ''}</span>}
          {selectionLoading && <span className="wb-note">运行中{selectionProgress ? `：${selectionProgress}` : '…'}</span>}
          {selectionError && <span className="wb-error">{selectionError}</span>}
        </div>
        {selectionResult ? <>
          <div className="wb-metric-grid">
            <div><small>SKU</small><strong>{metrics.sku_count ?? '—'}</strong></div>
            <div><small>建议主推</small><strong>{metrics.recommend_count ?? '—'}</strong></div>
            <div><small>谨慎试销</small><strong>{metrics.trial_count ?? '—'}</strong></div>
            <div><small>暂缓/放弃</small><strong>{metrics.reject_count ?? '—'}</strong></div>
            <div><small>风险</small><strong>{metrics.risk_total ?? '—'}</strong></div>
            <div><small>数据缺口</small><strong>{metrics.data_gap_count ?? '—'}</strong></div>
            <div><small>待办</small><strong>{metrics.todo_count ?? '—'}</strong></div>
          </div>
          <Suspense fallback={<div className="wb-chart-grid"><div className="wb-chart-panel"><Skeleton active paragraph={{ rows: 5 }} /></div><div className="wb-chart-panel"><Skeleton active paragraph={{ rows: 5 }} /></div><div className="wb-chart-panel"><Skeleton active paragraph={{ rows: 5 }} /></div></div>}><SelectionCharts conclusions={conclusions} findings={findings} /></Suspense>
          {sessionId && <div className="wb-report-links"><a href={`/api/sessions/${encodeURIComponent(sessionId)}/report.md`} target="_blank" rel="noreferrer">下载 Markdown 报告</a><a href={`/api/sessions/${encodeURIComponent(sessionId)}/report.pdf`} target="_blank" rel="noreferrer">下载 PDF</a><Button size="small" onClick={() => void onOpenWorkflow(`selection_${sessionId}`)}>查看工作流</Button><span className="wb-note">会话 {sessionId}</span></div>}
          {selectionResult.finalAnswer && <details className="wb-details"><summary>查看 Agent 最终答复</summary><p className="wb-answer">{selectionResult.finalAnswer}</p></details>}
          <p className="wb-note">数值由选品 Agent 的确定性 Skill 生成；模型负责规划和表达。行业包：{packName(selectionResult.packId)}。用量：{usageText(selectionResult.usage)}</p>
        </> : <p className="wb-note">首次运行会使用当前上传资料；没有上传资料时使用后端内置的 6 份合成样例。结果会写入本机运行记录。</p>}
      </Card>
      {selectionResult && <>
        <Card className="ops-panel" size="small" title="选品结论" extra={<Tag>{conclusions.length} 个 SKU</Tag>}>
          {conclusions.length ? <div className="wb-table-wrap"><table className="wb-table">
            <thead><tr><th>SKU</th><th>商品</th><th>结论</th><th>风险</th><th>毛利率</th><th>库存天数</th><th>理由</th></tr></thead>
            <tbody>{conclusions.map((row, index) => <tr key={`${String(row.sku ?? index)}`}>
              <td>{String(row.sku ?? '—')}</td><td>{String(row.product_name ?? '—')}</td><td><Tag color={row.verdict === 'recommend' ? 'green' : row.verdict === 'trial' ? 'gold' : 'red'}>{String(row.verdict_label ?? row.verdict ?? '—')}</Tag></td><td><Tag color={riskColor(row.risk_level)}>{String(row.risk_level ?? '—')}</Tag></td><td>{pctText(row.gross_margin_rate)}</td><td>{numText(row.inventory_days, 1)}</td><td>{String(row.reason ?? '')}</td>
            </tr>)}</tbody>
          </table></div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无选品结论" />}
          {channelFit.length > 0 && <div className="wb-result-subsection"><b>渠道适配</b>{channelFit.map((row, index) => <div className="ops-run" key={`${String(row.channel ?? index)}`}><Tag>{String(row.label ?? row.channel ?? '—')}</Tag><span>{String(row.status ?? '')} · {String(row.price_fit ?? '')}</span><small>{String(row.basis ?? '')}</small></div>)}</div>}
        </Card>
        <Card className="ops-panel" size="small" title="风险与数据缺口" extra={<Tag>{findings.length} 条风险 · {dataGaps.length} 项缺口</Tag>}>
          {findings.length ? <div>{findings.map((finding, index) => <div className="ops-run" key={`${String(finding.rule_id ?? 'risk')}-${index}`}><Tag color={riskColor(finding.level)}>{String(finding.level ?? '—')}</Tag><span>{String(finding.rule_name ?? '风险')} · {String(finding.evidence ?? '')}</span><small>{String(finding.owner ?? '')}{finding.priority ? ` · ${String(finding.priority)}` : ''}</small></div>)}</div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无风险发现" />}
          {dataGaps.length > 0 && <div className="wb-result-subsection"><b>数据缺口</b><ul className="wb-list">{dataGaps.slice(0, 12).map((gap, index) => <li key={index}>{String(gap)}</li>)}</ul>{dataGaps.length > 12 && <span className="wb-note">仅显示前 12 项，共 {dataGaps.length} 项</span>}</div>}
          {supplements.length > 0 && <div className="wb-result-subsection"><b>待补充清单</b><ul className="wb-list">{supplements.slice(0, 8).map((item, index) => <li key={index}>{String(item)}</li>)}</ul></div>}
        </Card>
        <Card className="ops-panel" size="small" title="选品待办" extra={<><Tag>{todos.length} 条</Tag><Button size="small" onClick={onAddSelectionTodos}>把 P0/P1 待办加入任务</Button></>}>
          {todos.length ? <div>{todos.slice(0, 12).map((todo, index) => <div className="ops-run" key={`${String(todo.source_rule ?? 'todo')}-${index}`}><Tag>{String(todo.priority ?? 'P1')}</Tag><span>{String(todo.title ?? '')}</span><small>{String(todo.owner ?? '')} · {String(todo.due ?? '')}</small></div>)}</div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无选品待办" />}
        </Card>
      </>}
      {footer}
    </div>
  )
}
