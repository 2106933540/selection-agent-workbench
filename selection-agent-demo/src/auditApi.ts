export type AuditLog = {
  id: string
  org_id: string
  user_id: string
  actor_name: string
  action: string
  resource_type: string
  resource_id: string
  detail: Record<string, unknown>
  request_id: string
  created_at: string
}

export async function fetchAuditLogs(filters: { action?: string; resource_type?: string; resource_id?: string; limit?: number } = {}): Promise<AuditLog[]> {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(filters)) {
    if (value !== undefined && String(value).trim()) params.set(key, String(value))
  }
  const response = await fetch(`/api/audit/logs?${params.toString()}`, { credentials: 'include' })
  const text = await response.text()
  let payload: Record<string, unknown> = {}
  try { payload = text ? JSON.parse(text) : {} } catch { payload = { detail: text } }
  if (!response.ok) throw new Error(String(payload.detail || `审计日志加载失败（HTTP ${response.status}）`))
  return Array.isArray(payload.items) ? payload.items as AuditLog[] : []
}

export async function deleteAuditLogs(ids: string[]): Promise<{ deleted: number; skipped: number }> {
  const response = await fetch('/api/audit/logs/batch-delete', { method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ids }) })
  const payload = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(String(payload.detail || `删除审计日志失败（HTTP ${response.status}）`))
  return payload
}
