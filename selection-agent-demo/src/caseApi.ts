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
  comment_count: number
  mentions_me: number
  policy_status: 'pass' | 'fail' | 'unknown'
  policy_checks: PolicyCheck[]
  dataset_id: string | null
  dataset_name: string
  dataset: { id: string; name: string; kind?: string; kind_label?: string; version?: number; row_count: number; valid_count: number; quality_score: number; file_name: string } | null
  datasets: { id: string; name: string; kind: string; kind_label: string; version: number; lineage_id: string; row_count: number; valid_count: number; quality_score: number; file_name: string }[]
  dataset_ids: string[]
}

export type PolicyCheck = {
  key: string
  label: string
  actual: number | null
  expected: string
  passed: boolean | null
}

export type CasePolicy = {
  org_id: string
  operator_sla_hours: number
  manager_sla_hours: number
  listing_sla_hours: number
  min_gross_margin: number
  max_risk_total: number
  updated_by: string
  updated_at: string
}

export type MentionableUser = { id: string; name: string; username: string; role: string; role_label: string }

export type CaseComment = {
  id: string
  case_id: string
  author_id: string
  author_name: string
  author_role: string
  body: string
  mentions: MentionableUser[]
  created_at: string
}

export type CaseReminder = {
  id: string
  workflow_id: string
  target_role: string
  target_user: string
  level: 'info' | 'attention' | 'urgent'
  message: string
  status: string
  created_by: string
  created_at: string
  due_at: string
  source: string
  dedupe_key: string
  resolved_at: string
}

export type CaseDetail = CaseSummary & {
  handoff: Record<string, any> | null
  handoffs: Record<string, any>[]
  approvals: Record<string, any>[]
  evidence: Record<string, any>[]
  timeline: { at: string; kind: string; title: string; by: string }[]
  workflows: { id: string; type: string; title: string; status: string; current_step: string; sku: string; created_at: string; updated_at: string }[]
  comments: CaseComment[]
  reminders: CaseReminder[]
  lineage?: { gross_margin_rate?: { label: string; value: number | null; formula: string; status: string; sources: { dataset_id: string; dataset_name: string; dataset_version: number; row: number; sku: string; price: number; cost: number; computed: number; field: string }[] } }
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

async function send<T>(path: string, body: Record<string, unknown>, method = 'POST'): Promise<T> {
  const response = await fetch(path, { method, credentials: 'include', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  const payload = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(String(payload.detail || `请求失败（HTTP ${response.status}）`))
  return payload as T
}

export function fetchMentionableUsers(): Promise<{ users: MentionableUser[] }> {
  return request('/api/cases/mentionable-users')
}

export async function createCaseComment(caseId: string, body: string): Promise<CaseComment> {
  const payload = await send<{ comment: CaseComment }>(`/api/cases/${encodeURIComponent(caseId)}/comments`, { body })
  return payload.comment
}

export function nudgeCase(caseId: string, payload: { message?: string; urgent?: boolean }): Promise<{ reminder: CaseReminder; case_id: string }> {
  return send(`/api/cases/${encodeURIComponent(caseId)}/nudge`, payload)
}


export function fetchCasePolicy(): Promise<{ policy: CasePolicy; defaults: Partial<CasePolicy> }> {
  return request('/api/policies/case')
}

export function updateCasePolicy(payload: Pick<CasePolicy, 'operator_sla_hours' | 'manager_sla_hours' | 'listing_sla_hours' | 'min_gross_margin' | 'max_risk_total'>): Promise<{ policy: CasePolicy }> {
  return send('/api/policies/case', payload, 'PUT')
}
