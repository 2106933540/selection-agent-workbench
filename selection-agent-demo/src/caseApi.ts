export type CaseTask = {
  id: string
  goal: string
  skill_id: string
  skill_label: string
  status: string
  message: string
  workflow_id: string | null
  created_at: string
  updated_at: string
}

export type CaseSummary = {
  id: string
  kind: 'selection' | 'listing' | 'market' | 'review'
  title: string
  sku: string
  product_name: string
  channel: string
  stage: string
  stage_key: string
  next_role: string | null
  next_role_label: string
  next_action: string
  action_type: string
  status: 'open' | 'completed' | 'rejected'
  summary: string
  risk_level: string
  created_by: string
  created_at: string
  updated_at: string
  age_hours: number
  due_at: string
  sla_hours: number
  overdue: boolean
  evidence_count: number
  artifact_count: number
  pending_approval_count: number
  selection_workflow_id: string | null
  selection_session_id: string | null
  handoff_id: string | null
  listing_workflow_id: string | null
  review_workflow_id: string | null
  market_workflow_id: string | null
  workflow_ids: string[]
  key_metrics: {
    gross_margin_rate?: number | null
    expected_gross_margin_rate?: number | null
    risk_total?: number | null
    recommend_count?: number | null
    sku_count?: number | null
    readiness_score?: number | null
    compliance_status?: string | null
    actual_units_sold?: number | null
    return_rate_delta?: number | null
  }
  tasks: CaseTask[]
  my_action: boolean
}

export type CaseDetail = CaseSummary & {
  handoff: Record<string, any> | null
  handoffs: Record<string, any>[]
  approvals: Record<string, any>[]
  evidence: Record<string, any>[]
  timeline: { at: string; kind: string; title: string; by: string }[]
  workflows: { id: string; type: string; title: string; status: string; current_step: string; sku: string; created_at: string; updated_at: string }[]
}

async function request<T>(path: string): Promise<T> {
  const response = await fetch(path, { credentials: 'include' })
  const payload = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(String(payload.detail || `请求失败（HTTP ${response.status}）`))
  return payload as T
}

export function fetchCases(scope: 'mine' | 'all' = 'mine'): Promise<{ cases: CaseSummary[]; summary: { mine: number; overdue: number; open: number; completed: number; total: number }; role: string }> {
  return request(`/api/cases?scope=${scope === 'all' ? 'all' : 'mine'}`)
}

export function fetchCase(caseId: string): Promise<CaseDetail> {
  return request(`/api/cases/${encodeURIComponent(caseId)}`)
}

