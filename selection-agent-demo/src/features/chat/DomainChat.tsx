import { lazy, Suspense, useEffect, useRef } from 'react'
import { Button, Input, Tag } from 'antd'
import type { AuthUser } from '../../authApi'
import type { Page } from '../../appConfig'
import AppIcon from '../../icons'

const ChatMarkdown = lazy(() => import('../../ChatMarkdown'))

export type OpsAction = { type: string; label: string; description?: string; auto?: boolean; instruction?: string }
export type OpsToolEvent = { name: string; ok?: boolean; summary?: string | null }
export type OpsMessage = { role: 'user' | 'agent'; text: string; actions?: OpsAction[]; tools?: OpsToolEvent[] }

const TOOL_LABELS: Record<string, string> = {
  get_selection_facts: '读取选品事实',
  search_knowledge: '检索知识库',
  propose_ui_action: '生成动作',
}

type DomainChatProps = {
  page: Page
  agentTitle: string
  contextTag: string
  emptyHint: string
  placeholder: string
  examplePrompts: string[]
  activePackName: string
  userRole: AuthUser['role']
  hasSelectionResult: boolean
  hasListingResult: boolean
  selectionLoading: boolean
  listingLoading: boolean
  listingProgress: string
  listingWorkflowId: string | null
  workflowControlBusy: boolean
  listingPaused: boolean
  opsChat: OpsMessage[]
  opsChatLoading: boolean
  opsQuestion: string
  opsActionBusy: string
  backendReady: boolean
  llmMode: string | null
  onOpsQuestionChange: (value: string) => void
  onSend: () => void
  onAskExample: (prompt: string) => void
  onRetryLastMessage: () => void
  onCopyText: (text: string) => void
  onAction: (action: OpsAction) => void
  onRunSelection: () => void
  onRunListing: () => void
  onListingControl: (action: 'pause' | 'resume' | 'takeover') => void
  onOpenPage: (page: Page) => void
  onGoHome: () => void
  onPickUpload: () => void
  onPickFeedback: () => void
}

export default function DomainChat({
  page,
  agentTitle,
  contextTag,
  emptyHint,
  placeholder,
  examplePrompts,
  activePackName,
  userRole,
  hasSelectionResult,
  hasListingResult,
  selectionLoading,
  listingLoading,
  listingProgress,
  listingWorkflowId,
  workflowControlBusy,
  listingPaused,
  opsChat,
  opsChatLoading,
  opsQuestion,
  opsActionBusy,
  backendReady,
  llmMode,
  onOpsQuestionChange,
  onSend,
  onAskExample,
  onRetryLastMessage,
  onCopyText,
  onAction,
  onRunSelection,
  onRunListing,
  onListingControl,
  onOpenPage,
  onGoHome,
  onPickUpload,
  onPickFeedback,
}: DomainChatProps) {
  const chatHistoryRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const history = chatHistoryRef.current
    if (history) history.scrollTop = history.scrollHeight
  }, [opsChat, opsChatLoading])

  return (
    <section className="ops-ask-panel ops-domain-chat wb-chat">
      <div className="ops-ask-head"><div><b>{agentTitle}</b><span>{page === 'selection' && hasSelectionResult ? '已接入当前选品结果、材料和任务；回答会引用指标、风险和证据。' : page === 'listing' && hasListingResult ? '已接入当前上新方案和选品结论；可以继续追问缺口或下一步。' : '回答基于你提供的问题和资料；缺少数据时 Agent 会先追问。'}</span></div><div className="wb-chat-head-actions"><Tag>{contextTag}</Tag>{page === 'selection' && userRole !== 'operator' && <Button size="small" loading={selectionLoading} onClick={() => void onRunSelection()}>{hasSelectionResult ? '重新运行选品分析' : '运行选品分析'}</Button>}{page === 'listing' && <Button size="small" loading={listingLoading} onClick={() => void onRunListing()}>{hasListingResult ? '重新生成上新方案' : '生成上新方案'}</Button>}{page === 'listing' && listingLoading && <Tag>{listingProgress || '编排中'}</Tag>}{page === 'listing' && listingLoading && listingWorkflowId && <><Button size="small" loading={workflowControlBusy} onClick={() => void onListingControl(listingPaused ? 'resume' : 'pause')}>{listingPaused ? '恢复' : '暂停'}</Button><Button size="small" danger onClick={() => void onListingControl('takeover')}>人工接管</Button></>}</div></div>
      {opsChat.length ? (
        <div className="ops-chat-history" ref={chatHistoryRef} role="log" aria-live="polite" aria-relevant="additions">
          {opsChat.map((item, index) => <div key={index} className={`ops-chat-message ${item.role}`}>
            {item.role === 'agent' && <b>{agentTitle}</b>}
            {item.role === 'agent' && item.tools?.length ? <div className="ops-chat-tools"><span>工具调用</span>{item.tools.map((tool, toolIndex) => <Tag key={`${tool.name}-${toolIndex}`} color={tool.ok === false ? 'orange' : 'green'} title={tool.summary || tool.name}>{TOOL_LABELS[tool.name] || tool.name}{tool.ok === false ? ' 失败' : ''}</Tag>)}</div> : null}
            {item.role === 'agent' ? <Suspense fallback={<p className="wb-chat-markdown-fallback">{item.text}</p>}><ChatMarkdown text={item.text} /></Suspense> : <p>{item.text}</p>}
            {item.role === 'agent' && item.actions?.length ? <div className="ops-chat-actions">{item.actions.map(action => <Button key={action.type} size="small" title={action.description} loading={opsActionBusy === action.type} disabled={Boolean(opsActionBusy) && opsActionBusy !== action.type} onClick={() => void onAction(action)}>{action.label}</Button>)}</div> : null}
            {item.role === 'agent' && <div className="wb-chat-message-actions"><Button size="small" type="text" onClick={() => onCopyText(item.text)}><AppIcon name="copy" size={14} /><span>复制</span></Button>{index === opsChat.length - 1 && /^暂时无法完成真实模型分析/.test(item.text) && <Button size="small" type="text" onClick={onRetryLastMessage}>重试</Button>}</div>}
          </div>)}
          {opsChatLoading && <div className="ops-chat-message agent wb-chat-typing" role="status" aria-live="polite"><b>{agentTitle}</b><span className="wb-typing-dots" aria-label="正在思考"><i /><i /><i /></span></div>}
        </div>
      ) : (page === 'selection' && userRole === 'operator') ? (
        <div className="wb-chat-empty wb-chat-empty-compact">
          <div className="wb-chat-compact-copy">
            <span className="wb-hero-eyebrow">选品分析 Agent</span>
            <h3>资料交给 Agent，结论、风险和缺口一起整理。</h3>
            <p>在“运营任务进度”里上传资料或运行分析；这里可以继续追问 SKU、风险、参数和数据缺口。</p>
          </div>
          <div className="wb-hero-chips"><span className="wb-hero-chip">证据链</span><span className="wb-hero-chip">人工审批</span><span className="wb-hero-chip">成本可见</span><span className="wb-hero-chip">步骤回放</span></div>
        </div>
      ) : (page === 'selection' || page === 'listing') ? (
        <div className="wb-chat-empty">
          <div className="wb-hero">
            <span className="wb-hero-eyebrow">AI OPERATIONS WORKBENCH · {activePackName}</span>
            <h2>{page === 'listing' ? '把上新准备度，变成一份可审批的方案。' : '把零散资料，变成一份可审批的选品结论。'}</h2>
            <p>{page === 'listing' ? '清单、内容、合规、任务和成本一次串联；先看证据，再让人拍板。' : '从竞品卡、评论、价格、报价到财务与风险，Agent 负责分析，人负责决策。'}</p>
            <div className="wb-hero-actions">
              {page === 'selection' ? <>
                <Button type="primary" loading={selectionLoading} onClick={() => void onRunSelection()}>运行选品分析</Button>
                <Button className="wb-hero-ghost" onClick={() => onOpenPage('market')}>上传平台 CSV 对比</Button>
                <Button className="wb-hero-ghost" onClick={() => onOpenPage('workspace')}>我的任务</Button>
              </> : <>
                <Button type="primary" loading={listingLoading} onClick={() => void onRunListing()}>生成上新方案</Button>
                <Button className="wb-hero-ghost" onClick={() => userRole === 'listing' ? onGoHome() : onOpenPage('selection')}>{userRole === 'listing' ? '返回工作台' : '回到选品分析'}</Button>
                <Button className="wb-hero-ghost" onClick={() => userRole === 'listing' ? onOpenPage('workspace') : onOpenPage('market')}>{userRole === 'listing' ? '我的任务' : '市场对比'}</Button>
              </>}
            </div>
            <div className="wb-hero-chips"><span className="wb-hero-chip">证据链</span><span className="wb-hero-chip">人工审批</span><span className="wb-hero-chip">成本可见</span><span className="wb-hero-chip">步骤回放</span></div>
          </div>
        </div>
      ) : (
        <div className="ops-chat-history"><div className="ops-chat-message agent"><b>{agentTitle}</b><p>{emptyHint}</p></div></div>
      )}
      <div className="ops-prompt-row wb-composer">
        {page === 'selection' && <Button type="text" title="上传资料" aria-label="上传资料" onClick={onPickUpload}><AppIcon name="plus" size={17} /></Button>}
        {page === 'listing' && <Button type="text" title="上传资料" aria-label="上传资料" onClick={onPickUpload}><AppIcon name="plus" size={17} /></Button>}
        {page === 'voice' && <Button type="text" title="导入客服 CSV" aria-label="导入客服 CSV" onClick={onPickFeedback}><AppIcon name="plus" size={17} /></Button>}
        <Input.TextArea autoSize={{ minRows: 1, maxRows: 5 }} maxLength={4000} value={opsQuestion} onChange={event => onOpsQuestionChange(event.target.value)} onPressEnter={event => { if (!event.shiftKey) { event.preventDefault(); void onSend() } }} placeholder={placeholder} aria-label="向运营 Agent 提问" />
        <Tag className="wb-mode-tag">对话模式</Tag>
        <Button type="primary" disabled={opsChatLoading} onClick={() => void onSend()}><AppIcon name="send" size={16} /><span>发送</span></Button>
      </div>
      <div className="ops-example-prompts"><span>试试：</span>{examplePrompts.map(prompt => <button key={prompt} disabled={opsChatLoading} onClick={() => void onAskExample(prompt)}>{prompt}</button>)}</div>
      <div className="wb-statusline"><span><i className={`wb-status-dot ${backendReady ? '' : 'off'}`} />{backendReady ? '本机服务已连接' : '本机服务未连接'}</span><span>{llmMode ? `模型 ${llmMode}` : '模型待检测'}</span><span>{opsChat.length} 条消息</span></div>
    </section>
  )
}
