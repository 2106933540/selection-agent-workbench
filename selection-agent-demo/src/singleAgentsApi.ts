export type SingleAgentSummary = {
  id: string
  name: string
  page: string
  status: string
  description: string
  available: boolean
  metrics?: Record<string, string | number>
  latest?: { id?: string; title?: string; status?: string; updated_at?: string; result?: Record<string, unknown> } | null
  schedule?: { enabled: boolean; interval_minutes: number; mode: string }
}

export type CompetitorSnapshot = {
  id: string
  sku: string
  name: string
  price: number | null
  rating: number | null
  reviews_count: number | null
  source: string
  captured_at: string
}

export type CompetitorAlert = {
  key: string
  sku: string
  name: string
  type: string
  severity: string
  message: string
  previous: number
  latest: number
  delta: number
}

export type CompetitorAnalysis = {
  agent: string
  status?: string
  snapshot_count: number
  history_count: number
  price_band: { low: number | null; median: number | null; high: number | null; sample_count: number }
  own_price?: number | null
  own_sku?: string
  position: string
  alerts: CompetitorAlert[]
  severity: string
  summary: string
  recommendations: string[]
  latest_snapshots: CompetitorSnapshot[]
  workflow_id?: string
  sync?: { status?: string; reason?: string } | null
}

export type AutomationRule = { id: string; label: string; description: string }
export type AutomationRun = {
  agent: string
  workflow_id: string
  checked_at: string
  summary: string
  sla_created: number
  material_reminders: { handoff_id: string; sku: string; missing: string; reminder_id: string }[]
  competitor: { workflow_id?: string; alerts: number; severity?: string; status?: string }
  no_auto_publish: boolean
}

async function parse<T>(response: Response): Promise<T> {
  const text = await response.text()
  let payload: Record<string, any> = {}
  try { payload = text ? JSON.parse(text) : {} } catch { payload = { detail: text } }
  if (!response.ok) throw new Error(String(payload.detail || `请求失败（HTTP ${response.status}）`))
  return payload as T
}

export async function fetchAgentOverview(): Promise<{ agents: SingleAgentSummary[]; model: string; llm_mode: string }> {
  return parse(await fetch('/api/agents/overview', { credentials: 'include' }))
}

export async function fetchCompetitorOverview(): Promise<{
  snapshots: CompetitorSnapshot[]
  analysis: CompetitorAnalysis
  feed: { configured: boolean; mode: string; description: string } | null
  latest_workflow: { id: string; title: string; status: string } | null
}> {
  return parse(await fetch('/api/ops/competitor/overview', { credentials: 'include' }))
}

export async function analyzeCompetitor(payload: { sync: boolean; own_price?: number | null; own_sku?: string }): Promise<CompetitorAnalysis> {
  return parse(await fetch('/api/ops/competitor/analyze', {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  }))
}

export async function syncCompetitorFeed(): Promise<{ status: string; count?: number; reason?: string }> {
  return parse(await fetch('/api/integrations/competitor/sync', { method: 'POST', credentials: 'include' }))
}

export async function fetchAutomationOverview(): Promise<{
  rules: AutomationRule[]
  latest_workflow: { id: string; title: string; status: string; result?: Record<string, unknown>; updated_at?: string } | null
  schedule: { enabled: boolean; interval_minutes: number; scheduler_mode: string }
}> {
  return parse(await fetch('/api/ops/automation/overview', { credentials: 'include' }))
}

export async function runAutomation(): Promise<AutomationRun> {
  return parse(await fetch('/api/ops/automation/run', { method: 'POST', credentials: 'include' }))
}
