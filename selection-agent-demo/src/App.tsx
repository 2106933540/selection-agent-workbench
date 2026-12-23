import { lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react'
import { Button, Card, Empty, Input, Modal, Popover, Segmented, Select, Skeleton, Tag, message } from 'antd'
import { runSelectionAnalysis, type SelectionTraceEvent } from './selectionApi'
import { runListingWorkflowStream, type ListingWorkflowResult } from './listingApi'
import { fetchCompetitorSnapshots, fetchIntegrationStatus, publishWorkflow, syncCompetitorSnapshots, syncCustomerFeedback, type IntegrationStatus } from './integrationApi'
import { runMarketComparison, type MarketComparisonResult } from './marketApi'
import { fetchIndustryPacks, type IndustryPack } from './industryApi'
import type { AuthUser } from './authApi'
const SelectionCharts = lazy(() => import('./charts'))
const ChatMarkdown = lazy(() => import('./ChatMarkdown'))
import ThemeSwatches from './ThemeSwatches'
import AppIcon, { type IconName } from './icons'
import { acceptHandoff, ackReminder, createReminder, fetchHandoffs, fetchManagementOverview, fetchMyReminders, fetchTeam, reassignHandoff, runEscalation, sendManagementChat, setHandoffPriority, type Handoff, type ManagementOverview, type Reminder, type TeamMember } from './managementApi'
import { confirmSelection, controlWorkflow, decideApproval, decideApprovalBatch, fetchApprovals, fetchWorkflow, fetchWorkflows, importSelectionWorkflow, runPostLaunchReview, type ApprovalItem, type ReviewResult, type WorkflowRecord, type WorkflowSummary } from './workflowApi'

type Domain = 'selection' | 'listing' | 'voice' | 'general'
type Page = Domain | 'home' | 'management' | 'workspace' | 'market' | 'approvals' | 'review' | 'more'
type ManagementView = 'overview' | 'approvals' | 'handoffs' | 'workflows'
type Tab = 'chat' | 'result' | 'evidence' | 'collab' | 'run'
type OpsAction = { type: string; label: string; description?: string; auto?: boolean; instruction?: string }
type OpsMessage = { role: 'user' | 'agent'; text: string; actions?: OpsAction[] }
type OpsThread = { id: string; domain: Domain | null; title: string; messages: OpsMessage[]; updatedAt: number }
type Task = { id: string; title: string; source: string; sku: string; product_id?: string; source_ids?: string[]; status: '待处理' | '已完成' }
type MaterialItem = { id?: string; product_id?: string; name: string; source: string; state: '已识别' | '待确认' | '缺失'; detail: string }
type Feedback = { id: string; kind: '商品评价' | '退货原因' | '咨询记录'; text: string }
type AgentRun = { id: string; agent: string; status: string; summary: string; created_at: string }
type CsvDraft = { fileName: string; headers: string[]; rows: string[][]; textColumn: number; idColumn: number }
type MarketCsvDraft = { fileName: string; headers: string[]; rows: string[][] }
type SelectionResult = { sessionId: string; status: string; finalAnswer: string; report: Record<string, any>; usage?: Record<string, any>; trace: SelectionTraceEvent[]; inputLabel: string; packId?: string; createdAt: number }
type ListingResult = ListingWorkflowResult & { createdAt: number }
type RoleCard = { name: string; role: string; stage: string; color?: string; desc: string; tools?: string }

const TASK_KEY = 'ops-agent.tasks.v1'
const MATERIAL_KEY = 'ops-agent.listing-materials.v1'
const THREAD_KEY = 'ops-agent.conversations.v1'
const LISTING_CONTEXT_KEY = 'ops-agent.listing-context.v1'
const SELECTION_RESULT_KEY = 'ops-agent.selection-result.v1'
const LISTING_RESULT_KEY = 'ops-agent.listing-result.v1'
const PACK_KEY = 'ops-agent.industry-pack.v1'
const HANDOFF_KEY = 'ops-agent.handoff.v1'
/** 后端 AgentChatRequest.raw_text 的契约上限，前端在请求前统一截断。 */
const MAX_OPS_RAW_TEXT = 20000
const emptyTasks: Task[] = []
const emptyMaterials: MaterialItem[] = []
const emptyFeedback: Feedback[] = []

function parseCsv(text: string): string[][] {
  const rows: string[][] = []
  let row: string[] = [], cell = '', quoted = false
  for (let i = 0; i < text.length; i += 1) {
    const char = text[i]
    if (char === '"' && quoted && text[i + 1] === '"') { cell += '"'; i += 1 }
    else if (char === '"') quoted = !quoted
    else if (char === ',' && !quoted) { row.push(cell.trim()); cell = '' }
    else if ((char === '\n' || char === '\r') && !quoted) {
      if (char === '\r' && text[i + 1] === '\n') i += 1
      row.push(cell.trim()); if (row.some(value => value)) rows.push(row); row = []; cell = ''
    } else cell += char
  }
  row.push(cell.trim()); if (row.some(value => value)) rows.push(row)
  return rows
}

async function readMarketCsv(file: File): Promise<MarketCsvDraft> {
  const buffer = await file.arrayBuffer()
  let text = new TextDecoder('utf-8').decode(buffer)
  if (text.includes('\uFFFD')) {
    try { text = new TextDecoder('gbk').decode(buffer) } catch { /* 保留 UTF-8 结果 */ }
  }
  text = text.replace(/^\uFEFF/, '')
  const rows = parseCsv(text)
  if (rows.length < 2) throw new Error('CSV 至少需要一行表头和一行记录')
  return { fileName: file.name, headers: rows[0], rows: rows.slice(1) }
}

function redact(text: string): string {
  return text.replace(/\b1[3-9]\d{9}\b/g, '[手机号已脱敏]')
    .replace(/[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}/g, '[邮箱已脱敏]')
    .replace(/\b\d{15,18}[\dXx]?\b/g, '[证件号已脱敏]')
    .replace(/(?:订单号|订单编号|order\s*id)\s*[:：#]?\s*[A-Za-z0-9-]{6,}/gi, '订单号[已脱敏]')
}

function readJson<T>(key: string, fallback: T): T {
  try { const value = JSON.parse(localStorage.getItem(key) ?? 'null'); return value ?? fallback } catch { return fallback }
}

function pctText(value: unknown): string {
  return typeof value === 'number' && Number.isFinite(value) ? `${(value * 100).toFixed(1)}%` : '—'
}

function numText(value: unknown, digits = 0): string {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '—'
}

function riskColor(level: unknown): string {
  return level === 'high' ? 'red' : level === 'medium' ? 'gold' : 'green'
}

function usageText(usage?: Record<string, any>): string {
  if (!usage) return '未返回用量'
  const prompt = usage.prompt_tokens
  const completion = usage.completion_tokens
  if (prompt == null && completion == null) return '未返回用量'
  const cost = usage.pricing_configured === false
    ? '未配置费率'
    : (usage.cost == null ? '—' : `${usage.cost} ${usage.currency ?? ''}`.trim())
  return `${Number(prompt ?? 0)} 输入 / ${Number(completion ?? 0)} 输出 · 成本 ${cost}`
}

function formatValue(value: unknown): string {
  if (value === null || value === undefined) return '—'
  if (typeof value === 'string') return value
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  try {
    return JSON.stringify(value)
  } catch {
    return String(value)
  }
}

const agents = [
  { id: 'general', number: '00', name: '通用运营问答', desc: '回答电商运营问题；数据型结论只基于你提供的资料。', status: '模型对话' },
  { id: 'selection', number: '01', name: '选品分析', desc: '解析商品资料，测算经营空间并识别选品风险。', status: '选品 Agent' },
  { id: 'listing', number: '02', name: '商品上新', desc: '基于上传资料分析上新准备情况并给出内容建议。', status: '模型对话' },
  { id: 'voice', number: '03', name: '客服问题归因', desc: '基于评价、退货原因和咨询记录归纳问题与证据。', status: '模型对话' },
]

type NavModule = { id: Page; label: string; icon: IconName; hint?: string }

const roleNavigation: Record<AuthUser['role'], { primary: NavModule[]; secondary: NavModule[] }> = {
  operator: {
    primary: [
      { id: 'home', label: '工作台', icon: 'workbench', hint: '开始一项运营任务' },
      { id: 'selection', label: '选品分析', icon: 'selection', hint: '资料 → 结论 → 转交' },
      { id: 'workspace', label: '我的任务', icon: 'tasks' },
    ],
    secondary: [{ id: 'more', label: '更多', icon: 'more' }],
  },
  listing: {
    primary: [
      { id: 'home', label: '工作台', icon: 'workbench', hint: '待接手的上新任务' },
      { id: 'workspace', label: '我的任务', icon: 'tasks' },
    ],
    secondary: [{ id: 'more', label: '更多', icon: 'more' }],
  },
  manager: {
    primary: [
      { id: 'management', label: '管理总览', icon: 'management', hint: '进度、审批、催办' },
      { id: 'approvals', label: '审批', icon: 'approvals', hint: '选品和上新决策' },
    ],
    secondary: [
      { id: 'review', label: '上线复盘', icon: 'review' },
      { id: 'more', label: '更多', icon: 'more' },
    ],
  },
  admin: {
    primary: [{ id: 'management', label: '管理总览', icon: 'management' }],
    secondary: [{ id: 'more', label: '更多', icon: 'more' }],
  },
}
const tabItems: { id: Tab; label: string }[] = [
  { id: 'chat', label: '对话' },
  { id: 'result', label: '结果' },
  { id: 'evidence', label: '证据' },
  { id: 'collab', label: '协作' },
  { id: 'run', label: '运行' },
]
const pageLabels: Record<Page, string> = {
  home: '工作台',
  management: '管理总览',
  selection: '选品分析',
  listing: '商品上新',
  voice: '客服问题归因',
  general: '通用运营问答',
  workspace: '我的任务',
  market: '市场对比',
  approvals: '审批队列',
  review: '上线复盘',
  more: '更多',
}
const pageDescriptions: Record<Page, string> = {
  home: '按当前岗位开始工作',
  management: '全局进度、审批、交接待办和催办',
  selection: '资料 → 选品结论 → 证据',
  listing: '选品结论 → 上新清单 → 内容与合规',
  voice: '评价 / 退货 / 咨询归因',
  general: '电商运营通用问答',
  workspace: '材料、待办、最近运行和已保存结果',
  market: '官方导出 CSV 一键对比两个关键词/款式',
  approvals: '人工审批 / 审批 diff / 工作流回放',
  review: '基线 vs 实际 / 复盘发现 / 规则建议',
  more: '路线图与实验能力',
}
const pageIcons: Record<Page, IconName> = {
  home: 'workbench',
  management: 'management',
  selection: 'selection',
  listing: 'listing',
  voice: 'voice',
  general: 'chat',
  workspace: 'tasks',
  market: 'market',
  approvals: 'approvals',
  review: 'review',
  more: 'more',
}
const ROLE_CARDS: Record<'selection' | 'listing', RoleCard[]> = {
  selection: [
    { name: 'Coordinator', role: '工作流编排', stage: '规划中', color: 'default', desc: '负责任务图、步骤路由、handoff 和审批状态；当前 MVP 会话先以对话模式运行。', tools: '工作流状态 / 审批 / 事件流' },
    { name: 'Selection Analyst', role: '选品分析', stage: '已接入', color: 'green', desc: '复用现有资料解析、信息提取、财务、风险、检索和报告 Skill；选品结果通过 /api/run 适配并展示。', tools: 'parse_materials / extract_product_info / finance_calc / assess_risk / search_knowledge / build_report' },
    { name: 'Competitor Analyst', role: '竞品分析', stage: 'MVP 内覆盖', color: 'blue', desc: 'MVP 由 Selection Analyst 的竞品卡、评论和价格提取覆盖；独立角色与监控留到增强阶段。', tools: '竞品卡 / 评论 / 价格表' },
  ],
  listing: [
    { name: 'Coordinator', role: '工作流编排', stage: '规划中', color: 'default', desc: '串联选品结论、渠道规则、内容生成、合规审核和人工确认。', tools: '工作流状态 / 审批 / 事件流' },
    { name: 'Listing Planner', role: '上新计划', stage: '已接入', color: 'green', desc: '将选品结论、材料清单与渠道规则转成渠道检查清单、缺口、排期和任务草案。', tools: '材料清单 / 渠道规则 / 任务草案' },
    { name: 'Content Creator', role: '内容草案', stage: '已接入', color: 'green', desc: '真实模型优先，Mock/调用失败时使用规则草案；输出标题、卖点、属性、主图/详情 brief 与 claim。', tools: '已审批事实 / 渠道文案规范' },
    { name: 'Compliance Reviewer', role: '合规预审', stage: '已接入', color: 'green', desc: '检查必填字段、标题长度、禁用词、claim 和资料缺口；阻断项必须修复后再审批。', tools: '规则包 / 内容草案 / 证据' },
  ],
}
const ROADMAP = [
  { name: '客服问题归因', stage: '现有原型', desc: '已有客服样本导入、浏览器脱敏和本机关键词归因；后续作为独立 Agent 接入多 Agent 工作流。' },
  { name: '上线复盘', stage: '已接入', desc: '导入上线后销量、退货和评价，对比原假设并给出规则修正建议，人工审批后才更新。' },
  { name: '竞品监控', stage: '规划中', desc: '周期性更新竞品价格、销量和评价，生成价格带与竞争位置变化提醒。' },
  { name: '自动化任务', stage: '规划中', desc: '定时选品检查、上新资料提醒和审批待办；不自动发布到外部平台。' },
]

function matchesQuery(values: unknown[], query: string): boolean {
  const term = query.trim().toLowerCase()
  return !term || values.some(value => String(value ?? '').toLowerCase().includes(term))
}

function isDomainPage(page: Page): page is Domain {
  return page === 'selection' || page === 'listing' || page === 'voice' || page === 'general'
}

function isDefaultThreadTitle(title: string): boolean {
  return title === '新对话' || agents.some(agent => agent.name === title)
}

export default function App({ user, onLogout }: { user: AuthUser; onLogout: () => Promise<void> }) {
  const [page, setPage] = useState<Page>(() => (user.role === 'manager' || user.role === 'admin' ? 'management' : 'home'))
  const [tab, setTab] = useState<Tab>('chat')
  const [llmMode, setLlmMode] = useState<string | null>(null)
  const [selectionResult, setSelectionResult] = useState<SelectionResult | null>(() => readJson(SELECTION_RESULT_KEY, null))
  const [selectionConfirmed, setSelectionConfirmed] = useState(false)
  const [selectionLoading, setSelectionLoading] = useState(false)
  const [selectionError, setSelectionError] = useState<string | null>(null)
  const [selectionProgress, setSelectionProgress] = useState('')
  const [listingResult, setListingResult] = useState<ListingResult | null>(() => readJson(LISTING_RESULT_KEY, null))
  const [listingSku, setListingSku] = useState('')
  const [listingLoading, setListingLoading] = useState(false)
  const [listingError, setListingError] = useState<string | null>(null)
  const [listingProgress, setListingProgress] = useState('')
  const [listingWorkflowId, setListingWorkflowId] = useState<string | null>(null)
  const [listingPaused, setListingPaused] = useState(false)
  const [workflowControlBusy, setWorkflowControlBusy] = useState(false)
  const [approvals, setApprovals] = useState<ApprovalItem[]>([])
  const [approvalsLoading, setApprovalsLoading] = useState(false)
  const [approvalBusy, setApprovalBusy] = useState(false)
  const [approvalComments, setApprovalComments] = useState<Record<string, string>>({})
  const [batchComment, setBatchComment] = useState('')
  const [workflowDetail, setWorkflowDetail] = useState<WorkflowRecord | null>(null)
  const [workflowDetailOpen, setWorkflowDetailOpen] = useState(false)
  const [workflowDetailLoading, setWorkflowDetailLoading] = useState(false)
  const [reviewWorkflows, setReviewWorkflows] = useState<WorkflowSummary[]>([])
  const [reviewWorkflowId, setReviewWorkflowId] = useState('')
  const [reviewUnits, setReviewUnits] = useState('')
  const [reviewReturnRate, setReviewReturnRate] = useState('')
  const [reviewRating, setReviewRating] = useState('')
  const [reviewNotes, setReviewNotes] = useState('')
  const [reviewResult, setReviewResult] = useState<ReviewResult | null>(null)
  const [reviewLoading, setReviewLoading] = useState(false)
  const [reviewError, setReviewError] = useState<string | null>(null)
  const [integrationStatus, setIntegrationStatus] = useState<IntegrationStatus | null>(null)
  const [integrationBusy, setIntegrationBusy] = useState(false)
  const [competitorSnapshots, setCompetitorSnapshots] = useState<Record<string, any>[]>([])
  const [publishResult, setPublishResult] = useState<Record<string, any> | null>(null)
  const [marketPlatform, setMarketPlatform] = useState<'淘宝' | '京东'>('淘宝')
  const [marketCategory, setMarketCategory] = useState('牛仔裤')
  const [marketSourceNote, setMarketSourceNote] = useState('')
  const [marketNames, setMarketNames] = useState<[string, string]>(['阔腿牛仔裤', '紧身牛仔裤'])
  const [marketDrafts, setMarketDrafts] = useState<[MarketCsvDraft | null, MarketCsvDraft | null]>([null, null])
  const [marketResult, setMarketResult] = useState<MarketComparisonResult | null>(null)
  const [marketLoading, setMarketLoading] = useState(false)
  const [marketError, setMarketError] = useState<string | null>(null)
  const [industryPacks, setIndustryPacks] = useState<IndustryPack[]>([])
  const [packId, setPackId] = useState(() => localStorage.getItem(PACK_KEY) || 'apparel')
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [handoffs, setHandoffs] = useState<Handoff[]>([])
  const [handoffId, setHandoffId] = useState(() => localStorage.getItem(HANDOFF_KEY) || '')
  const [handoffBusy, setHandoffBusy] = useState('')
  const [myReminders, setMyReminders] = useState<Reminder[]>([])
  const [management, setManagement] = useState<ManagementOverview | null>(null)
  const [managementLoading, setManagementLoading] = useState(false)
  const [managementError, setManagementError] = useState('')
  const [managementQuestion, setManagementQuestion] = useState('')
  const [managementAnswer, setManagementAnswer] = useState('')
  const [managementChatLoading, setManagementChatLoading] = useState(false)
  const [managementChatError, setManagementChatError] = useState('')
  const [reminderBusy, setReminderBusy] = useState('')
  const [team, setTeam] = useState<TeamMember[]>([])
  const [reassignTargets, setReassignTargets] = useState<Record<string, string>>({})
  const [managementView, setManagementView] = useState<ManagementView>('overview')
  const [workflowQuery, setWorkflowQuery] = useState('')
  const [workflowStatus, setWorkflowStatus] = useState('all')
  const [approvalQuery, setApprovalQuery] = useState('')
  const [handoffQuery, setHandoffQuery] = useState('')
  const [escalationBusy, setEscalationBusy] = useState(false)
  const [managementActions, setManagementActions] = useState<Record<string, any>[]>([])
  const [threads, setThreads] = useState<OpsThread[]>(() => readJson(THREAD_KEY, []))
  const [activeThreadId, setActiveThreadId] = useState<string | null>(null)
  const [tasks, setTasks] = useState<Task[]>(() => readJson(TASK_KEY, emptyTasks))
  const [materials, setMaterials] = useState<MaterialItem[]>(() => readJson(MATERIAL_KEY, emptyMaterials))
  const [confirmed, setConfirmed] = useState(false)
  const [analysis, setAnalysis] = useState(false)
  const [channel, setChannel] = useState('淘宝')
  const [feedbackFilter, setFeedbackFilter] = useState('全部')
  const [backendReady, setBackendReady] = useState(false)
  const [runs, setRuns] = useState<AgentRun[]>([])
  const [feedbackItems, setFeedbackItems] = useState<Feedback[]>(() => readJson('ops-agent.feedback.v1', emptyFeedback))
  const [importKind, setImportKind] = useState<Feedback['kind']>('商品评价')
  const [csvDraft, setCsvDraft] = useState<CsvDraft | null>(null)
  const [voiceResult, setVoiceResult] = useState<{ sample_count: number; themes: { name: string; count: number; evidence: Feedback[] }[] } | null>(null)
  const [opsQuestion, setOpsQuestion] = useState('')
  const [opsChat, setOpsChat] = useState<OpsMessage[]>([])
  const [opsChatLoading, setOpsChatLoading] = useState(false)
  const [opsActionBusy, setOpsActionBusy] = useState('')
  const [renameTarget, setRenameTarget] = useState<OpsThread | null>(null)
  const [renameValue, setRenameValue] = useState('')
  const [listingContext, setListingContext] = useState(() => readJson(LISTING_CONTEXT_KEY, ''))
  const inputRef = useRef<HTMLInputElement>(null)
  const chatHistoryRef = useRef<HTMLDivElement>(null)
  const feedbackFileRef = useRef<HTMLInputElement>(null)
  const marketFileRefA = useRef<HTMLInputElement>(null)
  const marketFileRefB = useRef<HTMLInputElement>(null)
  const activePack = industryPacks.find(pack => pack.id === packId) ?? null
  const packTags = activePack?.labels ?? {}
  const packName = (id?: string) => industryPacks.find(pack => pack.id === id)?.name ?? activePack?.name ?? '服装电商'

  useEffect(() => {
    fetchIndustryPacks()
      .then(payload => {
        setIndustryPacks(payload.packs)
        setPackId(current => payload.packs.some(pack => pack.id === current) ? current : payload.default)
      })
      .catch(() => undefined)
  }, [])
  useEffect(() => { localStorage.setItem(PACK_KEY, packId) }, [packId])
  useEffect(() => { localStorage.setItem(THREAD_KEY, JSON.stringify(threads)) }, [threads])
  useEffect(() => { localStorage.setItem(LISTING_CONTEXT_KEY, listingContext) }, [listingContext])
  useEffect(() => { if (handoffId) localStorage.setItem(HANDOFF_KEY, handoffId); else localStorage.removeItem(HANDOFF_KEY) }, [handoffId])

  const startConversation = (domain: Domain) => {
    const thread: OpsThread = { id: crypto.randomUUID(), domain, title: agents.find(agent => agent.id === domain)?.name ?? '新任务', messages: [], updatedAt: Date.now() }
    setThreads(current => [thread, ...current])
    setActiveThreadId(thread.id)
    setOpsChat([])
    setPage(domain)
    setTab('chat')
    setOpsQuestion('')
    setSidebarOpen(false)
  }
  const openConversation = (thread: OpsThread) => {
    const messages = thread.messages.filter(item => !item.text.startsWith('您好，请问要进行哪个领域'))
    setActiveThreadId(thread.id)
    setOpsChat(messages)
    setPage(thread.domain ?? 'selection')
    setTab('chat')
    if (messages.length !== thread.messages.length) setThreads(items => items.map(item => item.id === thread.id ? { ...item, messages } : item))
    setSidebarOpen(false)
  }
  const openPage = (next: Page) => {
    setSidebarOpen(false)
    if (!isDomainPage(next)) { setPage(next); return }
    setTab('chat')
    const latest = threads.filter(thread => thread.domain === next).sort((a, b) => b.updatedAt - a.updatedAt)[0]
    if (latest) setActiveThreadId(latest.id)
    else setActiveThreadId(null)
    setOpsChat(latest?.messages.filter(item => !item.text.startsWith('您好，请问要进行哪个领域')) ?? [])
    setPage(next)
  }
  const renameConversation = (thread: OpsThread) => {
    setRenameTarget(thread); setRenameValue(thread.title)
  }
  const numberedTitle = (thread: OpsThread, index: number) => {
    if (!isDefaultThreadTitle(thread.title)) return thread.title
    const sameDomain = threads.filter(item => item.domain === thread.domain).sort((a, b) => a.updatedAt - b.updatedAt)
    const number = sameDomain.findIndex(item => item.id === thread.id) + 1
    const label = agents.find(agent => agent.id === thread.domain)?.name ?? '新任务'
    return thread.domain ? `${label} ${number}` : `新任务 ${index + 1}`
  }
  const deleteConversation = (id: string) => {
    setThreads(items => items.filter(item => item.id !== id))
    if (id === activeThreadId) { setActiveThreadId(null); setOpsChat([]) }
  }

  const loadHandoffs = async () => {
    try { setHandoffs(await fetchHandoffs()) } catch { setHandoffs([]) }
  }
  const loadMyReminders = async () => {
    try { setMyReminders(await fetchMyReminders()) } catch { setMyReminders([]) }
  }
  const loadManagement = async () => {
    setManagementLoading(true)
    setManagementError('')
    try {
      const [next, members] = await Promise.all([fetchManagementOverview(), fetchTeam()])
      setManagement(next)
      setTeam(members)
    } catch (err) { setManagementError((err as Error).message) }
    finally { setManagementLoading(false) }
  }
  const startListingFromHandoff = async (handoff: Handoff) => {
    if (handoffBusy) return
    setHandoffBusy(handoff.id)
    try {
      await acceptHandoff(handoff.id)
      const sessionId = String(handoff.selection?.context?.session_id || handoff.payload?.selection_session_id || '')
      if (!sessionId) throw new Error('交接任务缺少选品会话')
      const response = await fetch(`/api/sessions/${encodeURIComponent(sessionId)}`, { credentials: 'include' })
      const session = await response.json()
      if (!response.ok) throw new Error(session.detail || '选品会话不存在')
      const report = session.artifacts?.report
      if (!report || !Object.keys(report).length) throw new Error('选品会话没有可用报告')
      const conclusions = Array.isArray(report.conclusions) ? report.conclusions : []
      const preferred = conclusions.find((row: Record<string, any>) => row.verdict === 'recommend') ?? conclusions[0]
      const next: SelectionResult = {
        sessionId,
        status: String(session.status || 'done'),
        finalAnswer: String(session.final_answer || ''),
        report,
        usage: session.usage ?? {},
        trace: Array.isArray(session.trace) ? session.trace : [],
        inputLabel: `选品审批通过 · ${String(handoff.selection?.sku || preferred?.sku || '')}`,
        packId: String(session.pack_id || handoff.selection?.context?.pack_id || handoff.payload?.pack_id || 'apparel'),
        createdAt: Date.now(),
      }
      setSelectionResult(next)
      localStorage.setItem(SELECTION_RESULT_KEY, JSON.stringify(next))
      setListingResult(null)
      localStorage.removeItem(LISTING_RESULT_KEY)
      setHandoffId(handoff.id)
      setListingSku(String(preferred?.sku || handoff.selection?.sku || ''))
      setPackId(next.packId || 'apparel')
      setPage('listing')
      setTab('chat')
      setSidebarOpen(false)
      message.success('已接手选品结论，可以开始上新准备')
      await loadHandoffs()
    } catch (err) {
      message.error((err as Error).message)
    } finally {
      setHandoffBusy('')
    }
  }
  const sendManagementMessage = async (override?: string) => {
    const question = (override ?? managementQuestion).trim()
    if (!question) return
    setManagementChatLoading(true)
    setManagementChatError('')
    try {
      const payload = await sendManagementChat(question)
      setManagementAnswer(payload.answer || '')
      setManagementActions(Array.isArray(payload.actions) ? payload.actions : [])
      setManagementQuestion('')
      if (payload.actions?.length) await loadManagement()
    } catch (err) {
      setManagementChatError((err as Error).message)
    } finally {
      setManagementChatLoading(false)
    }
  }
  const handleRunEscalation = async () => {
    setEscalationBusy(true)
    try {
      const result = await runEscalation('主决策手动触发')
      message.success(`升级检查完成，新建 ${result.created_count ?? 0} 条提醒`)
      await loadManagement()
    } catch (err) {
      message.error((err as Error).message)
    } finally {
      setEscalationBusy(false)
    }
  }

  const remindApproval = async (approval: ApprovalItem) => {
    const target = approval.owner_role || (approval.workflow_type === 'selection' ? 'operator' : 'listing')
    setReminderBusy(approval.id)
    try {
      await createReminder({
        workflow_id: approval.workflow_id,
        target_role: target,
        level: 'attention',
        message: `主决策提醒：请尽快处理「${approval.workflow_title || approval.title}」，完成后回复审批。`,
      })
      message.success('已发送提醒')
      await loadManagement()
    } catch (err) {
      message.error((err as Error).message)
    } finally {
      setReminderBusy('')
    }
  }
  const remindHandoff = async (handoff: Handoff) => {
    setReminderBusy(handoff.id)
    try {
      await createReminder({
        workflow_id: handoff.selection_workflow_id,
        target_role: 'listing',
        level: 'attention',
        message: `主决策催办：请接手选品结论 ${handoff.selection?.sku || ''} 并尽快开始上新准备。`,
      })
      message.success('已催办上新')
      await loadManagement()
    } catch (err) {
      message.error((err as Error).message)
    } finally {
      setReminderBusy('')
    }
  }
  const prioritizeHandoff = async (handoff: Handoff) => {
    setReminderBusy(handoff.id)
    try {
      await setHandoffPriority(handoff.id, 'high')
      message.success('已提升优先级')
      await loadManagement()
    } catch (err) {
      message.error((err as Error).message)
    } finally {
      setReminderBusy('')
    }
  }
  const reassignHandoffTo = async (handoffId: string) => {
    const assignee = reassignTargets[handoffId]
    if (!assignee) { message.warning('请先选择负责人'); return }
    setReminderBusy(handoffId)
    try {
      await reassignHandoff(handoffId, assignee, '主决策改派')
      message.success('已改派')
      setReassignTargets(current => ({ ...current, [handoffId]: '' }))
      await loadManagement()
    } catch (err) {
      message.error((err as Error).message)
    } finally {
      setReminderBusy('')
    }
  }

  const acknowledgeReminder = async (id: string) => {
    setReminderBusy(id)
    try {
      await ackReminder(id)
      await loadMyReminders()
      message.success('已确认')
    } catch (err) {
      message.error((err as Error).message)
    } finally {
      setReminderBusy('')
    }
  }

  useEffect(() => {
    const cleanupKey = 'ops-agent.demo-data-cleanup.v2'
    if (!localStorage.getItem(cleanupKey)) {
      localStorage.removeItem(TASK_KEY)
      localStorage.removeItem(MATERIAL_KEY)
      localStorage.removeItem('ops-agent.feedback.v1')
      localStorage.setItem(cleanupKey, 'done')
    }
    fetch('/api/ops/workspace').then(response => {
      if (!response.ok) throw new Error('后端不可用')
      return response.json()
    }).then(data => {
      if (Array.isArray(data.tasks)) setTasks(data.tasks)
      if (Array.isArray(data.materials)) setMaterials(data.materials)
      if (Array.isArray(data.runs)) setRuns(data.runs)
      if (Array.isArray(data.feedback) && data.feedback.length) setFeedbackItems(data.feedback)
      setBackendReady(true)
    }).catch(() => setBackendReady(false))
    fetch('/api/health').then(response => response.ok ? response.json() : null).then(data => {
      if (data?.llm_mode) setLlmMode(String(data.llm_mode))
    }).catch(() => undefined)
  }, [])

  useEffect(() => {
    if (activeThreadId) return
    const latest = threads.slice().sort((a, b) => b.updatedAt - a.updatedAt)[0]
    if (!latest) return
    const messages = latest.messages.filter(item => !item.text.startsWith('您好，请问要进行哪个领域'))
    setActiveThreadId(latest.id)
    setOpsChat(messages)
    setPage(latest.domain ?? 'selection')
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const importFeedbackCsv = async (file?: File) => {
    if (!file) return
    if (!file.name.toLowerCase().endsWith('.csv')) { message.warning('客服样本导入目前只接受 CSV'); return }
    const rows = parseCsv(await file.text())
    if (rows.length < 2) { message.error('CSV 至少需要一行表头和一行记录'); return }
    const headers = rows[0]
    const normalized = headers.map(value => value.toLowerCase())
    const textIndex = normalized.findIndex(value => /内容|评价|原因|咨询|文本|text|content|reason/.test(value))
    const idIndex = normalized.findIndex(value => /^(id|编号|评价id|记录id)$/.test(value))
    setCsvDraft({ fileName: file.name, headers, rows: rows.slice(1), textColumn: Math.max(0, textIndex), idColumn: idIndex })
  }

  const confirmCsvImport = async () => {
    if (!csvDraft) return
    const imported = csvDraft.rows.map(row => ({
      id: redact(csvDraft.idColumn >= 0 ? row[csvDraft.idColumn] || `${importKind}-${(row[csvDraft.textColumn] ?? '').trim().slice(0, 40)}` : `${importKind}-${(row[csvDraft.textColumn] ?? '').trim().slice(0, 40)}`),
      kind: importKind,
      text: redact(row[csvDraft.textColumn] ?? ''),
    })).filter(item => item.text.trim())
    const unique = imported.filter((item, index) => imported.findIndex(other => other.text === item.text && other.id === item.id) === index)
    const keys = new Set(feedbackItems.map(item => `${item.id}\u0000${item.text}`))
    const fresh = unique.filter(item => !keys.has(`${item.id}\u0000${item.text}`))
    if (!fresh.length) { message.warning('没有新记录：文本为空或样本已存在'); setCsvDraft(null); return }
    const next = [...feedbackItems, ...fresh]
    setFeedbackItems(next); localStorage.setItem('ops-agent.feedback.v1', JSON.stringify(next)); setVoiceResult(null)
    setCsvDraft(null)
    if (backendReady) {
      const response = await fetch('/api/ops/feedback', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ items: next }) })
      if (!response.ok) message.warning('记录已在当前浏览器中保存，但后端持久化失败')
      else message.success(`已导入 ${fresh.length} 条${importKind}，标识信息已在浏览器端脱敏`)
    } else message.success(`已导入 ${fresh.length} 条${importKind}到当前浏览器`)
  }

  const recordRun = async (agent: '选品分析' | '商品上新' | '客服问题归因', summary: string) => {
    const record: AgentRun = { id: `${Date.now()}`, agent, status: '完成', summary, created_at: new Date().toISOString() }
    setRuns(current => [record, ...current].slice(0, 20))
    if (backendReady) {
      try {
        const response = await fetch('/api/ops/runs', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(record) })
        if (!response.ok) throw new Error()
      } catch { message.warning('运行记录暂时只保留在当前页面') }
    }
  }

  const updateMaterial = (index: number, patch: Partial<MaterialItem>) => {
    const next = materials.map((item, i) => i === index ? { ...item, ...patch } : item)
    setMaterials(next)
    localStorage.setItem(MATERIAL_KEY, JSON.stringify(next))
    setConfirmed(false)
    setAnalysis(false)
    if (backendReady) void fetch('/api/ops/materials', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ items: next }) }).catch(() => message.warning('材料变更未能保存到后端'))
  }

  const runListingAnalysis = () => {
    if (!materials.length) { message.warning('请先上传资料'); return }
    if (!confirmed) { message.warning('请先确认材料清单'); return }
    setAnalysis(true)
    const missing = materials.filter(item => item.state === '缺失').length
    const review = materials.filter(item => item.state === '待确认').length
    void recordRun('商品上新', `${channel}：${missing} 项缺失、${review} 项待确认`)
  }

  const addTasks = (items: { title: string; source: string; sourceIds?: string[] }[]) => {
    if (!items.length) return
    const stamp = Date.now()
    const next = [
      ...items.map((item, index) => ({ id: `${stamp}-${index}`, title: item.title, source: item.source, sku: 'SKU-A', product_id: 'SKU-A', source_ids: item.sourceIds ?? [], status: '待处理' as const })),
      ...tasks,
    ]
    setTasks(next); localStorage.setItem(TASK_KEY, JSON.stringify(next)); message.success(items.length > 1 ? `已确认并加入 ${items.length} 条任务` : '已确认并加入本地任务')
    if (backendReady) void fetch('/api/ops/tasks', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ items: next }) }).catch(() => message.warning('后端保存失败，当前任务仅保存在浏览器'))
  }
  const addTask = (title: string, source: string, sourceIds: string[] = []) => addTasks([{ title, source, sourceIds }])
  const addListingTasks = () => {
    const drafts = Array.isArray(listingResult?.plan?.task_drafts) ? listingResult.plan.task_drafts : []
    if (!drafts.length) { message.warning('当前上新方案没有可加入的任务草案'); return }
    addTasks(drafts.map(draft => ({
      title: String(draft.title ?? '上新任务'),
      source: '商品上新',
      sourceIds: Array.isArray(draft.source_ids) ? draft.source_ids.map(String) : [],
    })))
  }
  const addSelectionTodos = () => {
    const todos = Array.isArray(selectionResult?.report?.todos) ? selectionResult.report.todos as Record<string, any>[] : []
    const preferred = todos.filter(todo => todo.priority === 'P0' || todo.priority === 'P1')
    const chosen = (preferred.length ? preferred : todos).slice(0, 8)
    if (!chosen.length) { message.warning('当前选品结果没有可加入的待办'); return }
    addTasks(chosen.map(todo => ({
      title: String(todo.title ?? '选品待办'),
      source: '选品分析',
      sourceIds: Array.isArray(todo.ref_ids) ? todo.ref_ids.map(String) : [],
    })))
  }
  const completeTask = (id: string) => {
    const next = tasks.map(task => task.id === id ? { ...task, status: '已完成' as const } : task)
    setTasks(next); localStorage.setItem(TASK_KEY, JSON.stringify(next))
    if (backendReady) void fetch('/api/ops/tasks', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ items: next }) }).catch(() => message.warning('后端保存失败，当前任务仅保存在浏览器'))
  }
  const onUpload = async (file?: File) => {
    if (!file) return
    const ext = file.name.split('.').pop()?.toLowerCase()
    if (!['txt', 'md', 'csv'].includes(ext ?? '')) { message.warning('当前版本支持解析 TXT、MD、CSV；其他格式可登记为待确认材料'); return }
    const text = await file.text()
    setListingContext(current => `${current}\n\n=== ${file.name} ===\n${text}`.slice(-MAX_OPS_RAW_TEXT))
    const lines = text.split(/\r?\n/).filter(line => line.trim())
    const detected: MaterialItem[] = [{ id: crypto.randomUUID(), product_id: 'SKU-A', name: file.name, source: `本机文件 · ${lines.length} 行`, state: '已识别', detail: `${Math.min(lines.length, 6)} 个非空行已读取` }]
    if (/sku|商品|名称|类目/i.test(text)) detected.push({ name: '商品基础信息', source: `${file.name} · 文件内容`, state: '待确认', detail: '发现商品字段关键词，请人工确认结构化信息' })
    if (/尺码|规格|参数|颜色|尺寸|型号/.test(text)) detected.push({ name: `${packTags.size_spec ?? '规格'}与资料`, source: `${file.name} · 文件内容`, state: '待确认', detail: '发现规格/参数关键词，尚未自动映射字段' })
    if (/材质|成分|面料|检测|认证|备案/.test(text)) detected.push({ name: `${packTags.compliance ?? '合规'}资料`, source: `${file.name} · 文件内容`, state: '待确认', detail: '发现材质/成分/合规关键词，请核验原文' })
    const next = [...detected, ...materials.filter(item => item.state === '缺失')]
    setMaterials(next); localStorage.setItem(MATERIAL_KEY, JSON.stringify(next)); setConfirmed(false); setAnalysis(false)
    if (backendReady) void fetch('/api/ops/materials', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ items: next }) }).then(response => { if (!response.ok) throw new Error() }).catch(() => message.warning('后端保存失败，材料仍保存在浏览器'))
    message.success(`已在本机读取 ${file.name}，结果仅为字段候选整理`)
  }
  const visibleFeedback = useMemo(() => feedbackFilter === '全部' ? feedbackItems : feedbackItems.filter(item => item.kind === feedbackFilter), [feedbackItems, feedbackFilter])

  const buildOpsContext = (currentDomain: Domain) => {
    const report = selectionResult?.report ?? {}
    const selection = selectionResult ? {
      session_id: selectionResult.sessionId,
      status: selectionResult.status,
      pack_id: selectionResult.packId || packId,
      input_label: selectionResult.inputLabel,
      metrics: report.metrics ?? {},
      conclusions: Array.isArray(report.conclusions) ? report.conclusions.slice(0, 10) : [],
      findings: Array.isArray(report.findings) ? report.findings.slice(0, 15) : [],
      data_gaps: Array.isArray(report.data_gaps) ? report.data_gaps.slice(0, 15) : [],
      todos: Array.isArray(report.todos) ? report.todos.slice(0, 15) : [],
      final_answer: String(selectionResult.finalAnswer || '').slice(0, 3000),
      confirmed: selectionConfirmed,
    } : null
    const listing = listingResult ? {
      workflow_id: listingResult.workflow_id,
      sku: listingResult.sku,
      product_name: listingResult.product_name,
      channel: listingResult.channel,
      status: listingResult.status,
      approval_status: listingResult.approval_status,
      plan_readiness: listingResult.plan?.readiness_score,
      compliance_status: listingResult.compliance?.status,
      plan_summary: listingResult.plan?.summary,
      content_title: listingResult.content?.title,
    } : null
    return {
      role: user.role,
      role_label: user.role_label,
      pack_id: packId,
      pack_name: activePack?.name,
      page: currentDomain,
      selection,
      selection_confirmed: selectionConfirmed,
      listing,
      materials: materials.slice(0, 30).map(item => ({ name: item.name, source: item.source, state: item.state, detail: item.detail })),
      tasks: tasks.slice(0, 30).map(item => ({ title: item.title, sku: item.sku, status: item.status, source: item.source })),
      handoffs: handoffs.slice(0, 10).map(item => ({ id: item.id, status: item.status, sku: item.selection?.sku, assignee: item.assignee, priority: item.priority })),
      feedback_count: feedbackItems.length,
    }
  }

  useEffect(() => {
    const history = chatHistoryRef.current
    if (history) history.scrollTop = history.scrollHeight
  }, [opsChat, opsChatLoading])

  const copyOpsText = (text: string) => {
    if (!navigator.clipboard) { message.warning('当前环境不支持自动复制'); return }
    void navigator.clipboard.writeText(text).then(() => message.success('已复制回答')).catch(() => message.error('复制失败'))
  }

  const retryLastOpsMessage = () => {
    if (opsChatLoading) return
    const lastUser = [...opsChat].reverse().find(item => item.role === 'user')
    if (lastUser) void askOpsAgent(lastUser.text, true)
  }

  const askOpsAgent = async (question = opsQuestion, retry = false) => {
    if (!isDomainPage(page) || opsChatLoading) return
    const currentDomain = page
    const prompt = question.trim()
    if (!prompt) return
    setOpsChatLoading(true)
    setOpsQuestion('')
    const history = (retry ? opsChat.slice(0, -1) : opsChat).slice(-10).map(item => ({ role: item.role, text: item.text }))
    const opsContext = buildOpsContext(currentDomain)
    const userMessage: OpsMessage = { role: 'user', text: prompt }
    if (!retry) setOpsChat(current => [...current, userMessage])
    const currentThread = threads.find(thread => thread.id === activeThreadId)
    const matchingThread = currentThread && (!currentThread.domain || currentThread.domain === currentDomain) ? currentThread : null
    const targetThreadId = matchingThread?.id ?? crypto.randomUUID()
    if (targetThreadId !== activeThreadId) setActiveThreadId(targetThreadId)
    const domain = currentDomain === 'selection' ? '选品分析' : currentDomain === 'listing' ? '商品上新推荐' : currentDomain === 'voice' ? '客服问题归因' : '通用问题'
    const rawText = (currentDomain === 'selection' || currentDomain === 'listing'
      ? `${listingContext}${materials.length ? `\n\n材料整理状态：\n${JSON.stringify(materials, null, 2)}` : ''}`
      : currentDomain === 'voice' ? JSON.stringify(feedbackItems, null, 2) : '').slice(-MAX_OPS_RAW_TEXT)
    const appendReply = (reply: OpsMessage) => {
      setThreads(items => {
        const found = items.some(item => item.id === targetThreadId)
        if (!found) {
          return [{ id: targetThreadId, domain: currentDomain, title: prompt.slice(0, 32), messages: retry ? [reply] : [userMessage, reply], updatedAt: Date.now() }, ...items]
        }
        return items.map(item => item.id === targetThreadId ? { ...item, domain: item.domain ?? currentDomain, title: isDefaultThreadTitle(item.title) ? prompt.slice(0, 32) : item.title, messages: retry ? [...item.messages.slice(0, -1), reply] : [...item.messages, userMessage, reply], updatedAt: Date.now() } : item)
      })
    }
    try {
      const response = await fetch('/api/ops/agent/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ domain, message: prompt, raw_text: rawText, history, context: opsContext }) })
      const responseText = await response.text()
      let data: { answer?: string; detail?: string; actions?: OpsAction[] }
      try { data = responseText ? JSON.parse(responseText) : {} } catch { throw new Error(`服务返回了无法解析的内容（HTTP ${response.status}）`) }
      if (!response.ok) throw new Error(data.detail || '真实模型请求失败')
      if (!data.answer?.trim()) throw new Error('模型服务返回空内容，请检查后端模型配置和日志后重试')
      const actions = Array.isArray(data.actions) ? data.actions : []
      const reply: OpsMessage = { role: 'agent', text: data.answer, actions }
      setOpsChat(current => retry ? [...current.slice(0, -1), reply] : [...current, reply])
      appendReply(reply)
      const autoAction = actions.find(action => action.auto)
      if (autoAction) void handleOpsAction(autoAction)
      if (currentDomain === 'selection') void recordRun('选品分析', '模型已基于当前选品问题完成回答')
      else if (currentDomain === 'listing') void recordRun('商品上新', '模型已基于当前资料完成回答')
      else if (currentDomain === 'voice') void recordRun('客服问题归因', `模型已基于 ${feedbackItems.length} 条用户记录完成回答`)
    } catch (error) {
      const reply: OpsMessage = { role: 'agent', text: `暂时无法完成真实模型分析：${(error as Error).message}` }
      setOpsChat(current => retry ? [...current.slice(0, -1), reply] : [...current, reply])
      appendReply(reply)
    } finally {
      setOpsChatLoading(false)
    }
  }

  const runSelectionPipeline = async (options?: { sessionId?: string; message?: string }) => {
    if (selectionLoading) return
    if (!backendReady) { message.warning('本机服务未连接，无法运行选品 Agent'); return }
    setSelectionLoading(true)
    setSelectionError(null)
    setSelectionProgress('')
    const recalcSession = options?.sessionId || ''
    const rawText = recalcSession ? '' : listingContext.trim()
    let fileNames: string[] = []
    let inputLabel = recalcSession ? '按新参数重算' : '当前上传资料'
    let requestMessage = options?.message?.trim() || ''
    try {
      if (recalcSession) {
        requestMessage = requestMessage || '请按新参数重算选品结论'
      } else if (!rawText) {
        inputLabel = '内置合成样例'
        const samplesResp = await fetch(`/api/samples?pack_id=${encodeURIComponent(packId)}`)
        if (!samplesResp.ok) throw new Error(`样本列表加载失败（HTTP ${samplesResp.status}）`)
        const samplePayload = await samplesResp.json()
        const samples = Array.isArray(samplePayload.samples) ? samplePayload.samples as Record<string, any>[] : []
        const available = new Set(samples.map(sample => String(sample.file_name)))
        const preferred = ['竞品商品卡.txt', '评论摘录.csv', '价格表.csv', '供应商报价.csv', '退货原因.csv', '类目趋势笔记.md'].filter(name => available.has(name))
        fileNames = preferred.length
          ? preferred
          : samples.filter(sample => !sample.is_dirty_sample && sample.material_type !== 'unsupported').map(sample => String(sample.file_name))
        if (!fileNames.length) throw new Error('没有可用于选品分析的内置样例')
      }
      if (!recalcSession) requestMessage = rawText ? '请分析当前上传的资料，输出选品结论、风险、数据缺口与待办。' : '请分析这批内置样例资料，输出选品结论、风险、数据缺口与待办。'
      const result = await runSelectionAnalysis({
        pack_id: packId,
        message: requestMessage,
        raw_text: rawText || undefined,
        file_names: fileNames,
        data_source: 'file',
        session_id: recalcSession || undefined,
      }, event => {
        if (event.tool_name) setSelectionProgress(event.tool_name)
        else if (event.type) setSelectionProgress(event.type)
      })
      const report = result.done.artifacts?.report
      if (!report || typeof report !== 'object' || !Object.keys(report).length) throw new Error('选品 Agent 未返回结构化报告')
      const selection: SelectionResult = {
        sessionId: String(result.done.session_id ?? ''),
        status: String(result.done.status ?? 'done'),
        finalAnswer: String(result.done.final_answer ?? ''),
        report: report as Record<string, any>,
        usage: result.done.usage ?? {},
        trace: result.events,
        inputLabel,
        packId,
        createdAt: Date.now(),
      }
      setSelectionResult(selection)
      localStorage.setItem(SELECTION_RESULT_KEY, JSON.stringify(selection))
      setSelectionConfirmed(false)
      setTab('result')
      const metrics = (report as Record<string, any>).metrics ?? {}
      const firstSku = Array.isArray((report as Record<string, any>).conclusions) ? (report as Record<string, any>).conclusions[0]?.sku : undefined
      const finalAnswer = selection.finalAnswer || `选品分析完成：${metrics.sku_count ?? 0} 个 SKU，${metrics.recommend_count ?? 0} 个建议主推，${metrics.risk_total ?? 0} 条风险。`
      const thread: OpsThread = {
        id: crypto.randomUUID(),
        domain: 'selection',
        title: `选品分析 · ${String(firstSku ?? `${metrics.sku_count ?? 0} SKU`)}`,
        messages: [
          { role: 'user', text: options?.message?.trim() || (rawText ? '请分析当前上传的资料' : '请分析内置合成样例资料') },
          { role: 'agent', text: finalAnswer },
        ],
        updatedAt: Date.now(),
      }
      setThreads(current => [thread, ...current])
      setActiveThreadId(thread.id)
      setOpsChat(thread.messages)
      void recordRun('选品分析', `选品流水线完成：${metrics.sku_count ?? 0} 个 SKU、${metrics.recommend_count ?? 0} 个主推、${metrics.risk_total ?? 0} 条风险`)
      void importSelectionWorkflow(selection.sessionId).then(() => loadApprovals('pending')).catch(() => message.warning('选品结果已生成，但审批记录写入失败'))
      message.success('选品分析完成，结构化结果已更新')
    } catch (error) {
      const detail = (error as Error).message
      setSelectionError(detail)
      message.error(`选品分析失败：${detail}`)
    } finally {
      setSelectionLoading(false)
      setSelectionProgress('')
    }
  }

  const confirmCurrentSelection = async () => {
    if (!selectionResult) return
    try {
      await confirmSelection(selectionResult.sessionId)
      setSelectionConfirmed(true)
      message.success('选品结论已确认，等待主决策审批')
    } catch (err) {
      message.error((err as Error).message)
    }
  }

  const runListingPipeline = async () => {
    if (listingLoading) return
    if (!backendReady) { message.warning('本机服务未连接，无法运行上新工作流'); return }
    if (!selectionResult) {
      if (user.role === 'listing') { message.warning('请先从工作台接手一个选品任务'); setPage('home'); return }
      message.warning('请先运行选品分析，生成可用的选品结论')
      setPage('selection')
      setTab('result')
      return
    }
    if (user.role === 'listing' && !handoffId) {
      message.warning('请先从工作台接手一个选品任务')
      setPage('home')
      return
    }
    if ((selectionResult.packId ?? 'apparel') !== packId) { message.warning('当前选品结论来自其他行业包，请先重新运行选品分析'); setPage('selection'); setTab('result'); return }
    const conclusions = Array.isArray(selectionResult.report?.conclusions) ? selectionResult.report.conclusions as Record<string, any>[] : []
    const target = conclusions.some(row => String(row.sku) === listingSku)
      ? listingSku
      : String((conclusions.find(row => row.verdict === 'recommend') ?? conclusions[0])?.sku ?? '')
    if (!target) { message.warning('选品结果中没有可用的目标 SKU'); return }
    const targetChannel = channel === '京东' ? '京东' : '淘宝'
    setListingLoading(true)
    setListingError(null)
    try {
      const payload = await runListingWorkflowStream({
        selection_report: selectionResult.report,
        selected_sku: target,
        channel: targetChannel,
        materials: materials.map(item => ({
          id: item.id,
          product_id: item.product_id,
          name: item.name,
          source: item.source,
          state: item.state,
          detail: item.detail,
        })),
        launch_date: null,
        selection_session_id: selectionResult.sessionId,
        handoff_id: handoffId || undefined,
        pack_id: packId,
      }, event => {
        if (event.type === 'control' && event.status === 'paused') setListingPaused(true)
        if (event.type === 'control' && event.status === 'resumed') setListingPaused(false)
        if (event.agent) setListingProgress(`${event.agent}${event.status ? ` · ${event.status}` : ''}`)
      }, workflowId => setListingWorkflowId(workflowId || null))
      const next: ListingResult = { ...payload, createdAt: Date.now() }
      setListingResult(next)
      localStorage.setItem(LISTING_RESULT_KEY, JSON.stringify(next))
      setListingSku(payload.sku)
      setTab('result')
      if (user.role === 'listing') void loadHandoffs()
      const summary = `已生成 ${payload.channel} 上新方案：准备度 ${payload.plan.readiness_score}%，合规状态 ${payload.compliance.status}。标题草案：${payload.content.title}`
      const thread: OpsThread = {
        id: crypto.randomUUID(),
        domain: 'listing',
        title: `上新方案 · ${payload.sku}`,
        messages: [
          { role: 'user', text: `为 ${payload.sku} 生成${payload.channel}上新方案` },
          { role: 'agent', text: summary },
        ],
        updatedAt: Date.now(),
      }
      setThreads(current => [thread, ...current])
      setActiveThreadId(thread.id)
      setOpsChat(thread.messages)
      void loadApprovals('pending')
      void recordRun('商品上新', `上新工作流完成：${payload.sku}；准备度 ${payload.plan.readiness_score}%；合规 ${payload.compliance.status}`)
      if (payload.compliance.status === 'blocked') message.warning('上新方案已生成，但合规预审存在阻断项，需修复后再审批')
      else message.success('上新方案已生成，等待人工确认')
    } catch (error) {
      const detail = (error as Error).message
      setListingError(detail)
      message.error(`上新方案生成失败：${detail}`)
    } finally {
      setListingLoading(false)
      setListingProgress('')
      setListingWorkflowId(null)
      setListingPaused(false)
    }
  }

  const handleOpsAction = async (action: OpsAction) => {
    if (opsActionBusy) return
    setOpsActionBusy(action.type)
    try {
      if (action.type === 'run_selection') {
        await runSelectionPipeline()
      } else if (action.type === 'recalc_selection') {
        if (!selectionResult) { message.warning('当前没有可重算的选品结果'); return }
        await runSelectionPipeline({ sessionId: selectionResult.sessionId, message: action.instruction || '请按新参数重算' })
      } else if (action.type === 'add_selection_todos') {
        addSelectionTodos()
      } else if (action.type === 'confirm_selection') {
        await confirmCurrentSelection()
      } else if (action.type === 'run_listing') {
        await runListingPipeline()
      } else if (action.type === 'open_result') {
        if (page === 'listing') setTab('result')
        else { setPage('selection'); setTab('result') }
      } else if (action.type === 'open_workspace') {
        openPage('workspace')
      }
    } catch (error) {
      message.error((error as Error).message)
    } finally {
      setOpsActionBusy('')
    }
  }

  const runVoiceAnalysis = async () => {
    if (!feedbackItems.length) { message.warning('请先导入客服样本'); return }
    if (!backendReady) { message.warning('本机服务未连接，无法运行主题归因'); return }
    try {
      const response = await fetch('/api/ops/voice/analyze', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ items: feedbackItems, kind: feedbackFilter, pack_id: packId }) })
      if (!response.ok) {
        let detail = `主题归因失败（HTTP ${response.status}）`
        try { const payload = await response.json(); if (payload.detail) detail = String(payload.detail) } catch { /* 保留状态码提示 */ }
        throw new Error(detail)
      }
      const data = await response.json()
      setVoiceResult(data)
      void recordRun('客服问题归因', `关键词归因：${data.sample_count ?? 0} 条样本、${Array.isArray(data.themes) ? data.themes.length : 0} 个主题`)
    } catch (error) {
      message.error((error as Error).message)
    }
  }

  const handleListingControl = async (action: 'pause' | 'resume' | 'takeover') => {
    if (!listingWorkflowId) return
    setWorkflowControlBusy(true)
    try {
      await controlWorkflow(listingWorkflowId, action)
      if (action === 'pause') { setListingPaused(true); message.info('已请求暂停，工作流会在下一步前停下') }
      if (action === 'resume') { setListingPaused(false); message.info('已恢复工作流') }
      if (action === 'takeover') message.warning('已转人工接管，自动执行将停止')
    } catch (error) {
      message.error((error as Error).message)
    } finally {
      setWorkflowControlBusy(false)
    }
  }
  const handleWorkflowControl = async (action: 'pause' | 'resume' | 'takeover') => {
    if (!workflowDetail) return
    setWorkflowControlBusy(true)
    try {
      const updated = await controlWorkflow(workflowDetail.id, action)
      setWorkflowDetail(updated)
      await loadApprovals('pending')
      message.success(action === 'pause' ? '工作流已暂停' : action === 'resume' ? '工作流已恢复' : '工作流已转人工接管')
    } catch (error) {
      message.error((error as Error).message)
    } finally {
      setWorkflowControlBusy(false)
    }
  }
  const switchPack = (nextPackId: string) => {
    if (nextPackId === packId) return
    const nextPack = industryPacks.find(pack => pack.id === nextPackId)
    setPackId(nextPackId)
    setSelectionResult(null)
    setSelectionError(null)
    setSelectionProgress('')
    setListingResult(null)
    setListingError(null)
    setListingProgress('')
    setListingWorkflowId(null)
    setListingPaused(false)
    setListingSku('')
    setListingContext('')
    setMaterials([])
    setConfirmed(false)
    setAnalysis(false)
    setMarketResult(null)
    setMarketDrafts([null, null])
    setMarketError(null)
    setReviewResult(null)
    setReviewError(null)
    setReviewWorkflowId('')
    setReviewWorkflows([])
    setTab('chat')
    localStorage.removeItem(SELECTION_RESULT_KEY)
    localStorage.removeItem(LISTING_RESULT_KEY)
    localStorage.removeItem(MATERIAL_KEY)
    message.info(`已切换到${nextPack?.name ?? nextPackId}；当前选品/上新/市场结果和材料上下文已清空，历史任务保留`)
  }
  const loadIntegrationStatus = async () => {
    try {
      setIntegrationStatus(await fetchIntegrationStatus())
    } catch {
      setIntegrationStatus(null)
    }
  }
  const reloadWorkspaceData = async () => {
    try {
      const response = await fetch('/api/ops/workspace')
      if (!response.ok) return
      const data = await response.json()
      if (Array.isArray(data.tasks)) setTasks(data.tasks)
      if (Array.isArray(data.materials)) setMaterials(data.materials)
      if (Array.isArray(data.runs)) setRuns(data.runs)
      if (Array.isArray(data.feedback)) setFeedbackItems(data.feedback)
    } catch {
      /* 工作区刷新失败不影响同步结果提示 */
    }
  }
  const handleCustomerSync = async () => {
    setIntegrationBusy(true)
    try {
      const result = await syncCustomerFeedback()
      if (result.status === 'disabled') message.warning(result.reason || '未配置客服数据 feed')
      else {
        await reloadWorkspaceData()
        message.success(`已同步 ${result.count ?? 0} 条客服样本（基础模式脱敏）`)
      }
    } catch (error) {
      message.error((error as Error).message)
    } finally {
      setIntegrationBusy(false)
    }
  }
  const handleCompetitorSync = async () => {
    setIntegrationBusy(true)
    try {
      const result = await syncCompetitorSnapshots()
      if (result.status === 'disabled') message.warning(result.reason || '未配置竞品 feed')
      else {
        setCompetitorSnapshots(result.items ?? [])
        message.success(`已同步 ${result.count ?? 0} 条竞品快照`)
      }
    } catch (error) {
      message.error((error as Error).message)
    } finally {
      setIntegrationBusy(false)
    }
  }
  const handlePublish = async () => {
    if (!workflowDetail) return
    setIntegrationBusy(true)
    try {
      const result = await publishWorkflow(workflowDetail.id)
      setPublishResult(result)
      if (result.status === 'submitted') message.success('发布包已提交到外部发布网关')
      else if (result.status === 'manual_required') message.warning('未配置发布网关，已生成本机发布包')
      else message.warning(result.reason || `发布状态：${result.status}`)
    } catch (error) {
      message.error((error as Error).message)
    } finally {
      setIntegrationBusy(false)
    }
  }
  const importMarketCsv = async (file: File, index: 0 | 1) => {
    if (!file.name.toLowerCase().endsWith('.csv')) { message.warning('市场对比目前只接受 CSV'); return }
    try {
      const draft = await readMarketCsv(file)
      setMarketDrafts(current => {
        const next = [...current] as [MarketCsvDraft | null, MarketCsvDraft | null]
        next[index] = draft
        return next
      })
      setMarketError(null)
      setMarketResult(null)
      message.success(`已读取 ${file.name}：${draft.rows.length} 行`)
    } catch (error) {
      message.error((error as Error).message)
    }
  }
  const submitMarketComparison = async () => {
    if (!marketCategory.trim()) { message.warning('请填写对比类目'); return }
    if (!marketNames[0].trim() || !marketNames[1].trim()) { message.warning('请填写两组名称'); return }
    if (!marketDrafts[0] || !marketDrafts[1]) { message.warning('请分别上传两组 CSV'); return }
    setMarketLoading(true)
    setMarketError(null)
    try {
      const result = await runMarketComparison({
        pack_id: packId,
        platform: marketPlatform,
        category: marketCategory.trim(),
        source_note: marketSourceNote.trim(),
        segments: [
          { name: marketNames[0].trim(), file_name: marketDrafts[0].fileName, headers: marketDrafts[0].headers, rows: marketDrafts[0].rows },
          { name: marketNames[1].trim(), file_name: marketDrafts[1].fileName, headers: marketDrafts[1].headers, rows: marketDrafts[1].rows },
        ],
      })
      setMarketResult(result)
      void loadApprovals('pending')
      message.success('市场对比完成，结论已进入审批队列')
    } catch (error) {
      setMarketError((error as Error).message)
      message.error((error as Error).message)
    } finally {
      setMarketLoading(false)
    }
  }
  const loadApprovals = async (status = 'pending') => {
    setApprovalsLoading(true)
    try {
      setApprovals(await fetchApprovals(status))
    } catch {
      setApprovals([])
    } finally {
      setApprovalsLoading(false)
    }
  }
  const handleApprovalDecision = async (approval: ApprovalItem, decision: 'approved' | 'rejected') => {
    setApprovalBusy(true)
    try {
      const decided = await decideApproval(approval.id, decision, approvalComments[approval.id] ?? '')
      message.success(decision === 'approved' ? '已通过审批' : '已拒绝审批')
      if (listingResult?.workflow_id === decided.workflow.id) {
        setListingResult(current => {
          if (!current) return current
          const next = { ...current, approval_status: decided.workflow.status }
          localStorage.setItem(LISTING_RESULT_KEY, JSON.stringify(next))
          return next
        })
      }
      await loadApprovals('pending')
      if (workflowDetailOpen && workflowDetail?.id === approval.workflow_id) {
        setWorkflowDetail(await fetchWorkflow(approval.workflow_id))
      }
    } catch (error) {
      message.error((error as Error).message)
    } finally {
      setApprovalBusy(false)
    }
  }
  const handleBatchApproval = async (decision: 'approved' | 'rejected') => {
    if (!approvals.length) return
    setApprovalBusy(true)
    try {
      const result = await decideApprovalBatch(approvals.map(item => item.id), decision, batchComment)
      message.success(`${decision === 'approved' ? '已批量通过' : '已批量拒绝'} ${result.decided.length} 项${result.missing.length ? `，${result.missing.length} 项已不存在` : ''}`)
      if (listingResult?.workflow_id) {
        try {
          const updated = await fetchWorkflow(listingResult.workflow_id)
          setListingResult(current => {
            if (!current) return current
            const next = { ...current, approval_status: updated.status }
            localStorage.setItem(LISTING_RESULT_KEY, JSON.stringify(next))
            return next
          })
        } catch { /* 工作流状态刷新失败不影响审批队列 */ }
      }
      await loadApprovals('pending')
      if (workflowDetailOpen && workflowDetail) {
        setWorkflowDetail(await fetchWorkflow(workflowDetail.id))
      }
    } catch (error) {
      message.error((error as Error).message)
    } finally {
      setApprovalBusy(false)
    }
  }
  const openWorkflowDetail = async (workflowId: string) => {
    setWorkflowDetailOpen(true)
    setPublishResult(null)
    setWorkflowDetailLoading(true)
    try {
      setWorkflowDetail(await fetchWorkflow(workflowId))
    } catch (error) {
      setWorkflowDetail(null)
      message.error((error as Error).message)
    } finally {
      setWorkflowDetailLoading(false)
    }
  }
  const loadReviewWorkflows = async () => {
    try {
      const list = (await fetchWorkflows('listing', 30)).filter(item => (item.result?.pack_id ?? 'apparel') === packId)
      setReviewWorkflows(list)
      setReviewWorkflowId(current => {
        if (current && list.some(item => item.id === current)) return current
        if (listingResult?.workflow_id && list.some(item => item.id === listingResult.workflow_id)) return listingResult.workflow_id
        return list[0]?.id ?? ''
      })
    } catch {
      setReviewWorkflows([])
    }
  }
  const submitReview = async () => {
    if (!reviewWorkflowId) { message.warning('先选择一条上新方案'); return }
    const units = Number(reviewUnits)
    if (reviewUnits.trim() === '' || !Number.isFinite(units) || units < 0) { message.warning('请输入非负的实际销量'); return }
    const ratePercent = Number(reviewReturnRate)
    if (reviewReturnRate.trim() === '' || !Number.isFinite(ratePercent) || ratePercent < 0 || ratePercent > 100) { message.warning('请输入 0-100 的退货率'); return }
    const rating = reviewRating.trim() ? Number(reviewRating) : null
    if (rating !== null && (!Number.isFinite(rating) || rating < 0 || rating > 5)) { message.warning('评分需在 0-5 之间'); return }
    setReviewLoading(true)
    setReviewError(null)
    try {
      const result = await runPostLaunchReview({
        workflow_id: reviewWorkflowId,
        actual_units_sold: units,
        actual_return_rate: ratePercent / 100,
        actual_rating: rating,
        period_days: 30,
        notes: reviewNotes,
      })
      setReviewResult(result)
      void loadApprovals('pending')
      message.success('上线复盘完成，规则建议待人工审批')
    } catch (error) {
      const detail = (error as Error).message
      setReviewError(detail)
      message.error(`上线复盘失败：${detail}`)
    } finally {
      setReviewLoading(false)
    }
  }

  useEffect(() => {
    if (user.role === 'manager' || user.role === 'admin') void loadApprovals('pending')
  }, [user.role])
  useEffect(() => {
    if (user.role === 'manager' || user.role === 'admin') void loadIntegrationStatus()
  }, [page, user.role])
  useEffect(() => {
    if (page === 'home') { void loadMyReminders(); void loadHandoffs() }
    if (page === 'management') { void loadMyReminders(); void loadManagement() }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [page, user.role])
  useEffect(() => {
    if (page !== 'more' || (user.role !== 'manager' && user.role !== 'admin')) return
    void fetchCompetitorSnapshots().then(setCompetitorSnapshots).catch(() => setCompetitorSnapshots([]))
  }, [page, user.role])
  useEffect(() => { if (page === 'approvals') void loadApprovals('pending') }, [page])
  useEffect(() => { if (page === 'review') void loadReviewWorkflows() }, [page, packId])

  const activeThread = threads.find(thread => thread.id === activeThreadId) ?? null
  const isConversationPage = isDomainPage(page)
  const currentProduct = (() => {
    if (listingResult) return { name: listingResult.product_name || listingResult.sku || '', sku: listingResult.sku || '' }
    const rows = Array.isArray(selectionResult?.report?.conclusions) ? selectionResult.report.conclusions as Record<string, any>[] : []
    const row = rows.find(item => item.verdict === 'recommend') ?? rows[0]
    if (!row) return null
    const name = String(row.product_name || row.sku || '').trim()
    const sku = String(row.sku || '').trim()
    return name || sku ? { name: name || sku, sku } : null
  })()
  const showTabs = page === 'selection' || page === 'listing'
  const visibleTabItems = (user.role === 'operator' || user.role === 'listing')
    ? tabItems.filter(item => item.id === 'chat' || item.id === 'result')
    : tabItems
  const selectionConclusions = Array.isArray(selectionResult?.report?.conclusions) ? selectionResult.report.conclusions as Record<string, any>[] : []
  const effectiveListingSku = selectionConclusions.some(row => String(row.sku) === listingSku)
    ? listingSku
    : String((selectionConclusions.find(row => row.verdict === 'recommend') ?? selectionConclusions[0])?.sku ?? '')
  const agentTitle = page === 'selection' ? '选品分析 Agent' : page === 'listing' ? '商品上新 Agent' : page === 'voice' ? '客服问题归因 Agent' : '通用运营 Agent'
  const contextTag = page === 'listing' ? (listingResult ? '上新方案已接入' : `${channel} · 上新准备`) : page === 'voice' ? (feedbackItems.length ? '客服样本已接入' : '评价 / 退货 / 咨询') : page === 'selection' ? (selectionResult ? '选品结果已接入' : '资料 / 财务 / 风险') : '运营通用问题'
  const placeholder = page === 'listing' ? '例如：上架淘宝还缺哪些资料？' : page === 'voice' ? '例如：这些评价和退货记录反映了什么问题？' : page === 'selection' ? '例如：帮我分析这批商品的经营空间和风险' : '问一个电商运营问题，或粘贴数据让我分析…'
  const emptyHint = page === 'selection'
    ? '上传资料后，可以问我商品的经营空间、风险或待确认项；也可以直接描述商品和价格。'
    : page === 'listing'
      ? '确认材料清单后，可以问我缺项、渠道准备度或上新排期。上传资料后我会先整理候选字段。'
      : page === 'voice'
        ? '在“更多”里导入客服 CSV 后，可以问我评价、退货和咨询里最集中的主题。'
        : '问一个电商运营问题；没有数据时我会先追问，不会编造数值。'
  const examplePrompts = page === 'listing'
    ? ['上新资料还缺什么？', '哪些项目需要我优先确认？']
    : page === 'voice'
      ? ['评价、退货和咨询里最集中的问题是什么？', '哪些原文支持这个问题判断？']
      : page === 'selection'
        ? ['帮我分析这批商品的经营空间', '哪些风险需要先确认？']
        : ['电商运营怎么做复盘？', '怎么设计上新检查清单？']
  const headerTitle = isConversationPage && activeThread ? activeThread.title : pageLabels[page]
  const sourceRows = materials.map((item, index) => ({ key: item.id ?? `${item.name}-${index}`, name: item.name, source: item.source, detail: item.detail, state: item.state, product: item.product_id ?? 'SKU-A' }))

  const renderMaterialCard = () => (
    <Card className="ops-panel" size="small" title="材料清单" extra={<Tag>{confirmed ? '已确认' : '待确认'}</Tag>}>
      <p className="ops-muted">上传 TXT、MD、CSV 资料生成字段候选；确认清单后再分析渠道准备情况。</p>
      <div className="ops-import-row">
        <Select size="small" value={channel} options={['淘宝', '京东'].map(value => ({ value, label: value }))} onChange={value => { setChannel(value); setAnalysis(false) }} aria-label="目标渠道" />
        <Button size="small" onClick={() => inputRef.current?.click()}>上传资料</Button>
        <Button size="small" disabled={!materials.length || confirmed} onClick={() => { setConfirmed(true); setAnalysis(false); message.success('材料清单已确认，可以开始分析') }}>确认清单</Button>
        <Button size="small" type="primary" disabled={!materials.length || !confirmed} onClick={runListingAnalysis}>分析材料</Button>
      </div>
      {materials.length ? <div className="ops-materials">{materials.map((item, index) => <Material key={item.id ?? `${item.name}-${index}`} item={item} onChange={patch => updateMaterial(index, patch)} />)}</div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无材料，请上传资料" />}
      {analysis && <div className="ops-analysis">
        <b>{channel}准备摘要</b>
        <p>{materials.filter(item => item.state === '缺失').length} 项缺失、{materials.filter(item => item.state === '待确认').length} 项待确认。请先补齐缺失项并确认待确认内容，再进入渠道上架准备。</p>
        <Button size="small" onClick={() => addTask(`${channel}上新资料准备：补齐 ${materials.filter(item => item.state === '缺失').length} 项缺失、确认 ${materials.filter(item => item.state === '待确认').length} 项待确认`, '商品上新')}>把检查项加入任务</Button>
      </div>}
    </Card>
  )

  const renderTaskCard = () => (
    <Card className="ops-panel" size="small" title="共享任务" extra={<Tag>{tasks.filter(task => task.status === '待处理').length} 项待处理</Tag>}>
      <TaskList tasks={tasks} onComplete={completeTask} />
    </Card>
  )

  const renderFeedbackCard = () => (
    <Card className="ops-panel" size="small" title="客服样本" extra={<Tag>{feedbackItems.length} 条</Tag>}>
      <p className="ops-muted">导入评价、退货原因或咨询记录 CSV；文本列和可选 ID 列可在预览中映射，常见敏感信息先在浏览器端脱敏。</p>
      <div className="ops-import-row">
        <Select size="small" value={importKind} options={['商品评价', '退货原因', '咨询记录'].map(value => ({ value, label: value }))} onChange={value => setImportKind(value)} aria-label="客服样本类型" />
        <Button size="small" onClick={() => feedbackFileRef.current?.click()}>导入 CSV</Button>
        <Segmented size="small" value={feedbackFilter} options={['全部', '商品评价', '退货原因', '咨询记录']} onChange={value => { setFeedbackFilter(value); setVoiceResult(null) }} />
        <Button size="small" type="primary" disabled={!feedbackItems.length || !backendReady} onClick={() => void runVoiceAnalysis()}>分析主题</Button>
      </div>
      {visibleFeedback.length ? <div>{visibleFeedback.slice(0, 8).map(item => <div className="ops-run" key={`${item.id}-${item.text}`}><Tag>{item.kind}</Tag><span>{item.text}</span><small>{item.id}</small></div>)}</div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无客服样本" />}
      {voiceResult && <div className="ops-themes">
        <b>主题归因 · {voiceResult.sample_count} 条样本</b>
        {voiceResult.themes.map(theme => <div className="ops-theme" key={theme.name}>
          <div><b>{theme.name}</b><Button size="small" onClick={() => addTask(`客服主题跟进：${theme.name}`, '客服问题归因')}>加入任务</Button></div>
          <Tag>{theme.count} 条</Tag>
          {theme.evidence.slice(0, 3).map(item => <blockquote key={`${item.id}-${item.text}`}>{item.text}<small>{item.kind} · {item.id}</small></blockquote>)}
        </div>)}
      </div>}
    </Card>
  )

  const renderRunsList = (title: string, list: AgentRun[]) => (
    <Card className="ops-panel" size="small" title={title} extra={<Tag>{list.length} 条</Tag>}>
      {list.length ? <div>{list.slice(0, 20).map(run => <div className="ops-run" key={run.id}><Tag>{run.agent}</Tag><span>{run.summary}</span><small>{new Date(run.created_at).toLocaleString()}</small></div>)}</div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无运行记录" />}
    </Card>
  )

  const renderGuideCard = (title: string, tag: string, items: { title: string; desc: string }[]) => (
    <Card className="ops-panel" size="small" title={title} extra={<Tag>{tag}</Tag>}>
      <div className="wb-guide-grid">
        {items.map((item, index) => <div className="wb-guide-item" key={index}>
          <span className="wb-guide-index">{String(index + 1).padStart(2, '0')}</span>
          <b>{item.title}</b>
          <p>{item.desc}</p>
        </div>)}
      </div>
    </Card>
  )

  const renderSelectionSteps = () => {
    if (page !== 'selection' || user.role !== 'operator') return null
    const stepState = (done: boolean, active: boolean) => done ? 'done' : active ? 'active' : 'pending'
    return <Card className="ops-panel wb-task-guide" size="small" title="运营任务进度" extra={<Tag>{selectionConfirmed ? '已确认，等待主决策' : selectionResult ? '待确认' : selectionLoading ? '分析中' : '待运行'}</Tag>}>
      <p className="wb-note">运营只负责把品判断清楚并确认结论；选品审批通过后系统自动交接到上新工作台。</p>
      <div className="wb-task-steps">
        <div className={`wb-task-step ${stepState(materials.length > 0, materials.length === 0)}`}>
          <span>1</span><div><b>准备资料</b><small>{materials.length} 份材料 · 可上传或使用行业样例</small></div>
          <Button size="small" onClick={() => { setTab('chat'); inputRef.current?.click() }}>上传资料</Button>
        </div>
        <div className={`wb-task-step ${stepState(!!selectionResult, !selectionResult && !selectionLoading)}`}>
          <span>2</span><div><b>运行选品分析</b><small>{selectionLoading ? 'Agent 正在分析…' : selectionResult ? '结果已生成' : '输出结论、风险、缺口和图表'}</small></div>
          <Button size="small" type={!selectionResult ? 'primary' : 'default'} loading={selectionLoading} onClick={() => void runSelectionPipeline()}>运行分析</Button>
        </div>
        <div className={`wb-task-step ${stepState(selectionConfirmed, !!selectionResult && !selectionConfirmed)}`}>
          <span>3</span><div><b>确认选品结论</b><small>{selectionConfirmed ? '运营已确认' : '确认后主决策才能审批'}</small></div>
          <Button size="small" disabled={!selectionResult || selectionConfirmed} onClick={() => { setTab('result'); void confirmCurrentSelection() }}>确认结论</Button>
        </div>
        <div className={`wb-task-step ${stepState(false, selectionConfirmed)}`}>
          <span>4</span><div><b>主决策审批并交接</b><small>审批通过后自动生成上新任务</small></div>
          <Button size="small" disabled={!selectionConfirmed} onClick={() => { setPage('workspace') }}>查看我的任务</Button>
        </div>
      </div>
    </Card>
  }

  const renderConversation = () => (
    <section className="ops-ask-panel ops-domain-chat wb-chat">
      <div className="ops-ask-head"><div><b>{agentTitle}</b><span>{page === 'selection' && selectionResult ? '已接入当前选品结果、材料和任务；回答会引用指标、风险和证据。' : page === 'listing' && listingResult ? '已接入当前上新方案和选品结论；可以继续追问缺口或下一步。' : '回答基于你提供的问题和资料；缺少数据时 Agent 会先追问。'}</span></div><div className="wb-chat-head-actions"><Tag>{contextTag}</Tag>{page === 'selection' && user.role !== 'operator' && <Button size="small" loading={selectionLoading} onClick={() => void runSelectionPipeline()}>{selectionResult ? '重新运行选品分析' : '运行选品分析'}</Button>}{page === 'listing' && <Button size="small" loading={listingLoading} onClick={() => void runListingPipeline()}>{listingResult ? '重新生成上新方案' : '生成上新方案'}</Button>}{page === 'listing' && listingLoading && <Tag>{listingProgress || '编排中'}</Tag>}{page === 'listing' && listingLoading && listingWorkflowId && <><Button size="small" loading={workflowControlBusy} onClick={() => void handleListingControl(listingPaused ? 'resume' : 'pause')}>{listingPaused ? '恢复' : '暂停'}</Button><Button size="small" danger onClick={() => void handleListingControl('takeover')}>人工接管</Button></>}</div></div>
      {opsChat.length ? (
        <div className="ops-chat-history" ref={chatHistoryRef} role="log" aria-live="polite" aria-relevant="additions">
          {opsChat.map((item, index) => <div key={index} className={`ops-chat-message ${item.role}`}>
            {item.role === 'agent' && <b>{agentTitle}</b>}
            {item.role === 'agent' ? <Suspense fallback={<p className="wb-chat-markdown-fallback">{item.text}</p>}><ChatMarkdown text={item.text} /></Suspense> : <p>{item.text}</p>}
            {item.role === 'agent' && item.actions?.length ? <div className="ops-chat-actions">{item.actions.map(action => <Button key={action.type} size="small" title={action.description} loading={opsActionBusy === action.type} disabled={Boolean(opsActionBusy) && opsActionBusy !== action.type} onClick={() => void handleOpsAction(action)}>{action.label}</Button>)}</div> : null}
            {item.role === 'agent' && <div className="wb-chat-message-actions"><Button size="small" type="text" onClick={() => copyOpsText(item.text)}><AppIcon name="copy" size={14} /><span>复制</span></Button>{index === opsChat.length - 1 && /^暂时无法完成真实模型分析/.test(item.text) && <Button size="small" type="text" onClick={retryLastOpsMessage}>重试</Button>}</div>}
          </div>)}
          {opsChatLoading && <div className="ops-chat-message agent wb-chat-typing" role="status" aria-live="polite"><b>{agentTitle}</b><span className="wb-typing-dots" aria-label="正在思考"><i /><i /><i /></span></div>}
        </div>
      ) : (page === 'selection' && user.role === 'operator') ? (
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
            <span className="wb-hero-eyebrow">AI OPERATIONS WORKBENCH · {activePack?.name ?? '服装电商'}</span>
            <h2>{page === 'listing' ? '把上新准备度，变成一份可审批的方案。' : '把零散资料，变成一份可审批的选品结论。'}</h2>
            <p>{page === 'listing' ? '清单、内容、合规、任务和成本一次串联；先看证据，再让人拍板。' : '从竞品卡、评论、价格、报价到财务与风险，Agent 负责分析，人负责决策。'}</p>
            <div className="wb-hero-actions">
              {page === 'selection' ? <>
                <Button type="primary" loading={selectionLoading} onClick={() => void runSelectionPipeline()}>运行选品分析</Button>
                <Button className="wb-hero-ghost" onClick={() => openPage('market')}>上传平台 CSV 对比</Button>
                <Button className="wb-hero-ghost" onClick={() => openPage('workspace')}>我的任务</Button>
              </> : <>
                <Button type="primary" loading={listingLoading} onClick={() => void runListingPipeline()}>生成上新方案</Button>
                <Button className="wb-hero-ghost" onClick={() => user.role === 'listing' ? setPage('home') : openPage('selection')}>{user.role === 'listing' ? '返回工作台' : '回到选品分析'}</Button>
                <Button className="wb-hero-ghost" onClick={() => user.role === 'listing' ? openPage('workspace') : openPage('market')}>{user.role === 'listing' ? '我的任务' : '市场对比'}</Button>
              </>}
            </div>
            <div className="wb-hero-chips"><span className="wb-hero-chip">证据链</span><span className="wb-hero-chip">人工审批</span><span className="wb-hero-chip">成本可见</span><span className="wb-hero-chip">步骤回放</span></div>
          </div>
        </div>
      ) : (
        <div className="ops-chat-history"><div className="ops-chat-message agent"><b>{agentTitle}</b><p>{emptyHint}</p></div></div>
      )}
      <div className="ops-prompt-row wb-composer">
        {page === 'selection' && <Button type="text" title="上传资料" aria-label="上传资料" onClick={() => inputRef.current?.click()}><AppIcon name="plus" size={17} /></Button>}
        {page === 'listing' && <Button type="text" title="上传资料" aria-label="上传资料" onClick={() => inputRef.current?.click()}><AppIcon name="plus" size={17} /></Button>}
        {page === 'voice' && <Button type="text" title="导入客服 CSV" aria-label="导入客服 CSV" onClick={() => feedbackFileRef.current?.click()}><AppIcon name="plus" size={17} /></Button>}
        <Input.TextArea autoSize={{ minRows: 1, maxRows: 5 }} maxLength={4000} value={opsQuestion} onChange={event => setOpsQuestion(event.target.value)} onPressEnter={event => { if (!event.shiftKey) { event.preventDefault(); void askOpsAgent() } }} placeholder={placeholder} aria-label="向运营 Agent 提问" />
        <Tag className="wb-mode-tag">对话模式</Tag>
        <Button type="primary" disabled={opsChatLoading} onClick={() => void askOpsAgent()}><AppIcon name="send" size={16} /><span>发送</span></Button>
      </div>
      <div className="ops-example-prompts"><span>试试：</span>{examplePrompts.map(prompt => <button key={prompt} disabled={opsChatLoading} onClick={() => void askOpsAgent(prompt)}>{prompt}</button>)}</div>
      <div className="wb-statusline"><span><i className={`wb-status-dot ${backendReady ? '' : 'off'}`} />{backendReady ? '本机服务已连接' : '本机服务未连接'}</span><span>{llmMode ? `模型 ${llmMode}` : '模型待检测'}</span><span>{opsChat.length} 条消息</span></div>
    </section>
  )

  const renderSelectionResult = () => {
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
            <Button size="small" type={selectionResult ? 'default' : 'primary'} loading={selectionLoading} onClick={() => void runSelectionPipeline()}>{selectionResult ? '重新运行选品分析' : '运行选品分析'}</Button>
            {selectionResult && user.role === 'operator' && !selectionConfirmed && <Button size="small" type="primary" onClick={() => void confirmCurrentSelection()}>确认选品结论</Button>}
            {selectionResult && user.role === 'operator' && selectionConfirmed && <Tag color="green">已确认，等待主决策审批</Tag>}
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
            {sessionId && <div className="wb-report-links"><a href={`/api/sessions/${encodeURIComponent(sessionId)}/report.md`} target="_blank" rel="noreferrer">下载 Markdown 报告</a><a href={`/api/sessions/${encodeURIComponent(sessionId)}/report.pdf`} target="_blank" rel="noreferrer">下载 PDF</a><Button size="small" onClick={() => void openWorkflowDetail(`selection_${sessionId}`)}>查看工作流</Button><span className="wb-note">会话 {sessionId}</span></div>}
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
          <Card className="ops-panel" size="small" title="选品待办" extra={<><Tag>{todos.length} 条</Tag><Button size="small" onClick={addSelectionTodos}>把 P0/P1 待办加入任务</Button></>}>
            {todos.length ? <div>{todos.slice(0, 12).map((todo, index) => <div className="ops-run" key={`${String(todo.source_rule ?? 'todo')}-${index}`}><Tag>{String(todo.priority ?? 'P1')}</Tag><span>{String(todo.title ?? '')}</span><small>{String(todo.owner ?? '')} · {String(todo.due ?? '')}</small></div>)}</div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无选品待办" />}
          </Card>
        </>}
        <div className="ops-work-grid">{renderMaterialCard()}{renderTaskCard()}</div>
      </div>
    )
  }

  const renderListingResult = () => {
    const plan = listingResult?.plan
    const content = listingResult?.content
    const compliance = listingResult?.compliance
    const checklist = Array.isArray(plan?.checklist) ? plan.checklist : []
    const taskDrafts = Array.isArray(plan?.task_drafts) ? plan.task_drafts : []
    const statusColor = (status: string) => status === 'ready' || status === 'pass' ? 'green' : status === 'review' || status === 'warning' ? 'gold' : 'red'
    const statusLabel = (status: string) => ({ ready: '就绪', review: '待确认', missing: '缺失', pass: '通过', warning: '待核验', blocked: '阻断' } as Record<string, string>)[status] ?? status
    const complianceColor = compliance ? statusColor(compliance.status) : 'default'
    const readyCount = checklist.filter(item => item.status === 'ready').length
    const reviewCount = checklist.filter(item => item.status === 'review').length
    const missingCount = checklist.filter(item => item.status === 'missing').length
    const controls = (
      <Card className="ops-panel" size="small" title="上新工作流" extra={<Tag>Listing Planner → Content → Compliance</Tag>}>
        {selectionResult ? <div className="ops-import-row">
          <Select
            size="small"
            value={effectiveListingSku || undefined}
            placeholder="选择目标 SKU"
            options={selectionConclusions.map(row => ({ value: String(row.sku), label: `${String(row.sku)} · ${String(row.product_name ?? '')} · ${String(row.verdict_label ?? '')}` }))}
            onChange={value => setListingSku(value)}
            aria-label="目标 SKU"
          />
          <Select size="small" value={channel} options={['淘宝', '京东'].map(value => ({ value, label: value }))} onChange={value => { setChannel(value); setAnalysis(false) }} aria-label="目标渠道" />
          <Button size="small" type="primary" loading={listingLoading} onClick={() => void runListingPipeline()}>{listingResult ? '重新生成上新方案' : '生成上新方案'}</Button>
          {listingResult?.workflow_id && <Button size="small" onClick={() => void openWorkflowDetail(listingResult.workflow_id)}>查看工作流</Button>}
          <span className="wb-note">当前材料 {materials.length} 份 · 基于最近一次选品分析</span>
        </div> : <div className="wb-result-actions">
          <Button size="small" type="primary" onClick={() => { if (user.role === 'listing') setPage('home'); else setPage('management') }}>{user.role === 'listing' ? '返回工作台' : '查看管理总览'}</Button>
          <span className="wb-note">{user.role === 'listing' ? '请从工作台接手一个选品任务。' : '上新只能由上新岗从选品审批交接启动。'}</span>
        </div>}
        {listingError && <p className="wb-error">{listingError}</p>}
        {listingLoading && <p className="wb-note">协作中：{listingProgress || '正在启动 Agent…'}{listingWorkflowId ? ` · 工作流 ${listingWorkflowId}` : ''}</p>}
        {listingLoading && listingWorkflowId && <div className="wb-result-actions"><Button size="small" loading={workflowControlBusy} onClick={() => void handleListingControl(listingPaused ? 'resume' : 'pause')}>{listingPaused ? '恢复工作流' : '暂停工作流'}</Button><Button size="small" danger onClick={() => void handleListingControl('takeover')}>人工接管</Button></div>}
        <p className="wb-note">工作流会生成渠道检查清单、任务草案、内容草案和合规预审；结果为草案，发布前必须人工确认。</p>
      </Card>
    )
    const result = listingResult && plan && content && compliance ? (
      <>
        <Card className="ops-panel" size="small" title="上新方案" extra={<Tag color={complianceColor}>{statusLabel(compliance.status)}</Tag>}>
          <p className="wb-answer">{plan.summary}</p>
          <div className="wb-metric-grid">
            <div><small>准备度</small><strong>{plan.readiness_score}%</strong></div>
            <div><small>清单就绪</small><strong>{readyCount}</strong></div>
            <div><small>待确认</small><strong>{reviewCount}</strong></div>
            <div><small>缺失</small><strong>{missingCount}</strong></div>
            <div><small>合规</small><strong>{statusLabel(compliance.status)}</strong></div>
            <div><small>任务草案</small><strong>{taskDrafts.length}</strong></div>
          </div>
          <div className="wb-report-links"><span className="wb-note">SKU {listingResult.sku} · {listingResult.channel} · {listingResult.generated_at} · {listingResult.workflow_id}</span></div>
          <p className="wb-note">审批状态：{listingResult.approval_status === 'pending' ? '待人工确认' : listingResult.approval_status}；行业包：{packName(listingResult.pack_id)}；规则版本：{listingResult.rules_version}；规则来源：{listingResult.rules_meta?.name ?? '未标注'}（{listingResult.rules_meta?.official ? '已记录官方校验' : '未官方校验'}）；用量：{usageText(listingResult.usage)}。</p>
        </Card>
        <Card className="ops-panel" size="small" title="渠道检查清单" extra={<Tag>{listingResult.channel}</Tag>}>
          {checklist.length ? <div>{checklist.map(item => <div className="ops-run" key={item.key}><Tag color={statusColor(item.status)}>{statusLabel(item.status)}</Tag><span>{item.label} · {item.detail}</span><small>{item.owner} · {item.due}</small></div>)}</div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无检查项" />}
          {plan.gaps.length > 0 && <div className="wb-result-subsection"><b>资料缺口</b><ul className="wb-list">{plan.gaps.map((gap, index) => <li key={index}>{gap}</li>)}</ul></div>}
          {plan.risk_notes.length > 0 && <div className="wb-result-subsection"><b>选品风险提示</b>{plan.risk_notes.map((note, index) => <div className="ops-run" key={index}><Tag color={riskColor(note.level)}>{note.level}</Tag><span>{note.rule} · {note.evidence}</span></div>)}</div>}
          {plan.schedule.length > 0 && <div className="wb-result-subsection"><b>建议排期</b><ul className="wb-list">{plan.schedule.map(item => <li key={item.day}>{item.day}：{item.action}（{item.owner}）</li>)}</ul></div>}
        </Card>
        <Card className="ops-panel" size="small" title="任务草案" extra={<><Tag>{taskDrafts.length} 条</Tag><Button size="small" onClick={addListingTasks}>加入共享任务</Button></>}>
          {taskDrafts.length ? <div>{taskDrafts.map((task, index) => <div className="ops-run" key={`${task.source}-${index}`}><Tag>{task.priority}</Tag><span>{task.title}</span><small>{task.owner} · {task.due} · {task.mode}</small></div>)}</div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无任务草案" />}
          <p className="wb-note">加入前请人工核对清单、合规结论和责任人。</p>
        </Card>
        <Card className="ops-panel" size="small" title="内容草案" extra={<Tag>{content.source}</Tag>}>
          <div className="wb-result-subsection"><b>标题</b><p className="wb-answer">{content.title}</p></div>
          <div className="wb-result-subsection"><b>卖点</b><ul className="wb-list">{content.selling_points.map((point, index) => <li key={index}>{point}</li>)}</ul></div>
          <div className="wb-result-subsection"><b>属性建议</b><div className="wb-attr-grid">{Object.entries(content.attributes).map(([key, value]) => <Tag key={key}>{key}：{value}</Tag>)}</div></div>
          <div className="wb-result-subsection"><b>主图 / 详情 brief</b><p className="wb-answer">{content.image_brief}</p></div>
          <div className="wb-result-subsection"><b>详情页结构</b><ol className="wb-list">{content.detail_outline.map((item, index) => <li key={index}>{item}</li>)}</ol></div>
          {content.claims.length > 0 && <div className="wb-result-subsection"><b>待核验宣称</b><ul className="wb-list">{content.claims.map((claim, index) => <li key={index}>{claim}</li>)}</ul></div>}
        </Card>
        <Card className="ops-panel" size="small" title="合规预审" extra={<Tag color={complianceColor}>{statusLabel(compliance.status)}</Tag>}>
          <p className="wb-answer">{compliance.summary}</p>
          {compliance.issues.length ? <div className="wb-result-subsection">{compliance.issues.map((issue, index) => <div className="ops-run" key={index}><Tag color={issue.severity === 'blocking' ? 'red' : 'gold'}>{issue.severity === 'blocking' ? '阻断' : '待核验'}</Tag><span>{issue.message}{issue.term ? `（${issue.term}）` : ''}</span><small>{issue.field} · {issue.suggestion}</small></div>)}</div> : <div className="wb-result-subsection"><p className="wb-note">未发现阻断项；仍需人工最终审批。</p></div>}
          <p className="wb-note">{compliance.disclaimer}</p>
        </Card>
      </>
    ) : null

    return (
      <div className="wb-page-stack">
        {controls}
        {result}
        <div className="ops-work-grid">{renderMaterialCard()}{renderTaskCard()}</div>
      </div>
    )
  }

  const renderResult = () => {
    if (page === 'selection') return renderSelectionResult()
    return renderListingResult()
  }

  const renderEvidence = () => {
    const report = selectionResult?.report ?? {}
    const findings = Array.isArray(report.findings) ? report.findings as Record<string, any>[] : []
    const dataGaps = Array.isArray(report.data_gaps) ? report.data_gaps as unknown[] : []
    const conclusions = Array.isArray(report.conclusions) ? report.conclusions as Record<string, any>[] : []
    return (
      <div className="wb-page-stack">
        {page === 'selection' && selectionResult && <>
          <Card className="ops-panel" size="small" title="结论依据" extra={<Tag>{conclusions.length} 条</Tag>}>
            {conclusions.length ? <div>{conclusions.map((row, index) => <div className="ops-run" key={`${String(row.sku ?? index)}`}><Tag>{String(row.verdict_label ?? row.verdict ?? '—')}</Tag><span>{String(row.sku ?? '—')} · {String(row.reason ?? '')}</span><small>{String(row.risk_level ?? '')}</small></div>)}</div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无结论依据" />}
          </Card>
          <Card className="ops-panel" size="small" title="风险证据" extra={<Tag>{findings.length} 条</Tag>}>
            {findings.length ? <div>{findings.map((finding, index) => <div className="ops-run" key={`${String(finding.rule_id ?? 'risk')}-${index}`}><Tag color={riskColor(finding.level)}>{String(finding.level ?? '—')}</Tag><span>{String(finding.rule_name ?? '')} · {String(finding.evidence ?? '')}</span><small>{Array.isArray(finding.ref_ids) ? finding.ref_ids.join(' / ') : ''}</small></div>)}</div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无风险证据" />}
          </Card>
          <Card className="ops-panel" size="small" title="数据缺口" extra={<Tag>{dataGaps.length} 项</Tag>}>
            {dataGaps.length ? <ul className="wb-list">{dataGaps.slice(0, 20).map((gap, index) => <li key={index}>{String(gap)}</li>)}</ul> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无数据缺口" />}
          </Card>
        </>}
        {page === 'listing' && listingResult && <>
          <Card className="ops-panel" size="small" title="合规预审证据" extra={<Tag color={listingResult.compliance.status === 'blocked' ? 'red' : listingResult.compliance.status === 'warning' ? 'gold' : 'green'}>{listingResult.compliance.status}</Tag>}>
            {listingResult.compliance.issues.length ? <div>{listingResult.compliance.issues.map((issue, index) => <div className="ops-run" key={index}><Tag color={issue.severity === 'blocking' ? 'red' : 'gold'}>{issue.severity === 'blocking' ? '阻断' : '待核验'}</Tag><span>{issue.message}{issue.term ? `（${issue.term}）` : ''}</span><small>{issue.field} · {issue.suggestion}</small></div>)}</div> : <p className="wb-note">合规预审未发现阻断项。</p>}
            {listingResult.content.claims.length > 0 && <div className="wb-result-subsection"><b>待核验宣称</b><ul className="wb-list">{listingResult.content.claims.map((claim, index) => <li key={index}>{claim}</li>)}</ul></div>}
          </Card>
          <Card className="ops-panel" size="small" title="上新缺口与风险" extra={<Tag>{listingResult.plan.gaps.length} 项缺口</Tag>}>
            {listingResult.plan.gaps.length ? <ul className="wb-list">{listingResult.plan.gaps.map((gap, index) => <li key={index}>{gap}</li>)}</ul> : <p className="wb-note">当前清单没有资料缺口。</p>}
            {listingResult.plan.risk_notes.length > 0 && <div className="wb-result-subsection"><b>选品风险提示</b>{listingResult.plan.risk_notes.map((note, index) => <div className="ops-run" key={index}><Tag color={riskColor(note.level)}>{note.level}</Tag><span>{note.rule} · {note.evidence}</span></div>)}</div>}
          </Card>
        </>}
        <Card className="ops-panel" size="small" title="材料来源索引" extra={<Tag>{sourceRows.length} 个来源</Tag>}>
          {sourceRows.length ? <div>{sourceRows.map(row => <div className="ops-run" key={row.key}><Tag>{row.state}</Tag><span>{row.name} · {row.source}{row.detail ? ` · ${row.detail}` : ''}</span><small>{row.product}</small></div>)}</div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="上传资料后显示来源索引" />}
          <p className="wb-note">材料来源索引来自工作区；选品风险证据来自 report.findings，模型引用编号将在后续证据链中细化。</p>
        </Card>
      </div>
    )
  }

  const renderCollab = () => {
    const roles = ROLE_CARDS[page === 'listing' ? 'listing' : 'selection']
    return (
      <div className="wb-page-stack">
        <p className="wb-note">当前对话为单 Agent 对话模式；选品流水线与 Listing / Content / Compliance 三段上新工作流已接入。实时 handoff、审批队列和统一 workflow 状态仍待接入。</p>
        <div className="wb-role-grid">{roles.map(role => <Card className="ops-panel wb-role-card" size="small" key={role.name} title={role.name} extra={<Tag color={role.color}>{role.stage}</Tag>}>
          <p className="wb-role-role">{role.role}</p>
          <p className="ops-muted">{role.desc}</p>
          {role.tools && <small>{role.tools}</small>}
        </Card>)}</div>
      </div>
    )
  }

  const renderRunTab = () => {
    const list = page === 'selection' ? runs.filter(run => run.agent === '选品分析') : runs.filter(run => run.agent === '商品上新')
    const trace = selectionResult?.trace ?? []
    return (
      <div className="wb-page-stack">
        {page === 'listing' && listingResult && <Card className="ops-panel" size="small" title="上新工作流 Steps" extra={<Tag>{listingResult.steps.length} 步</Tag>}>
          {listingResult.steps.map((step, index) => <div className="ops-run" key={`${step.agent}-${index}`}><Tag color={step.status === 'blocked' ? 'red' : 'blue'}>{step.agent}</Tag><span>{step.summary}</span><small>{step.duration_ms}ms · {step.source}</small></div>)}
          <div className="wb-report-links"><a href={`/api/ops/listing/workflows/${encodeURIComponent(listingResult.workflow_id)}`} target="_blank" rel="noreferrer">查看工作流 JSON</a><span className="wb-note">审批状态：{listingResult.approval_status}</span></div>
        </Card>}
        {page === 'selection' && selectionResult && <Card className="ops-panel" size="small" title="选品流水线 Trace" extra={<Tag>{trace.length} 个事件</Tag>}>
          {trace.length ? <div>{trace.slice(0, 60).map((event, index) => {
            const detail = event.tool_name ? `${event.tool_name}${event.summary ? ` · ${event.summary}` : ''}` : (event.summary || event.type)
            const state = event.ok === false ? '失败' : typeof event.duration_ms === 'number' ? `${event.duration_ms}ms` : ''
            return <div className="ops-run" key={index}><Tag color={event.ok === false ? 'red' : undefined}>{event.type}</Tag><span>{detail}</span><small>{state}</small></div>
          })}</div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="本次运行没有 trace 事件" />}
          {selectionResult.sessionId && <div className="wb-report-links"><a href={`/api/sessions/${encodeURIComponent(selectionResult.sessionId)}`} target="_blank" rel="noreferrer">查看会话 JSON</a><a href={`/api/sessions/${encodeURIComponent(selectionResult.sessionId)}/report.md`} target="_blank" rel="noreferrer">下载 Markdown 报告</a></div>}
        </Card>}
        {renderRunsList('本模块运行记录', list)}
        <p className="wb-note">选品 trace 来自 /api/run SSE；上新步骤来自 Listing Planner / Content / Compliance 工作流。对话模式下仍只有摘要；选品/上新用量已接入。</p>
      </div>
    )
  }

  const renderWorkspace = () => (
    <div className="wb-page-stack">
      <Card className="ops-panel" size="small" title="当前商品" extra={<Tag>{currentProduct ? currentProduct.sku : '未添加'}</Tag>}>
        {currentProduct
          ? <p className="ops-muted">当前商品来自最近一次选品/上新结果：{currentProduct.name}（{currentProduct.sku}）。</p>
          : <p className="ops-muted">还没有当前商品。运行选品分析后会自动关联结论中的商品，不会使用行业包示例商品冒充。</p>}
        <div className="wb-workspace-summary">
          <div><small>材料</small><strong>{materials.length}</strong></div>
          <div><small>待处理任务</small><strong>{tasks.filter(task => task.status === '待处理').length}</strong></div>
          <div><small>运行记录</small><strong>{runs.length}</strong></div>
        </div>
        {selectionResult && <div className="wb-workspace-latest"><div><small>最近选品分析 · {selectionResult.inputLabel}</small><b>{selectionResult.report?.metrics?.sku_count ?? 0} 个 SKU · {selectionResult.report?.metrics?.risk_total ?? 0} 条风险</b></div><Button size="small" onClick={() => { setPage('selection'); setTab('result') }}>查看结果</Button></div>}
        {listingResult && <div className="wb-workspace-latest"><div><small>最近上新方案 · {listingResult.sku} · {listingResult.channel}</small><b>准备度 {listingResult.plan.readiness_score}% · 合规 {listingResult.compliance.status}</b></div><Button size="small" onClick={() => { setPage('listing'); setTab('result') }}>查看方案</Button></div>}
      </Card>
      <div className="ops-work-grid">{renderMaterialCard()}{renderTaskCard()}</div>
      {renderRunsList('最近运行', runs.slice(0, 4))}
    </div>
  )

  const renderMore = () => {
    const canManageConnectors = user.role === 'manager' || user.role === 'admin'
    const canOperateConnectors = user.permissions.includes('connector:manage')
    const canUsePrototypes = user.role === 'operator' || user.role === 'listing'
    return (
    <div className="wb-page-stack">
      <Card className="ops-panel" size="small" title="后续路线" extra={<Tag>Roadmap</Tag>}>
        <div className="wb-roadmap">{ROADMAP.map(item => <div className="wb-roadmap-item" key={item.name}><b>{item.name}</b><Tag>{item.stage}</Tag><p>{item.desc}</p></div>)}</div>
      </Card>
      {canManageConnectors && <Card className="ops-panel" size="small" title="外部连接器" extra={<Button size="small" onClick={() => void loadIntegrationStatus()}>刷新状态</Button>}>
        <p className="wb-note">默认关闭。配置 PUBLISH_WEBHOOK_URL / CUSTOMER_FEED_URL / COMPETITOR_FEED_URL 后由本机主动调用；真实平台发布需平台或网关凭证。</p>
        <div className="wb-experiment-grid">
          <div className="wb-experiment"><b>发布网关</b><p>{integrationStatus?.publish.description ?? '状态加载中…'}</p><Tag color={integrationStatus?.publish.configured ? 'green' : 'gold'}>{integrationStatus?.publish.configured ? '已配置' : '手动发布包'}</Tag></div>
          <div className="wb-experiment"><b>客服数据 feed</b><p>{integrationStatus?.customer_feedback.description ?? '状态加载中…'}</p><Tag color={integrationStatus?.customer_feedback.configured ? 'green' : 'gold'}>{integrationStatus?.customer_feedback.configured ? '已配置' : '未配置'}</Tag></div>
          <div className="wb-experiment"><b>竞品 feed</b><p>{integrationStatus?.competitor.description ?? '状态加载中…'}</p><Tag color={integrationStatus?.competitor.configured ? 'green' : 'gold'}>{integrationStatus?.competitor.configured ? '已配置' : '未配置'}</Tag></div>
        </div>
        {canOperateConnectors && <div className="wb-result-actions">
          <Button size="small" loading={integrationBusy} onClick={() => void handleCustomerSync()}>同步客服样本</Button>
          <Button size="small" loading={integrationBusy} onClick={() => void handleCompetitorSync()}>同步竞品快照</Button>
        </div>}
        {competitorSnapshots.length > 0 && <div className="wb-table-wrap"><table className="wb-table"><thead><tr><th>SKU</th><th>商品</th><th>价格</th><th>评分</th><th>评价数</th><th>来源</th></tr></thead><tbody>{competitorSnapshots.slice(0, 10).map(item => <tr key={String(item.id)}><td>{item.sku || '—'}</td><td>{item.name || '—'}</td><td>{item.price ?? '—'}</td><td>{item.rating ?? '—'}</td><td>{item.reviews_count ?? '—'}</td><td>{item.source || '—'}</td></tr>)}</tbody></table></div>}
      </Card>}
      {canUsePrototypes && <><Card className="ops-panel" size="small" title="实验入口" extra={<Tag>现有原型</Tag>}>
        <div className="wb-experiment-grid">
          <div className="wb-experiment"><b>客服问题归因</b><p>现有客服样本导入、脱敏和本机主题归因；作为后续独立 Agent 接入。</p><Button size="small" onClick={() => openPage('voice')}>打开原型</Button></div>
          <div className="wb-experiment"><b>通用运营问答</b><p>通用运营问题对话入口；不进入 MVP 主导航。</p><Button size="small" onClick={() => openPage('general')}>打开对话</Button></div>
        </div>
      </Card>
      {renderFeedbackCard()}</>}
    </div>
    )
  }

  const renderMarket = () => {
    const first = marketResult?.segments[0]
    const second = marketResult?.segments[1]
    const confidenceLabel = (value: string | undefined) => ({ high: '高', medium: '中', low: '低' }[value ?? ''] ?? value ?? '—')
    return (
      <div className="wb-page-stack">
        <Card className="ops-panel" size="small" title="平台导出 CSV 市场对比" extra={<a href={`/api/ops/market/template.csv?pack_id=${encodeURIComponent(packId)}`} download>下载 CSV 模板</a>}>
          <p className="wb-note">从淘宝生意参谋 / 京东商智导出两个关键词的商品列表 CSV，分别上传；系统只比较导入样本，不自动爬取平台，也不把商品数当成平台全量。</p>
          <div className="ops-import-row wb-market-form">
            <Select size="small" value={marketPlatform} options={['淘宝', '京东'].map(value => ({ value, label: value }))} onChange={value => setMarketPlatform(value)} aria-label="平台" />
            <Input size="small" value={marketCategory} onChange={event => setMarketCategory(event.target.value)} placeholder="对比类目，例如 牛仔裤" aria-label="对比类目" />
            <Input size="small" value={marketSourceNote} onChange={event => setMarketSourceNote(event.target.value)} placeholder="数据来源备注（可选），例如 生意参谋 2026-12-23" aria-label="数据来源备注" />
          </div>
          <div className="wb-market-grid">
            {[0, 1].map(index => {
              const draft = marketDrafts[index]
              return <div className="wb-market-segment" key={index}>
                <div className="wb-market-seg-head">
                  <Tag color={index === 0 ? 'blue' : 'purple'}>组 {index === 0 ? 'A' : 'B'}</Tag>
                  <Input size="small" value={marketNames[index]} onChange={event => setMarketNames(current => index === 0 ? [event.target.value, current[1]] : [current[0], event.target.value])} placeholder={`组 ${index === 0 ? 'A' : 'B'} 名称`} aria-label={`组 ${index === 0 ? 'A' : 'B'} 名称`} />
                </div>
                <div className="wb-result-actions">
                  <Button size="small" onClick={() => (index === 0 ? marketFileRefA : marketFileRefB).current?.click()}>选择组 {index === 0 ? 'A' : 'B'} CSV</Button>
                  {draft && <span className="wb-note">{draft.fileName} · {draft.rows.length} 行</span>}
                </div>
                {draft ? <div className="wb-market-preview"><small>识别表头：{draft.headers.join(' / ')}</small><div className="csv-table"><table><thead><tr>{draft.headers.map((header, col) => <th key={col}>{header || `列 ${col + 1}`}</th>)}</tr></thead><tbody>{draft.rows.slice(0, 2).map((row, rowIndex) => <tr key={rowIndex}>{draft.headers.map((_, col) => <td key={col}>{row[col] ?? ''}</td>)}</tr>)}</tbody></table></div></div> : <p className="wb-note">尚未上传 CSV。可先下载模板，或直接使用平台导出的商品列表文件。</p>}
              </div>
            })}
          </div>
          <div className="wb-result-actions">
            <Button size="small" type="primary" loading={marketLoading} disabled={!marketDrafts[0] || !marketDrafts[1]} onClick={() => void submitMarketComparison()}>一键对比</Button>
            <span className="wb-note">需要每组至少一个可解析的价格、销量、评分或评价数字段。</span>
          </div>
          {marketError && <p className="wb-error">{marketError}</p>}
        </Card>
        {marketLoading && <Card className="ops-panel" size="small"><Skeleton active paragraph={{ rows: 5 }} /></Card>}
        {!marketResult && !marketLoading && renderGuideCard('导入流程', '方案 C', [
          { title: '导出两组 CSV', desc: '从生意参谋或京东商智导出两个关键词/款式的商品列表。' },
          { title: '分别上传', desc: '填写组名，上传两份 CSV；系统自动识别价格、销量、评分、评价和退货率。' },
          { title: '对比并审批', desc: 'Market Analyst 生成推荐、指标、证据与限制，结论进入审批队列。' },
        ])}
        {marketResult && first && second && <>
          <Card className="ops-panel" size="small" title={`对比结论 · ${marketResult.category}`} extra={<Tag>{marketResult.platform}</Tag>}>
            <div className="wb-market-answer">
              <b>{marketResult.recommendation.segment ? `当前数据更支持：${marketResult.recommendation.segment}` : '当前数据：暂不明确'}</b>
              <Tag color={marketResult.recommendation.confidence === 'high' ? 'green' : marketResult.recommendation.confidence === 'medium' ? 'gold' : 'red'}>置信度 {confidenceLabel(marketResult.recommendation.confidence)}</Tag>
              <Tag>{marketResult.recommendation.summary_source}</Tag>
            </div>
            <p className="wb-answer">{marketResult.recommendation.summary}</p>
            <p className="wb-note">综合分：{first.name} {marketResult.scoring.first_score} vs {second.name} {marketResult.scoring.second_score}；数据来源：{marketResult.source_note || '平台导出 CSV'}；行业包：{packName(marketResult.pack_id)}；用量：{usageText(marketResult.usage)}。</p>
            <div className="wb-result-actions"><Button size="small" onClick={() => void openWorkflowDetail(marketResult.workflow_id)}>查看工作流</Button><span className="wb-note">审批状态：{marketResult.approval_status === 'pending' ? '待人工确认' : marketResult.approval_status}；工作流 {marketResult.workflow_id}</span></div>
          </Card>
          <Card className="ops-panel" size="small" title="指标对比" extra={<Tag>{marketResult.source_type}</Tag>}>
            <div className="wb-table-wrap"><table className="wb-table"><thead><tr><th>指标</th><th>{first.name}</th><th>{second.name}</th></tr></thead><tbody>
              <tr><td>可用样本 / 总行数</td><td>{first.usable_count} / {first.row_count}</td><td>{second.usable_count} / {second.row_count}</td></tr>
              <tr><td>价格中位数</td><td>{numText(first.metrics.price.median, 0)}</td><td>{numText(second.metrics.price.median, 0)}</td></tr>
              <tr><td>销量中位数</td><td>{numText(first.metrics.sales.median, 0)}</td><td>{numText(second.metrics.sales.median, 0)}</td></tr>
              <tr><td>平均评分</td><td>{numText(first.metrics.rating.avg, 2)}</td><td>{numText(second.metrics.rating.avg, 2)}</td></tr>
              <tr><td>评价数中位数</td><td>{numText(first.metrics.reviews.median, 0)}</td><td>{numText(second.metrics.reviews.median, 0)}</td></tr>
              <tr><td>平均退货率</td><td>{pctText(first.metrics.return_rate.avg)}</td><td>{pctText(second.metrics.return_rate.avg)}</td></tr>
              <tr><td>销量口径</td><td>{first.sales_metric === 'index' ? '交易指数' : first.sales_metric === 'actual' ? '销量' : '缺失'}</td><td>{second.sales_metric === 'index' ? '交易指数' : second.sales_metric === 'actual' ? '销量' : '缺失'}</td></tr>
            </tbody></table></div>
            <div className="wb-market-reasons"><b>比较依据</b>{marketResult.recommendation.reasons.map((reason, index) => <p key={index}>· {reason}</p>)}</div>
            <div className="wb-market-reasons"><b>数据缺口与限制</b>{marketResult.recommendation.limitations.map((item, index) => <p key={index}>· {item}</p>)}</div>
          </Card>
          <Card className="ops-panel" size="small" title="样本证据" extra={<Tag>{first.usable_count + second.usable_count} 条可用记录</Tag>}>
            <div className="wb-market-grid">
              {[first, second].map(segment => <div className="wb-market-segment" key={segment.name}>
                <b>{segment.name}</b><small>{segment.file_name} · {segment.usable_count} 条可用</small>
                <div className="wb-market-themes">{segment.review_themes.length ? segment.review_themes.slice(0, 6).map(theme => <Tag key={theme.theme}>{theme.theme} {theme.count}</Tag>) : <span className="wb-note">未提供评价内容，无法生成差评主题</span>}</div>
                {segment.top_products.slice(0, 3).map((product, index) => <div className="ops-run" key={index}><span>{product.title || '未命名商品'}<small>价格 {product.price ?? '—'} · 销量 {product.sales ?? '—'} · 评分 {product.rating ?? '—'}</small></span></div>)}
                <small>识别列：{Object.entries(segment.column_mapping).map(([field, header]) => `${field}→${header}`).join('，') || '未识别'}</small>
              </div>)}
            </div>
          </Card>
        </>}
      </div>
    )
  }

  const renderApprovals = () => {
    const visibleApprovals = approvals.filter(approval => matchesQuery([approval.title, approval.workflow_title, approval.workflow_type, approval.sku, approval.requested_by], approvalQuery))
    return (
    <div className="wb-page-stack">
      <Card className="ops-panel" size="small" title="人工审批队列" extra={<><Tag>{visibleApprovals.length} / {approvals.length} 待处理</Tag><Button size="small" onClick={() => void loadApprovals('pending')}>刷新</Button></>}>
        <p className="wb-note">这里汇总选品结论、上新计划、内容/合规和上线复盘的待审批项；审批动作写入工作流状态，不会自动发布。</p>
        <div className="wb-result-actions">
          <Input size="small" value={approvalQuery} onChange={event => setApprovalQuery(event.target.value)} prefix={<AppIcon name="selection" size={15} />} placeholder="搜索审批标题、SKU、类型或发起岗位" allowClear />
          <Input size="small" value={batchComment} onChange={event => setBatchComment(event.target.value)} placeholder="批量审批备注（可选）" aria-label="批量审批备注" />
          <Button size="small" type="primary" loading={approvalBusy} disabled={!approvals.length} onClick={() => void handleBatchApproval('approved')}>全部通过</Button>
          <Button size="small" danger loading={approvalBusy} disabled={!approvals.length} onClick={() => void handleBatchApproval('rejected')}>全部拒绝</Button>
        </div>
        {approvalsLoading ? <Skeleton active paragraph={{ rows: 4 }} /> : visibleApprovals.length ? visibleApprovals.map(approval => (
          <div className="wb-approval" key={approval.id}>
            <div className="wb-approval-head">
              <div><b>{approval.title}</b><small>{approval.workflow_title} · {approval.workflow_type} · {approval.sku || '—'} · {approval.channel || '—'} · 发起：{approval.requested_by || 'system'}</small></div>
              <Tag color="gold">{approval.status}</Tag>
            </div>
            <div className="wb-diff">
              {approval.diff?.kind === 'new' && <Tag>首次生成</Tag>}
              {approval.diff?.kind === 'update' && <Tag>重新生成</Tag>}
              {(approval.diff?.items ?? []).map((item, index) => <div className="wb-diff-item" key={`${approval.id}-${index}`}>
                <b>{item.field}</b><span><span className="wb-diff-before">{formatValue(item.before)}</span><span className="wb-diff-arrow">→</span><span>{formatValue(item.after)}</span></span>
              </div>)}
            </div>
            <div className="wb-result-actions">
              <Input size="small" value={approvalComments[approval.id] ?? ''} onChange={event => setApprovalComments(current => ({ ...current, [approval.id]: event.target.value }))} placeholder="审批备注（可选）" aria-label={`${approval.title}审批备注`} />
              <Button type="primary" size="small" loading={approvalBusy} onClick={() => void handleApprovalDecision(approval, 'approved')}>通过</Button>
              <Button danger size="small" loading={approvalBusy} onClick={() => void handleApprovalDecision(approval, 'rejected')}>拒绝</Button>
              <Button size="small" onClick={() => void openWorkflowDetail(approval.workflow_id)}>查看步骤</Button>
            </div>
          </div>
        )) : <Empty className="wb-empty-state" image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无待审批项">
          <p className="wb-note">运行选品分析、生成上新方案或完成上线复盘后，审批项会出现在这里。</p>
          <div className="wb-empty-actions">
            <Button size="small" type="primary" onClick={() => { setPage('selection'); setTab('result') }}>去运行选品分析</Button>
            <Button size="small" onClick={() => { setPage('listing'); setTab('result') }}>去生成上新方案</Button>
          </div>
        </Empty>}
      </Card>
      {renderGuideCard('审批流', 'HITL', [
        { title: 'Agent 生成草案', desc: '选品结论、上新方案、内容合规或复盘建议先形成待审批项。' },
        { title: '人工查看 diff', desc: '对比字段变化、证据和限制，确认哪些内容值得进入下一步。' },
        { title: '通过或拒绝', desc: '审批写入工作流状态；不会自动发布，也不会自动修改规则。' },
      ])}
    </div>
    )
  }

  const renderReview = () => (
    <div className="wb-page-stack">
      <Card className="ops-panel" size="small" title="上线复盘" extra={<Tag>Review Analyst</Tag>}>
        <p className="wb-note">选择一条已生成的上新方案，输入实际销量、退货率和评分；复盘会对比选品基线并生成规则建议。建议只进入审批队列，不自动修改规则。</p>
        {reviewWorkflows.length ? <div className="ops-import-row">
          <Select size="small" value={reviewWorkflowId || undefined} placeholder="选择上新方案" options={reviewWorkflows.map(item => ({ value: item.id, label: `${item.title} · ${item.sku || '—'} · ${item.channel || '—'} · ${item.status}` }))} onChange={value => setReviewWorkflowId(value)} aria-label="选择复盘的上新方案" />
          <Input size="small" type="number" min={0} value={reviewUnits} onChange={event => setReviewUnits(event.target.value)} placeholder="实际销量（30 天）" aria-label="实际销量" />
          <Input size="small" type="number" min={0} max={100} value={reviewReturnRate} onChange={event => setReviewReturnRate(event.target.value)} placeholder="实际退货率 %" aria-label="实际退货率" />
          <Input size="small" type="number" min={0} max={5} step={0.1} value={reviewRating} onChange={event => setReviewRating(event.target.value)} placeholder="实际评分 0-5" aria-label="实际评分" />
          <Input size="small" value={reviewNotes} onChange={event => setReviewNotes(event.target.value)} placeholder="备注（可选）" aria-label="复盘备注" />
          <Button size="small" type="primary" loading={reviewLoading} onClick={() => void submitReview()}>生成复盘</Button>
        </div> : <div className="wb-result-actions"><Button size="small" type="primary" onClick={() => user.role === 'operator' ? openPage('workspace') : openPage('management')}>{user.role === 'operator' ? '查看我的任务' : '查看管理总览'}</Button><span className="wb-note">复盘需要一条已生成的上新工作流。</span></div>}
        {reviewError && <p className="wb-error">{reviewError}</p>}
      </Card>
      {!reviewResult && renderGuideCard('复盘方法', 'Review Analyst', [
        { title: '选择上新方案', desc: '从当前行业包中选取一条已生成的上新工作流作为基线。' },
        { title: '填入实际结果', desc: '输入销量、退货率和评分；系统与选品假设对比。' },
        { title: '复盘并审批', desc: '生成发现和规则建议；建议进入审批后才作为后续修订依据。' },
      ])}
      {reviewResult && <>
        <Card className="ops-panel" size="small" title={`复盘结果 · ${reviewResult.sku}`} extra={<Tag>{reviewResult.status}</Tag>}>
          <div className="wb-metric-grid">
            <div><small>预期销量</small><strong>{reviewResult.variance.expected_units ?? '—'}</strong></div>
            <div><small>实际销量</small><strong>{reviewResult.variance.actual_units ?? '—'}</strong></div>
            <div><small>销量偏差</small><strong>{pctText(reviewResult.variance.units_variance_rate)}</strong></div>
            <div><small>预期退货率</small><strong>{pctText(reviewResult.variance.expected_return_rate)}</strong></div>
            <div><small>实际退货率</small><strong>{pctText(reviewResult.variance.actual_return_rate)}</strong></div>
            <div><small>退货率差</small><strong>{pctText(reviewResult.variance.return_rate_delta)}</strong></div>
          </div>
          <p className="wb-note">来源上新工作流：{reviewResult.source_listing_workflow_id}{reviewResult.variance.actual_rating != null ? ` · 实际评分 ${reviewResult.variance.actual_rating}` : ''}</p>
        </Card>
        <Card className="ops-panel" size="small" title="复盘发现" extra={<Tag>{reviewResult.findings.length} 条</Tag>}>
          {reviewResult.findings.map((finding, index) => <div className="ops-run" key={index}><Tag color={finding.severity === 'high' ? 'red' : finding.severity === 'warning' ? 'gold' : 'blue'}>{finding.severity}</Tag><span>{finding.message}<small>{finding.suggestion}</small></span></div>)}
        </Card>
        <Card className="ops-panel" size="small" title="规则建议" extra={<Tag>{reviewResult.proposals.length} 条</Tag>}>
          {reviewResult.proposals.map((proposal, index) => <div className="ops-run" key={index}><Tag>{proposal.status}</Tag><span>{proposal.change}<small>{proposal.reason}</small></span><small>{proposal.target}</small></div>)}
          <p className="wb-note">规则建议已进入审批队列，需人工通过；审批后才能作为后续规则修订依据。</p>
        </Card>
      </>}
    </div>
  )

  const renderOperatorHome = () => (
    <div className="wb-page-stack">
      <Card className="ops-panel wb-home-banner">
        <span className="wb-home-eyebrow">运营工作台 · {user.name}</span>
        <h2>先把一个品判断清楚，再交给上新。</h2>
        <p>你可以先上传自己的资料，也可以直接用当前行业包的样例开始。结论、风险、图表和数据缺口都进入同一份结果总结。</p>
        <div className="wb-home-actions">
          <Button type="primary" onClick={() => startConversation('selection')}>开始一次选品分析</Button>
          <Button onClick={() => inputRef.current?.click()}>上传我的资料</Button>
          <Button onClick={() => openPage('market')}>市场 CSV 对比</Button>
        </div>
        <small className="wb-home-hint">上传支持 TXT / MD / CSV；资料不齐时，Agent 会把缺口先列出来。</small>
      </Card>
      <div className="wb-home-grid">
        <Card className="ops-panel" size="small" title="当前选品" extra={selectionResult ? <Tag color="green">已有结果</Tag> : <Tag>待开始</Tag>}>
          {selectionResult ? <>
            <b className="wb-home-title">{selectionResult.report?.metrics?.sku_count ?? 0} 个 SKU · {selectionResult.report?.metrics?.risk_total ?? 0} 条风险</b>
            <p className="wb-note">来自 {selectionResult.inputLabel} · 确认结论后由主决策审批，再转交上新。</p>
            <Button size="small" onClick={() => { setPage('selection'); setTab('result') }}>查看结果总结</Button>
          </> : <><p className="wb-note">还没有选品结果。先用样例或自己的资料跑一次，看看 Agent 如何形成结论。</p><Button size="small" onClick={() => startConversation('selection')}>进入选品分析</Button></>}
        </Card>
        <Card className="ops-panel" size="small" title="我的任务" extra={<Tag>{tasks.filter(task => task.status === '待处理').length} 项待办</Tag>}>
          <p className="wb-note">材料 {materials.length} 份 · 运行记录 {runs.length} 条。任务、材料和最近运行集中在“我的任务”。</p>
          <Button size="small" onClick={() => openPage('workspace')}>打开我的任务</Button>
        </Card>
        <Card className="ops-panel" size="small" title="上新进度" extra={<Tag>{handoffs.length} 个交接</Tag>}>
          {handoffs.length ? <div className="wb-home-lines">{handoffs.slice(0, 3).map(item => <div key={item.id}><b>{item.selection?.sku || '—'}</b><small>{item.status === 'completed' ? '已完成' : item.status === 'accepted' ? '上新处理中' : '等待上新接手'}</small></div>)}</div> : <p className="wb-note">选品审批通过后，系统会自动生成上新交接任务，不需要你执行上架。</p>}
          <Button size="small" onClick={() => openPage('workspace')}>查看任务与交接</Button>
        </Card>
        <Card className="ops-panel" size="small" title="市场与复盘">
          <p className="wb-note">市场对比比较两组平台导出 CSV；上线复盘用于核对实际销量、退货率和评分。</p>
          <div className="wb-home-actions"><Button size="small" onClick={() => openPage('market')}>市场对比</Button><Button size="small" onClick={() => openPage('review')}>上线复盘</Button></div>
        </Card>
      </div>
      {myReminders.length > 0 && <Card className="ops-panel" size="small" title="待确认提醒" extra={<Tag color="gold">{myReminders.length} 条</Tag>}>
        {myReminders.slice(0, 5).map(item => <div className="wb-reminder-row" key={item.id}><div><b>{item.message}</b><small>{item.level === 'urgent' ? '紧急' : item.level === 'attention' ? '需要关注' : '提示'} · {item.created_at}</small></div>{item.status === 'open' && <Button size="small" loading={reminderBusy === item.id} onClick={() => void acknowledgeReminder(item.id)}>我已知晓</Button>}</div>)}
      </Card>}
    </div>
  )

  const renderListingHome = () => {
    const visibleHandoffs = handoffs.filter(item => matchesQuery([item.selection?.title, item.selection?.sku, item.assignee, item.status, item.to_role], handoffQuery))
    return (
    <div className="wb-page-stack">
      <Card className="ops-panel wb-home-banner">
        <span className="wb-home-eyebrow">上新工作台 · {user.name}</span>
        <h2>你接手的是选品结论，不是空白页面。</h2>
        <p>运营确认的选品结论会在主决策审批后自动转交到这里。接手后生成渠道清单、内容草案、合规预审和任务草案。</p>
      </Card>
      <Card className="ops-panel" size="small" title="待接手的上新任务" extra={<Tag>{visibleHandoffs.filter(item => item.status !== 'completed').length} 个</Tag>}>
        <div className="wb-list-search"><Input size="small" value={handoffQuery} onChange={event => setHandoffQuery(event.target.value)} prefix={<AppIcon name="selection" size={15} />} placeholder="搜索交接标题、SKU、负责人或状态" allowClear /></div>
        {visibleHandoffs.length ? <div className="wb-handoff-list">{visibleHandoffs.map(item => <div className="wb-handoff-row" key={item.id}>
          <div><b>{item.selection?.title || item.selection?.sku || '选品结论'}</b><small>SKU {item.selection?.sku || '—'} · {item.status === 'pending' ? '等待接手' : item.status === 'accepted' ? '已接手' : item.status === 'completed' ? '已完成' : item.status} · 优先级 {item.priority} · 负责人 {item.assignee || '未分配'}</small></div>
          {item.status === 'completed' ? <Tag color="green">已完成</Tag> : <Button size="small" type="primary" loading={handoffBusy === item.id} onClick={() => void startListingFromHandoff(item)}>{item.status === 'accepted' ? '继续上新' : '接手并上新'}</Button>}
        </div>)}</div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂时没有待接手的选品结论，等待运营和主决策确认" />}
      </Card>
      {myReminders.length > 0 && <Card className="ops-panel" size="small" title="待确认提醒" extra={<Tag color="gold">{myReminders.length} 条</Tag>}>
        {myReminders.slice(0, 5).map(item => <div className="wb-reminder-row" key={item.id}><div><b>{item.message}</b><small>{item.level === 'urgent' ? '紧急' : item.level === 'attention' ? '需要关注' : '提示'} · {item.created_at}</small></div>{item.status === 'open' && <Button size="small" loading={reminderBusy === item.id} onClick={() => void acknowledgeReminder(item.id)}>我已知晓</Button>}</div>)}
      </Card>}
    </div>
    )
  }

  const renderManagement = () => {
    const canDecide = user.permissions.includes('approval:decide')
    const canRemind = user.permissions.includes('task:remind')
    const canReassign = user.permissions.includes('task:reassign')
    const counts = management?.counts ?? {}
    const approvalRows = management?.approvals ?? []
    const handoffRows = management?.handoffs ?? []
    const workflows = management?.workflows ?? []
    const statuses = Array.from(new Set(workflows.map(item => item.status).filter(Boolean)))
    const approvalTerm = approvalQuery.trim().toLowerCase()
    const handoffTerm = handoffQuery.trim().toLowerCase()
    const matchedApprovals = approvalRows.filter(item => !approvalTerm || [item.title, item.workflow_title, item.sku, item.owner_role, item.workflow_type].some(value => String(value || '').toLowerCase().includes(approvalTerm)))
    const matchedHandoffs = handoffRows.filter(item => !handoffTerm || [item.selection?.title, item.selection?.sku, item.assignee, item.status, item.to_role].some(value => String(value || '').toLowerCase().includes(handoffTerm)))
    const query = workflowQuery.trim().toLowerCase()
    const filteredWorkflows = workflows.filter(item => {
      if (workflowStatus !== 'all' && item.status !== workflowStatus) return false
      if (!query) return true
      return [item.title, item.sku, item.owner_role, item.id].some(value => String(value || '').toLowerCase().includes(query))
    })
    const viewOptions = [
      { label: '总览', value: 'overview' },
      { label: '审批', value: 'approvals' },
      { label: '交接', value: 'handoffs' },
      { label: '工作流', value: 'workflows' },
    ]

    const renderApprovalsCard = (limit?: number) => {
      const rows = limit ? matchedApprovals.slice(0, limit) : matchedApprovals
      return <Card className="ops-panel" size="small" title="待审批" extra={<div className="wb-card-actions"><Tag>{matchedApprovals.length} 条</Tag>{limit && approvalRows.length > limit && <Button size="small" type="link" onClick={() => setManagementView('approvals')}>查看全部</Button>}</div>}>
        <div className="wb-list-search"><Input size="small" value={approvalQuery} onChange={event => setApprovalQuery(event.target.value)} prefix={<AppIcon name="selection" size={15} />} placeholder="搜索审批标题、SKU、类型或发起岗位" allowClear /></div>
        {rows.length ? <div className="wb-management-list">{rows.map(item => <div className="wb-handoff-row" key={item.id}><div><b>{item.workflow_title || item.title}</b><small>{item.workflow_type} · {item.sku || '—'} · 来源岗位 {item.owner_role || '—'}</small></div><div className="wb-row-actions">{canDecide && <Button size="small" onClick={() => openPage('approvals')}>去审批</Button>}{canRemind && <Button size="small" loading={reminderBusy === item.id} onClick={() => void remindApproval(item)}>催办</Button>}</div></div>)}</div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="没有待审批事项" />}
      </Card>
    }

    const renderHandoffsCard = (limit?: number) => {
      const rows = limit ? matchedHandoffs.slice(0, limit) : matchedHandoffs
      return <Card className="ops-panel" size="small" title="上新交接" extra={<div className="wb-card-actions"><Tag>{matchedHandoffs.length} 个</Tag>{limit && handoffRows.length > limit && <Button size="small" type="link" onClick={() => setManagementView('handoffs')}>查看全部</Button>}</div>}>
        <div className="wb-list-search"><Input size="small" value={handoffQuery} onChange={event => setHandoffQuery(event.target.value)} prefix={<AppIcon name="selection" size={15} />} placeholder="搜索交接标题、SKU、负责人或状态" allowClear /></div>
        {rows.length ? rows.map(item => <div className="wb-handoff-row" key={item.id}><div><b>{item.selection?.title || item.selection?.sku || '选品结论'}</b><small>SKU {item.selection?.sku || '—'} · {item.status} · 优先级 {item.priority} · 负责人 {item.assignee || '未分配'}</small></div><div className="wb-row-actions">{canReassign && item.status !== 'completed' && <><Select size="small" value={reassignTargets[item.id] || undefined} placeholder="改派给" style={{ width: 128 }} options={team.filter(member => member.role === item.to_role).map(member => ({ value: member.username, label: `${member.name} · ${member.username}` }))} onChange={value => setReassignTargets(current => ({ ...current, [item.id]: value }))} /><Button size="small" loading={reminderBusy === item.id} disabled={!reassignTargets[item.id]} onClick={() => void reassignHandoffTo(item.id)}>改派</Button></>}{canRemind && <Button size="small" loading={reminderBusy === item.id} onClick={() => void remindHandoff(item)}>催办上新</Button>}{canRemind && item.status === 'pending' && <Button size="small" loading={reminderBusy === item.id} onClick={() => void prioritizeHandoff(item)}>提优先级</Button>}</div></div>) : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无上新交接" />}
      </Card>
    }

    const renderWorkflowTable = () => <Card className="ops-panel" size="small" title="工作流与报告" extra={<Tag>{filteredWorkflows.length} / {workflows.length} 条</Tag>}>
      <div className="wb-workflow-filters">
        <Input size="small" value={workflowQuery} onChange={event => setWorkflowQuery(event.target.value)} prefix={<AppIcon name="selection" size={15} />} placeholder="搜索标题、SKU、岗位或工作流 ID" allowClear />
        <Select size="small" value={workflowStatus} onChange={setWorkflowStatus} options={[{ value: 'all', label: '全部状态' }, ...statuses.map(status => ({ value: status, label: status }))]} />
      </div>
      {filteredWorkflows.length ? <>
        <div className="wb-table-wrap wb-workflow-table-wrap"><table className="wb-table"><thead><tr><th>工作流</th><th>类型</th><th>状态</th><th>SKU</th><th>岗位</th><th>报告</th><th>操作</th></tr></thead><tbody>{filteredWorkflows.slice(0, 50).map(item => <tr key={item.id}><td>{item.title}</td><td>{item.type}</td><td><Tag>{item.status}</Tag></td><td>{item.sku || '—'}</td><td>{item.owner_role || '—'}</td><td>{item.type === 'selection' && item.result.selection_session_id ? <a className="wb-report-link" href={`/api/sessions/${encodeURIComponent(item.result.selection_session_id)}/report.md`} target="_blank" rel="noreferrer">下载报告</a> : '—'}</td><td><Button size="small" onClick={() => void openWorkflowDetail(item.id)}>查看</Button></td></tr>)}</tbody></table></div>
        <div className="wb-workflow-cards">{filteredWorkflows.slice(0, 50).map(item => <div className="wb-workflow-card" key={item.id}>
          <div className="wb-workflow-card-head"><b>{item.title}</b><Tag>{item.status}</Tag></div>
          <small>{item.type} · SKU {item.sku || '—'} · 岗位 {item.owner_role || '—'}</small>
          <div className="wb-workflow-card-actions">
            {item.type === 'selection' && item.result.selection_session_id ? <a className="wb-report-link" href={`/api/sessions/${encodeURIComponent(item.result.selection_session_id)}/report.md`} target="_blank" rel="noreferrer">下载报告</a> : <span className="wb-note">无报告</span>}
            <Button size="small" onClick={() => void openWorkflowDetail(item.id)}>查看</Button>
          </div>
        </div>)}</div>
      </> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="没有匹配的工作流" />}
    </Card>

    return <div className="wb-page-stack">
      <Card className="ops-panel wb-management-head" size="small" title="管理总览" extra={<div className="wb-management-tools"><Segmented size="small" value={managementView} options={viewOptions} onChange={value => setManagementView(value as ManagementView)} /><Button size="small" loading={managementLoading} onClick={() => void loadManagement()}>刷新</Button></div>}>
        <p className="ops-muted">你是主决策视图：可以查看全局进度、报告和审批，推动卡点；不会替运营做选品，也不会替上新岗执行上架。</p>
        {managementError && <p className="wb-error">{managementError}</p>}
        <div className="wb-metric-grid">
          <div><small>进行中</small><strong>{counts.running ?? 0}</strong></div>
          <div><small>待审批</small><strong>{counts.pending_approvals ?? 0}</strong></div>
          <div><small>待接手上新</small><strong>{counts.pending_handoffs ?? 0}</strong></div>
          <div><small>已通过审批</small><strong>{counts.approved ?? 0}</strong></div>
          <div><small>催办未处理</small><strong>{counts.open_reminders ?? 0}</strong></div>
        </div>
      </Card>

      {managementView === 'overview' && <>
        {management?.sla && <Card className="ops-panel" size="small" title="SLA 自动升级" extra={<Tag color={management.sla.pending_handoffs_overdue || management.sla.pending_approvals_overdue ? 'orange' : 'green'}>{management.sla.auto_escalation_enabled ? `每 ${management.sla.interval_minutes} 分钟巡检` : '已关闭'}</Tag>}>
          <p className="wb-note">后台只生成催办提醒，不会自动审批或发布；对超时未审批、未分配/未接手交接和未处理催办进行幂等升级。</p>
          <div className="wb-metric-grid">
            <div><small>待运营确认</small><strong>{management.sla.pending_selection_confirmations}</strong></div>
            <div><small>审批超时</small><strong>{management.sla.pending_approvals_overdue}</strong></div>
            <div><small>未分配交接</small><strong>{management.sla.unassigned_handoffs}</strong></div>
            <div><small>交接超时</small><strong>{management.sla.pending_handoffs_overdue}</strong></div>
            <div><small>催办超时</small><strong>{management.sla.open_reminders_overdue}</strong></div>
          </div>
          {user.permissions.includes('task:escalate') && <div className="wb-home-actions"><Button size="small" loading={escalationBusy} onClick={() => void handleRunEscalation()}>立即检查</Button><span className="wb-note">审批 SLA {management.sla.approval_sla_hours}h · 交接 SLA {management.sla.handoff_sla_hours}h</span></div>}
        </Card>}
        <div className="wb-home-grid">
          <Card className="ops-panel wb-management-chat" size="small" title="问管理 Agent" extra={<Tag color="blue">查询 + 管理动作</Tag>}>
            <p className="wb-note">问整体进度、待决策事项、风险和卡点；也可以直接输入“催办上新”“催办待审批”“改派 交接ID或SKU 给 listing2”“运行升级检查”。不会自动审批或发布。</p>
            <Input.TextArea rows={3} value={managementQuestion} onChange={event => setManagementQuestion(event.target.value)} placeholder="例如：今天有哪些需要我拍板？或：催办待审批" />
            <div className="wb-home-actions"><Button type="primary" loading={managementChatLoading} onClick={() => void sendManagementMessage()}><AppIcon name="send" size={16} /><span>发送</span></Button><Button size="small" onClick={() => void sendManagementMessage('催办待审批')}>催办待审批</Button><Button size="small" onClick={() => void sendManagementMessage('催办上新')}>催办上新</Button><Button size="small" onClick={() => void sendManagementMessage('运行升级检查')}>升级检查</Button></div>
            {managementChatError && <p className="wb-error">{managementChatError}</p>}
            {managementAnswer && <div className="wb-management-answer"><b>管理 Agent</b><p>{managementAnswer}</p></div>}
            {managementActions.length > 0 && <p className="wb-agent-action-result">已实际执行：{managementActions.map(action => action.type).join(' / ')}</p>}
          </Card>
          <Card className="ops-panel" size="small" title="催办与提醒" extra={<Tag>{management?.reminders?.length ?? 0} 条</Tag>}>
            {management?.reminders?.length ? <div className="wb-reminder-list">{management.reminders.slice(0, 6).map(item => <div className="wb-reminder-row" key={item.id}><div><b>{item.message}</b><small>{item.target_role} · {item.level} · {item.status}</small></div><Tag>{item.status === 'open' ? '未处理' : '已确认'}</Tag></div>)}</div> : <p className="wb-note">还没有催办记录。待审批和待接手上新可以直接点“催办”。</p>}
          </Card>
        </div>
        {renderApprovalsCard(5)}
        {renderHandoffsCard(5)}
      </>}
      {managementView === 'approvals' && renderApprovalsCard()}
      {managementView === 'handoffs' && renderHandoffsCard()}
      {managementView === 'workflows' && renderWorkflowTable()}
    </div>
  }

  const renderHome = () => {
    if (user.role === 'manager' || user.role === 'admin') return renderManagement()
    if (user.role === 'listing') return renderListingHome()
    return renderOperatorHome()
  }

  const content = showTabs
    ? tab === 'chat' ? renderConversation()
      : tab === 'result' ? renderResult()
        : tab === 'evidence' ? renderEvidence()
          : tab === 'collab' ? renderCollab()
            : renderRunTab()
    : isConversationPage ? renderConversation()
      : page === 'home' ? renderHome()
        : page === 'management' ? renderManagement()
          : page === 'workspace' ? renderWorkspace()
          : page === 'market' ? renderMarket()
            : page === 'approvals' ? renderApprovals()
              : page === 'review' ? renderReview()
                : renderMore()

  const systemPopover = <div className="wb-system-popover">
    <div><span><AppIcon name="server" size={16} />本机服务</span><b className={backendReady ? 'ok' : 'off'}>{backendReady ? '已连接' : '未连接'}</b></div>
    <div><span><AppIcon name="model" size={16} />模型</span><b>{llmMode || '待检测'}</b></div>
    <div><span><AppIcon name="user" size={16} />当前岗位</span><b>{user.role_label}</b></div>
    <div><span><AppIcon name="layers" size={16} />行业包</span><b>{activePack?.name ?? '—'}</b></div>
  </div>

  return <div className="ops-shell">
    <div className="ops-ai-layout wb-layout">
      <aside id="wb-sidebar" className={`ops-ai-sidebar wb-sidebar ${sidebarOpen ? 'open' : ''}`}>
        <div className="wb-brand"><span className="ops-mark">O</span><div><b>运营 Agent</b><small>多行业商品运营工作台</small></div></div>
        <div className="wb-pack-switch"><span>行业包</span><Select size="small" value={industryPacks.some(pack => pack.id === packId) ? packId : undefined} options={industryPacks.map(pack => ({ value: pack.id, label: `${pack.short_name || pack.name} · ${pack.name}` }))} onChange={value => switchPack(value)} aria-label="行业包" /></div>
        <div className="wb-nav">
          {roleNavigation[user.role].primary.map(module => <button type="button" key={module.id} className={`wb-nav-item ${page === module.id ? 'active' : ''}`} onClick={() => openPage(module.id)}>
            <span className="wb-nav-icon"><AppIcon name={module.icon} size={16} /></span><span>{module.label}</span><small>{module.hint}</small>
          </button>)}
        </div>
        <div className="wb-nav">
          {roleNavigation[user.role].secondary.map(module => {
            const active = page === module.id || (module.id === 'more' && (page === 'voice' || page === 'general'))
            return <button type="button" key={module.id} className={`wb-nav-item ${active ? 'active' : ''}`} onClick={() => openPage(module.id)}>
              <span className="wb-nav-icon"><AppIcon name={module.icon} size={16} /></span><span>{module.label}</span>{module.id === 'approvals' && approvals.length > 0 && <small>{approvals.length}</small>}
            </button>
          })}
        </div>
        {currentProduct && <>
          <div className="wb-section-label">当前商品</div>
          <button type="button" className="wb-workspace-entry" onClick={() => openPage('workspace')}>
            <span className="wb-product-art">{currentProduct.sku?.slice(0, 2) || '品'}</span>
            <div><b>{currentProduct.name}</b><small>{currentProduct.sku} · {materials.length} 份材料 · {tasks.filter(task => task.status === '待处理').length} 项待办</small></div>
          </button>
        </>}
        <div className="wb-section-label">历史对话 <span>{threads.length}</span></div>
        <div className="wb-history">
          {threads.length ? threads.slice().sort((a, b) => b.updatedAt - a.updatedAt).map((thread, index) => <div key={thread.id} className={`ops-agent-nav-wrap ${thread.id === activeThreadId ? 'active' : ''}`}>
            <button className="ops-agent-nav" onClick={() => openConversation(thread)}>
              <span>{numberedTitle(thread, index)}</span>
              <small>{thread.domain ? agents.find(agent => agent.id === thread.domain)?.name : '未选择领域'} · {new Date(thread.updatedAt).toLocaleDateString()}</small>
            </button>
            <button className="ops-history-rename" title="修改任务名称" aria-label={`修改${thread.title}名称`} onClick={() => renameConversation(thread)}><AppIcon name="edit" size={15} /></button>
            <button className="ops-history-delete" title="删除历史对话" aria-label={`删除${thread.title}`} onClick={() => deleteConversation(thread.id)}><AppIcon name="close" size={15} /></button>
          </div>) : <div className="wb-history-empty">暂无历史任务</div>}
        </div>
        <div className="wb-theme-picker"><span>页面配色</span><ThemeSwatches /></div>
        <div className="wb-user-card"><div><b>{user.name}</b><small>{user.role_label}</small></div><Button size="small" onClick={() => void onLogout()}>退出</Button></div>
      </aside>
      {sidebarOpen && <button type="button" className="wb-sidebar-overlay" aria-label="关闭导航菜单" onClick={() => setSidebarOpen(false)} />}
      <main className="wb-main">
        <header className="ops-header wb-topbar">
          <button type="button" className="wb-menu-btn" aria-label="打开导航菜单" aria-expanded={sidebarOpen} aria-controls="wb-sidebar" onClick={() => setSidebarOpen(true)}><AppIcon name="menu" size={20} /></button>
          <div className="wb-title"><span className="wb-title-icon"><AppIcon name={pageIcons[page]} size={20} /></span><div><b>{headerTitle}</b><small>{pageDescriptions[page]}</small></div></div>
          <div className="wb-topbar-meta">
            {activePack && <Tag className="wb-chip wb-chip-pack"><AppIcon name="layers" size={14} />{activePack.name}</Tag>}
            <Tag className="wb-chip"><AppIcon name={user.role === 'manager' || user.role === 'admin' ? 'management' : user.role === 'listing' ? 'listing' : 'workbench'} size={14} />{isConversationPage ? '对话模式' : page === 'home' ? '工作台' : page === 'management' ? '管理' : page === 'workspace' ? '我的任务' : page === 'market' ? '市场' : page === 'approvals' ? '审批' : page === 'review' ? '复盘' : '更多'}</Tag>
            <Popover content={systemPopover} trigger="click" placement="bottomRight" overlayClassName="wb-system-popover-overlay">
              <button type="button" className={`wb-chip wb-chip-system ${backendReady ? 'on' : 'off'}`} aria-label="查看系统状态">
                <span className="wb-chip-dot" /><AppIcon name="server" size={14} />{backendReady ? '系统正常' : '系统异常'}
              </button>
            </Popover>
          </div>
        </header>
        {showTabs && <nav className="wb-tabs">{visibleTabItems.map(item => <button type="button" key={item.id} className={`wb-tab ${tab === item.id ? 'active' : ''}`} onClick={() => setTab(item.id)}>{item.label}</button>)}</nav>}
        <div className="wb-content">{page === 'selection' && user.role === 'operator' && renderSelectionSteps()}{content}</div>
      </main>
    </div>
    <input ref={inputRef} type="file" accept=".txt,.md,.csv" hidden onChange={event => { const file = event.target.files?.[0]; event.target.value = ''; if (file) void onUpload(file) }} />
    <input ref={feedbackFileRef} type="file" accept=".csv" hidden onChange={event => { const file = event.target.files?.[0]; event.target.value = ''; if (file) void importFeedbackCsv(file) }} />
    <input ref={marketFileRefA} type="file" accept=".csv" hidden onChange={event => { const file = event.target.files?.[0]; event.target.value = ''; if (file) void importMarketCsv(file, 0) }} />
    <input ref={marketFileRefB} type="file" accept=".csv" hidden onChange={event => { const file = event.target.files?.[0]; event.target.value = ''; if (file) void importMarketCsv(file, 1) }} />

    <Modal title="重命名任务" open={Boolean(renameTarget)} onCancel={() => setRenameTarget(null)} onOk={() => { const title = renameValue.trim(); if (title && renameTarget) setThreads(items => items.map(item => item.id === renameTarget.id ? { ...item, title: title.slice(0, 48), updatedAt: Date.now() } : item)); setRenameTarget(null) }} okText="重命名" cancelText="取消" okButtonProps={{ disabled: !renameValue.trim() }}>
      <Input autoFocus value={renameValue} maxLength={48} onChange={event => setRenameValue(event.target.value)} onPressEnter={() => { const title = renameValue.trim(); if (title && renameTarget) setThreads(items => items.map(item => item.id === renameTarget.id ? { ...item, title: title.slice(0, 48), updatedAt: Date.now() } : item)); setRenameTarget(null) }} />
    </Modal>
    <Modal title={`预览并映射 CSV${csvDraft ? ` · ${csvDraft.fileName}` : ''}`} open={Boolean(csvDraft)} onCancel={() => setCsvDraft(null)} onOk={() => void confirmCsvImport()} okText="脱敏并导入" cancelText="取消" okButtonProps={{ disabled: !csvDraft || !csvDraft.rows.some(row => row[csvDraft.textColumn]?.trim()) }}>
      {csvDraft && <div className="csv-preview"><p>数据类型：{importKind}。请确认文本列；空行会忽略，重复的 ID+文本只保留一条。</p><div className="csv-mapping"><label>文本列<Select value={csvDraft.textColumn} options={csvDraft.headers.map((header, index) => ({ value: index, label: header || `列 ${index + 1}` }))} onChange={value => setCsvDraft({ ...csvDraft, textColumn: value })} /></label><label>ID 列（可选）<Select allowClear value={csvDraft.idColumn >= 0 ? csvDraft.idColumn : undefined} options={csvDraft.headers.map((header, index) => ({ value: index, label: header || `列 ${index + 1}` }))} onChange={value => setCsvDraft({ ...csvDraft, idColumn: value ?? -1 })} /></label></div><div className="csv-table"><table><thead><tr>{csvDraft.headers.map((header, index) => <th key={index}>{header || `列 ${index + 1}`}</th>)}</tr></thead><tbody>{csvDraft.rows.slice(0, 5).map((row, index) => <tr key={index}>{csvDraft.headers.map((_, col) => <td key={col}>{row[col] ?? ''}</td>)}</tr>)}</tbody></table></div><small>预览最多显示 5 行。常见手机号、邮箱、证件号和带标签订单号会在浏览器端尝试脱敏；请先检查姓名、地址等其他个人信息。</small></div>}
    </Modal>
    <Modal title={workflowDetail ? `工作流回放 · ${workflowDetail.title}` : '工作流回放'} open={workflowDetailOpen} onCancel={() => { setWorkflowDetailOpen(false); setWorkflowDetail(null) }} footer={null} width={760}>
      {workflowDetailLoading ? <p className="wb-note">加载中…</p> : workflowDetail ? <div className="wb-workflow-detail">
        <p className="wb-note">{workflowDetail.type} · {workflowDetail.status} · 当前步骤 {workflowDetail.current_step || '—'} · {workflowDetail.created_at}{Object.keys(workflowDetail.usage || {}).length ? ` · 用量 ${usageText(workflowDetail.usage)}` : ''}</p>
        <div className="wb-result-actions">
          {['running', 'pending_approval'].includes(workflowDetail.status) && <Button size="small" loading={workflowControlBusy} onClick={() => void handleWorkflowControl('pause')}>暂停</Button>}
          {workflowDetail.status === 'paused' && <Button size="small" loading={workflowControlBusy} onClick={() => void handleWorkflowControl('resume')}>恢复</Button>}
          {['running', 'paused', 'pending_approval'].includes(workflowDetail.status) && <Button size="small" danger loading={workflowControlBusy} onClick={() => void handleWorkflowControl('takeover')}>人工接管</Button>}
        </div>
        {workflowDetail.type === 'listing' && workflowDetail.status === 'approved' && <div className="wb-result-actions"><Button size="small" type="primary" loading={integrationBusy} onClick={() => void handlePublish()}>提交发布</Button>{publishResult && <Tag color={publishResult.status === 'submitted' ? 'green' : publishResult.status === 'manual_required' ? 'gold' : 'red'}>{publishResult.status}</Tag>}</div>}
        {publishResult?.reason && <p className="wb-note">发布提示：{publishResult.reason}</p>}
        <h4>步骤</h4>
        {(workflowDetail.steps ?? []).length ? workflowDetail.steps.map(step => <div className="ops-run" key={step.id}><Tag color={step.status === 'failed' || step.status === 'blocked' ? 'red' : 'green'}>{step.status}</Tag><span>{step.agent} · {step.summary}</span><small>{step.duration_ms}ms · {step.source}{step.usage?.prompt_tokens != null ? ` · ${usageText(step.usage)}` : ''}</small></div>) : <p className="wb-note">暂无步骤</p>}
        <h4>事件</h4>
        {(workflowDetail.events ?? []).length ? workflowDetail.events.slice(-30).map(event => <div className="ops-run" key={event.id}><Tag>{event.event_type}</Tag><span>{event.agent || 'system'} · {formatValue(event.payload?.summary || event.payload?.status || '')}</span><small>{event.created_at}</small></div>) : <p className="wb-note">暂无事件</p>}
        <h4>审批</h4>
        {(workflowDetail.approvals ?? []).length ? workflowDetail.approvals.map(approval => <div className="ops-run" key={approval.id}><Tag color={approval.status === 'approved' ? 'green' : approval.status === 'rejected' ? 'red' : 'gold'}>{approval.status}</Tag><span>{approval.title}</span><small>{approval.decided_by || approval.requested_by}</small></div>) : <p className="wb-note">暂无审批</p>}
        <h4>产物</h4>
        {(workflowDetail.artifacts ?? []).length ? workflowDetail.artifacts.map(artifact => <div className="ops-run" key={artifact.id}><Tag>{artifact.artifact_type}</Tag><span>v{artifact.version} · {artifact.created_by}</span><small>{artifact.id}</small></div>) : <p className="wb-note">暂无产物</p>}
      </div> : <p className="wb-note">未找到工作流</p>}
    </Modal>
  </div>
}

function Material({ item, onChange }: { item: MaterialItem; onChange: (patch: Partial<MaterialItem>) => void }) {
  const stateClass = item.state === '缺失' ? 'missing' : item.state === '待确认' ? 'review' : ''
  return <div className="ops-material"><span className={`ops-dot ${stateClass}`} /><div className="ops-material-fields"><Input size="small" aria-label="材料名称" value={item.name} onChange={event => onChange({ name: event.target.value })} /><Input size="small" aria-label="来源与说明" value={`${item.source} · ${item.detail}`} onChange={event => onChange({ source: event.target.value, detail: '' })} /></div><Select size="small" aria-label="材料状态" value={item.state} options={['已识别', '待确认', '缺失'].map(state => ({ value: state, label: state }))} onChange={state => onChange({ state })} /></div>
}

function TaskList({ tasks, onComplete }: { tasks: Task[]; onComplete: (id: string) => void }) {
  return tasks.length ? <div className="ops-task-list">{tasks.slice(0, 5).map(task => <div className="ops-task" key={task.id}><div><b>{task.title}</b><small>{task.source} · {task.sku}</small></div>{task.status === '待处理' ? <Button size="small" onClick={() => onComplete(task.id)}>完成</Button> : <Tag color="green">已完成</Tag>}</div>)}</div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂时没有任务" />
}
