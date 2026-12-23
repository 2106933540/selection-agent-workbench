/** 上新多 Agent 工作流适配器：Listing Planner → Content Creator → Compliance Reviewer。 */

export interface ListingWorkflowRequest {
  selection_report: Record<string, any>
  selected_sku: string
  channel: '淘宝' | '京东'
  materials: { id?: string; product_id?: string; name: string; source: string; state: '已识别' | '待确认' | '缺失'; detail?: string }[]
  launch_date?: string | null
  selection_session_id?: string | null
  handoff_id?: string
  pack_id?: string
}

export interface ListingChecklistItem {
  key: string
  label: string
  status: 'ready' | 'review' | 'missing'
  owner: string
  priority: string
  due: string
  due_days?: number
  detail: string
  mode?: string
  source: string
}

export interface ListingTaskDraft {
  title: string
  owner: string
  priority: string
  due: string
  mode: string
  source: string
  source_ids: string[]
}

export interface ListingPlan {
  sku: string
  product_name: string
  channel: string
  channel_key: string
  verdict_label: string
  risk_level: string
  readiness_score: number
  checklist: ListingChecklistItem[]
  gaps: string[]
  schedule: { day: string; action: string; owner: string }[]
  task_drafts: ListingTaskDraft[]
  risk_notes: { rule: string; level: string; evidence: string }[]
  summary: string
  launch_date: string | null
  approval_required: boolean
  approval_status: string
  rules_version: string
}

export interface ListingContent {
  title: string
  selling_points: string[]
  attributes: Record<string, string>
  image_brief: string
  detail_outline: string[]
  claims: string[]
  source: string
}

export interface ComplianceIssue {
  severity: 'blocking' | 'warning' | 'info'
  field: string
  term: string
  message: string
  suggestion: string
}

export interface ComplianceReview {
  status: 'pass' | 'warning' | 'blocked'
  issues: ComplianceIssue[]
  checks: string[]
  summary: string
  source: string
  disclaimer: string
}

export interface ListingWorkflowResult {
  workflow_id: string
  status: string
  approval_required: boolean
  approval_status: string
  sku: string
  product_name: string
  channel: string
  channel_key: string
  plan: ListingPlan
  content: ListingContent
  compliance: ComplianceReview
  steps: { agent: string; status: string; duration_ms: number; summary: string; source: string; usage?: Record<string, any> }[]
  baseline: Record<string, any>
  selection_session_id?: string | null
  usage: Record<string, any>
  generated_at: string
  rules_version: string
  rules_disclaimer: string
  rules_meta?: Record<string, any>
  pack_id?: string
}

export async function runListingWorkflow(request: ListingWorkflowRequest): Promise<ListingWorkflowResult> {
  const response = await fetch('/api/ops/listing/workflow', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  })
  if (!response.ok) {
    let detail = `上新工作流失败（HTTP ${response.status}）`
    try {
      const payload = await response.json()
      if (payload.detail) detail = String(payload.detail)
    } catch {
      /* 保留状态码提示 */
    }
    throw new Error(detail)
  }
  return response.json()
}


export interface ListingStreamEvent {
  type: string
  agent?: string
  status?: string
  summary?: string
  [key: string]: unknown
}

function parseSseBlock(block: string): { event: string; data: Record<string, any> } | null {
  let eventName = ''
  let dataLine = ''
  for (const raw of block.split('\n')) {
    const line = raw.trimStart()
    if (line.startsWith('event:')) eventName = line.slice(6).trim()
    else if (line.startsWith('data:')) dataLine += line.slice(5).trim()
  }
  if (!eventName || !dataLine) return null
  try {
    return { event: eventName, data: JSON.parse(dataLine) }
  } catch {
    return null
  }
}

async function readSse(
  resp: Response,
  onBlock: (event: string, data: Record<string, any>) => void,
): Promise<void> {
  if (!resp.body) throw new Error('后端未返回流式响应')
  const reader = resp.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const blocks = buffer.split('\n\n')
    buffer = blocks.pop() ?? ''
    for (const block of blocks) {
      const parsed = parseSseBlock(block)
      if (parsed) onBlock(parsed.event, parsed.data)
    }
  }
}

/** 通过统一工作流 SSE 运行上新；onHandoff 收到实时 Agent handoff 事件。 */
export async function runListingWorkflowStream(
  request: ListingWorkflowRequest,
  onHandoff?: (event: ListingStreamEvent) => void,
  onStarted?: (workflowId: string) => void,
): Promise<ListingWorkflowResult> {
  const response = await fetch('/api/workflows/listing/run', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  })
  if (!response.ok) throw new Error(`上新工作流不可用（HTTP ${response.status}）`)
  let done: ListingWorkflowResult | null = null
  let failure: string | null = null
  await readSse(response, (event, data) => {
    if (event === 'started') {
      onStarted?.(String(data.workflow_id ?? ''))
      return
    }
    if (event === 'handoff') {
      onHandoff?.(data as ListingStreamEvent)
      return
    }
    if (event === 'done') {
      done = data as ListingWorkflowResult
      return
    }
    if (event === 'error') failure = String(data.message ?? '上新工作流失败')
  })
  if (failure) throw new Error(failure)
  if (!done) throw new Error('上新工作流未返回结果')
  return done
}
