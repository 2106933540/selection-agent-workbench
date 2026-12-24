import type { Page } from './appConfig'
import type { IconName } from './icons'

export type AssistantSkill = {
  id: string
  label: string
  description: string
  route: Page
  icon: IconName
  permission: string
  permissionLabel: string
  requiredInputs: string[]
  examples: string[]
  available: boolean
}

export type AssistantTask = {
  id: string
  title: string
  goal: string
  skillId: string
  skillLabel: string
  route: Page
  status: string
  message: string
  workflowId: string | null
  requiredInputs: string[]
  missingInputs: string[]
  questions: string[]
  planner: string
  autoRun: boolean
  result: Record<string, unknown> | null
  createdAt: string
  updatedAt: string
}

export type AssistantPlan = {
  skill: AssistantSkill
  skillId: string
  available: boolean
  confidence: number
  matchedKeywords: string[]
  message: string
  route: Page
  requiredInputs: string[]
  missingInputs: string[]
  questions: string[]
  autoRun: boolean
  suggestedPrompt: string
  planner: string
}

type RawSkill = {
  id: string
  label: string
  description: string
  route: Page
  icon: IconName
  permission: string
  permission_label: string
  required_inputs: string[]
  examples: string[]
  available: boolean
}

type RawTask = {
  id: string
  title: string
  goal: string
  skill_id: string
  skill_label: string
  route: Page
  status: string
  message: string
  workflow_id: string | null
  required_inputs?: string[]
  missing_inputs?: string[]
  questions?: string[]
  planner?: string
  auto_run?: boolean
  result?: Record<string, unknown> | null
  created_at: string
  updated_at: string
}

type RawPlan = {
  skill: RawSkill
  skill_id: string
  available: boolean
  confidence: number
  matched_keywords: string[]
  message: string
  route: Page
  required_inputs: string[]
  missing_inputs?: string[]
  questions?: string[]
  auto_run: boolean
  suggested_prompt: string
  planner: string
}

function mapSkill(raw: RawSkill): AssistantSkill {
  return {
    id: raw.id,
    label: raw.label,
    description: raw.description,
    route: raw.route,
    icon: raw.icon,
    permission: raw.permission,
    permissionLabel: raw.permission_label,
    requiredInputs: raw.required_inputs,
    examples: raw.examples,
    available: raw.available,
  }
}

function mapPlan(payload: RawPlan): AssistantPlan {
  return {
    skill: mapSkill(payload.skill),
    skillId: payload.skill_id,
    available: payload.available,
    confidence: payload.confidence,
    matchedKeywords: payload.matched_keywords,
    message: payload.message,
    route: payload.route,
    requiredInputs: payload.required_inputs,
    missingInputs: payload.missing_inputs ?? [],
    questions: payload.questions ?? [],
    autoRun: payload.auto_run,
    suggestedPrompt: payload.suggested_prompt,
    planner: payload.planner,
  }
}

function mapTask(raw: RawTask): AssistantTask {
  return {
    id: raw.id,
    title: raw.title,
    goal: raw.goal,
    skillId: raw.skill_id,
    skillLabel: raw.skill_label,
    route: raw.route,
    status: raw.status,
    message: raw.message,
    workflowId: raw.workflow_id,
    requiredInputs: raw.required_inputs ?? [],
    missingInputs: raw.missing_inputs ?? [],
    questions: raw.questions ?? [],
    planner: raw.planner ?? 'keyword',
    autoRun: Boolean(raw.auto_run),
    result: raw.result ?? null,
    createdAt: raw.created_at,
    updatedAt: raw.updated_at,
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, { credentials: 'include', ...init })
  const text = await response.text()
  let payload: any = {}
  try {
    payload = text ? JSON.parse(text) : {}
  } catch {
    throw new Error(`服务返回了无法解析的内容（HTTP ${response.status}）`)
  }
  if (!response.ok) throw new Error(payload.detail || `请求失败（HTTP ${response.status}）`)
  return payload as T
}

export async function fetchAssistantSkills(): Promise<{ skills: AssistantSkill[]; model: string; llmMode: string }> {
  const payload = await request<{ skills: RawSkill[]; model: string; llm_mode: string }>('/api/assistant/skills')
  return {
    skills: (payload.skills ?? []).map(mapSkill),
    model: payload.model ?? '',
    llmMode: payload.llm_mode ?? '',
  }
}

export async function planAssistantTask(message: string, skillId?: string, context?: Record<string, unknown>): Promise<AssistantPlan> {
  const payload = await request<RawPlan>('/api/assistant/plan', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, skill_id: skillId || undefined, context }),
  })
  return mapPlan(payload)
}


export async function createAssistantTask(message: string, skillId?: string, context?: Record<string, unknown>): Promise<{ task: AssistantTask; plan: AssistantPlan }> {
  const payload = await request<{ task: RawTask; plan: RawPlan }>('/api/assistant/tasks', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, skill_id: skillId || undefined, context }),
  })
  return { task: mapTask(payload.task), plan: mapPlan(payload.plan) }
}

export type AssistantTaskPage = {
  tasks: AssistantTask[]
  total: number
  page: number
  pageSize: number
  hasMore: boolean
  summary: { open: number; attention: number; total: number }
}

export async function fetchAssistantTaskPage(params: { page: number; pageSize: number; status?: string; q?: string }): Promise<AssistantTaskPage> {
  const search = new URLSearchParams({ page: String(params.page), page_size: String(params.pageSize) })
  if (params.status) search.set('status', params.status)
  if (params.q) search.set('q', params.q)
  const payload = await request<{ tasks: RawTask[]; total: number; page: number; page_size: number; has_more: boolean; summary: { open: number; attention: number; total: number } }>(`/api/assistant/tasks?${search.toString()}`)
  return {
    tasks: (payload.tasks ?? []).map(mapTask),
    total: payload.total ?? 0,
    page: payload.page ?? params.page,
    pageSize: payload.page_size ?? params.pageSize,
    hasMore: Boolean(payload.has_more),
    summary: payload.summary ?? { open: 0, attention: 0, total: 0 },
  }
}

export async function fetchAssistantTasks(limit = 8, filters?: { status?: string; q?: string }): Promise<AssistantTask[]> {
  const params = new URLSearchParams({ limit: String(limit) })
  if (filters?.status) params.set('status', filters.status)
  if (filters?.q) params.set('q', filters.q)
  const payload = await request<{ tasks: RawTask[] }>(`/api/assistant/tasks?${params.toString()}`)
  return (payload.tasks ?? []).map(mapTask)
}

export async function continueAssistantTask(id: string, message: string, context?: Record<string, unknown>): Promise<{ task: AssistantTask; plan: AssistantPlan }> {
  const payload = await request<{ task: RawTask; plan: RawPlan }>(`/api/assistant/tasks/${encodeURIComponent(id)}/continue`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, context }),
  })
  return { task: mapTask(payload.task), plan: mapPlan(payload.plan) }
}

export async function updateAssistantTask(id: string, patch: { status?: string; workflowId?: string; result?: Record<string, unknown> }): Promise<AssistantTask> {
  const payload = await request<{ task: RawTask }>(`/api/assistant/tasks/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ status: patch.status, workflow_id: patch.workflowId, result: patch.result }),
  })
  return mapTask(payload.task)
}
