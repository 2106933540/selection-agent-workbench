export type CopilotThreadSummary = {
  id: string
  domain: string
  title: string
  updated_at: string
  created_at: string
  message_count: number
  last_message: string
}

export type CopilotAction = {
  type: string
  label: string
  description?: string
  auto?: boolean
  instruction?: string
}

export type CopilotToolEvent = {
  name: string
  ok?: boolean
  summary?: string | null
}

export type CopilotMessage = {
  role: 'user' | 'agent'
  text: string
  actions?: CopilotAction[]
  tool_events?: CopilotToolEvent[]
  created_at?: string
}

async function parse<T>(response: Response): Promise<T> {
  const text = await response.text()
  let payload: Record<string, any> = {}
  try { payload = text ? JSON.parse(text) : {} } catch { payload = { detail: text } }
  if (!response.ok) throw new Error(String(payload.detail || `请求失败（HTTP ${response.status}）`))
  return payload as T
}

export async function fetchCopilotThreads(): Promise<CopilotThreadSummary[]> {
  const payload = await parse<{ threads?: CopilotThreadSummary[] }>(await fetch('/api/ops/copilot/threads', { credentials: 'include' }))
  return Array.isArray(payload.threads) ? payload.threads : []
}

export async function fetchCopilotThread(threadId: string): Promise<CopilotMessage[]> {
  const payload = await parse<{ messages?: CopilotMessage[] }>(await fetch(`/api/ops/copilot/threads/${encodeURIComponent(threadId)}`, { credentials: 'include' }))
  return Array.isArray(payload.messages) ? payload.messages : []
}

export async function renameCopilotThread(threadId: string, title: string): Promise<void> {
  await parse(await fetch(`/api/ops/copilot/threads/${encodeURIComponent(threadId)}`, {
    method: 'PATCH',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ title }),
  }))
}

export async function deleteCopilotThread(threadId: string): Promise<void> {
  await parse(await fetch(`/api/ops/copilot/threads/${encodeURIComponent(threadId)}`, {
    method: 'DELETE',
    credentials: 'include',
  }))
}
