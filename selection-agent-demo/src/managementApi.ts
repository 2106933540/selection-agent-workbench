import type { ApprovalItem, WorkflowSummary } from './workflowApi'

export type Handoff = {
  id: string
  selection_workflow_id: string
  status: string
  from_role: string
  to_role: string
  created_by: string
  created_at: string
  accepted_by: string
  accepted_at: string
  listing_workflow_id: string
  priority: string
  due_at: string
  assignee: string
  assigned_by: string
  assigned_at: string
  payload: Record<string, any>
  selection?: {
    title?: string
    sku?: string
    channel?: string
    context?: Record<string, any>
    result?: Record<string, any>
  }
}

export type TeamMember = {
  username: string
  name: string
  role: string
  role_label: string
}

export type Reminder = {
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

export type SlaStatus = {
  auto_escalation_enabled: boolean
  interval_minutes: number
  approval_sla_hours: number
  handoff_sla_hours: number
  reminder_sla_hours: number
  pending_selection_confirmations: number
  pending_approvals: number
  pending_approvals_overdue: number
  pending_handoffs: number
  unassigned_handoffs: number
  pending_handoffs_overdue: number
  accepted_handoffs_stale: number
  open_reminders: number
  open_reminders_overdue: number
  checked_at: string
}

export type ManagementOverview = {
  generated_at: string
  counts: Record<string, number>
  sla: SlaStatus
  workflows: WorkflowSummary[]
  approvals: ApprovalItem[]
  handoffs: Handoff[]
  reminders: Reminder[]
}

async function jsonOrThrow(response: Response): Promise<any> {
  const text = await response.text()
  let payload: any = {}
  try { payload = text ? JSON.parse(text) : {} } catch { payload = { detail: text } }
  if (!response.ok) throw new Error(payload.detail || `请求失败（HTTP ${response.status}）`)
  return payload
}

export async function fetchManagementOverview(): Promise<ManagementOverview> {
  return jsonOrThrow(await fetch('/api/management/overview', { credentials: 'include' }))
}

export async function fetchMyReminders(): Promise<Reminder[]> {
  const payload = await jsonOrThrow(await fetch('/api/management/my-reminders', { credentials: 'include' }))
  return Array.isArray(payload.reminders) ? payload.reminders : []
}

export async function createReminder(input: { workflow_id?: string; target_role?: string; level?: string; message: string; due_at?: string }): Promise<Reminder> {
  const payload = await jsonOrThrow(await fetch('/api/management/reminders', {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  }))
  return payload.reminder as Reminder
}

export async function ackReminder(reminderId: string): Promise<Reminder> {
  const payload = await jsonOrThrow(await fetch(`/api/management/reminders/${encodeURIComponent(reminderId)}/ack`, {
    method: 'POST',
    credentials: 'include',
  }))
  return payload.reminder as Reminder
}

export async function fetchHandoffs(status?: string): Promise<Handoff[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : ''
  const payload = await jsonOrThrow(await fetch(`/api/workflows/handoffs${query}`, { credentials: 'include' }))
  return Array.isArray(payload.handoffs) ? payload.handoffs : []
}

export async function acceptHandoff(handoffId: string): Promise<Handoff> {
  const payload = await jsonOrThrow(await fetch(`/api/workflows/handoffs/${encodeURIComponent(handoffId)}/accept`, {
    method: 'POST',
    credentials: 'include',
  }))
  return payload.handoff as Handoff
}

export async function fetchTeam(role?: string): Promise<TeamMember[]> {
  const query = role ? `?role=${encodeURIComponent(role)}` : ''
  const payload = await jsonOrThrow(await fetch(`/api/management/team${query}`, { credentials: 'include' }))
  return Array.isArray(payload.members) ? payload.members : []
}

export async function reassignHandoff(handoffId: string, assignee: string, note = ''): Promise<Handoff> {
  const payload = await jsonOrThrow(await fetch(`/api/management/handoffs/${encodeURIComponent(handoffId)}/reassign`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ assignee, note }),
  }))
  return payload.handoff as Handoff
}

export async function setHandoffPriority(handoffId: string, priority: string, dueAt = ''): Promise<Handoff> {
  const payload = await jsonOrThrow(await fetch(`/api/management/handoffs/${encodeURIComponent(handoffId)}/priority`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ priority, due_at: dueAt }),
  }))
  return payload.handoff as Handoff
}

export async function runEscalation(note = ''): Promise<{ created_count: number; snapshot: SlaStatus }> {
  return jsonOrThrow(await fetch('/api/management/escalate', {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ note }),
  }))
}

export async function sendManagementChat(message: string): Promise<{ answer: string; model?: string; usage?: Record<string, any>; actions?: Record<string, any>[] }> {
  return jsonOrThrow(await fetch('/api/management/agent/chat', {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message }),
  }))
}
