/** 统一工作流、审批队列、步骤回放与上线复盘 API。 */

export interface ApprovalDiffItem {
  field: string
  before: unknown
  after: unknown
}

export interface ApprovalItem {
  id: string
  workflow_id: string
  artifact_id: string
  artifact_type: string
  title: string
  status: 'pending' | 'approved' | 'rejected'
  requested_by: string
  created_at: string
  decided_at: string
  decided_by: string
  comment: string
  diff: { kind?: string; items?: ApprovalDiffItem[] }
  workflow_type: string
  sku: string
  channel: string
  workflow_title: string
  owner_role?: string
  created_by?: string
}

export interface WorkflowStep {
  id: number
  workflow_id: string
  seq: number
  agent: string
  status: string
  duration_ms: number
  summary: string
  source: string
  usage: Record<string, any>
  created_at: string
}

export interface WorkflowEvent {
  id: number
  workflow_id: string
  seq: number
  event_type: string
  agent: string
  payload: Record<string, any>
  created_at: string
}

export interface WorkflowRecord {
  id: string
  type: string
  status: string
  current_step: string
  title: string
  product_id: string
  sku: string
  channel: string
  created_at: string
  updated_at: string
  created_by?: string
  owner_role?: string
  context: Record<string, any>
  result: Record<string, any>
  usage: Record<string, any>
  error: string
  steps: WorkflowStep[]
  events: WorkflowEvent[]
  artifacts: { id: string; workflow_id: string; artifact_type: string; version: number; payload: Record<string, any>; evidence_ids: string[]; created_by: string; created_at: string }[]
  evidence: { id: string; workflow_id: string; source_type: string; source_id: string; snippet: string; location: string; captured_at: string }[]
  approvals: ApprovalItem[]
}

export interface WorkflowSummary {
  id: string
  type: string
  status: string
  title: string
  sku: string
  channel: string
  created_at: string
  updated_at: string
  created_by?: string
  owner_role?: string
  result: { sku?: string; product_name?: string; channel?: string; plan_readiness?: number; compliance_status?: string; pack_id?: string; metrics?: Record<string, any>; selection_session_id?: string }
  usage: Record<string, any>
}

async function jsonRequest<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init)
  if (!response.ok) {
    let detail = `请求失败（HTTP ${response.status}）`
    try {
      const payload = await response.json()
      if (payload.detail) detail = String(payload.detail)
    } catch {
      /* 保留状态码提示 */
    }
    throw new Error(detail)
  }
  return response.json() as Promise<T>
}

export async function fetchApprovals(status = 'pending'): Promise<ApprovalItem[]> {
  const payload = await jsonRequest<{ approvals: ApprovalItem[] }>(`/api/workflows/approvals?status=${encodeURIComponent(status)}`)
  return payload.approvals ?? []
}

export async function decideApproval(id: string, decision: 'approved' | 'rejected', comment = ''): Promise<{ approval: ApprovalItem; workflow: WorkflowRecord }> {
  return jsonRequest(`/api/workflows/approvals/${encodeURIComponent(id)}/decision`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ decision, comment }),
  })
}

export async function decideApprovalBatch(ids: string[], decision: 'approved' | 'rejected', comment = ''): Promise<{ decided: ApprovalItem[]; missing: string[] }> {
  return jsonRequest('/api/workflows/approvals/batch', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ approval_ids: ids, decision, comment }),
  })
}

export async function fetchWorkflows(type = '', limit = 30): Promise<WorkflowSummary[]> {
  const params = new URLSearchParams()
  if (type) params.set('type', type)
  params.set('limit', String(limit))
  const payload = await jsonRequest<{ workflows: WorkflowSummary[] }>(`/api/workflows?${params.toString()}`)
  return payload.workflows ?? []
}

export async function fetchWorkflow(id: string): Promise<WorkflowRecord> {
  return jsonRequest(`/api/workflows/${encodeURIComponent(id)}`)
}

export async function importSelectionWorkflow(sessionId: string): Promise<WorkflowRecord> {
  return jsonRequest(`/api/workflows/selection/${encodeURIComponent(sessionId)}/import`, { method: 'POST' })
}

export async function confirmSelection(sessionId: string): Promise<{ workflow: WorkflowRecord }> {
  return jsonRequest(`/api/workflows/selection/${encodeURIComponent(sessionId)}/confirm`, { method: 'POST' })
}

export async function controlWorkflow(id: string, action: 'pause' | 'resume' | 'takeover', reason = ''): Promise<WorkflowRecord> {
  return jsonRequest(`/api/workflows/${encodeURIComponent(id)}/${action}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ actor: 'human', reason }),
  })
}

export interface ReviewRequest {
  workflow_id: string
  actual_units_sold: number
  actual_return_rate: number
  actual_rating?: number | null
  period_days: number
  notes?: string
}

export interface ReviewResult {
  workflow_id: string
  source_listing_workflow_id: string
  sku: string
  channel: string
  baseline: Record<string, any>
  actuals: Record<string, any>
  variance: Record<string, any>
  findings: { severity: string; code: string; message: string; suggestion: string }[]
  proposals: { target: string; change: string; reason: string; status: string }[]
  agent_summary?: string
  model?: string
  status: string
  approval_required: boolean
  approval_status: string
  usage: Record<string, any>
}

export async function runPostLaunchReview(request: ReviewRequest): Promise<ReviewResult> {
  return jsonRequest('/api/workflows/review', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  })
}
