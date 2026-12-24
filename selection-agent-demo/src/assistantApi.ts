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

export type AssistantPlan = {
  skill: AssistantSkill
  skillId: string
  available: boolean
  confidence: number
  matchedKeywords: string[]
  message: string
  route: Page
  requiredInputs: string[]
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

type RawPlan = {
  skill: RawSkill
  skill_id: string
  available: boolean
  confidence: number
  matched_keywords: string[]
  message: string
  route: Page
  required_inputs: string[]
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

export async function planAssistantTask(message: string, skillId?: string): Promise<AssistantPlan> {
  const payload = await request<RawPlan>('/api/assistant/plan', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, skill_id: skillId || undefined }),
  })
  return {
    skill: mapSkill(payload.skill),
    skillId: payload.skill_id,
    available: payload.available,
    confidence: payload.confidence,
    matchedKeywords: payload.matched_keywords,
    message: payload.message,
    route: payload.route,
    requiredInputs: payload.required_inputs,
    autoRun: payload.auto_run,
    suggestedPrompt: payload.suggested_prompt,
    planner: payload.planner,
  }
}
