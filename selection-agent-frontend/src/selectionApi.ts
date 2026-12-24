/**
 * 选品 Agent 流水线适配器：消费 /api/run 的 SSE，返回 done.artifacts。
 * 只负责传输；结构化展示由 App.tsx 基于 report 字段完成。
 */

export interface SelectionTraceEvent {
  type: string
  tool_name?: string
  ok?: boolean | null
  summary?: string
  error?: string | null
  error_type?: string | null
  fallback_used?: boolean
  duration_ms?: number
  arguments?: Record<string, unknown>
  [key: string]: unknown
}

export interface SelectionDone {
  session_id?: string
  parent_session_id?: string
  pack_id?: string
  status?: string
  final_answer?: string
  artifacts?: Record<string, any>
  usage?: Record<string, any>
  error?: string | null
}

export interface SelectionRunResult {
  done: SelectionDone
  events: SelectionTraceEvent[]
  suggestions: string[]
}

export interface SelectionRunRequest {
  message: string
  raw_text?: string
  file_names?: string[]
  data_source?: 'file' | 'database' | 'mixed'
  session_id?: string
  pack_id?: string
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

/**
 * 运行选品 Agent。首轮使用资料（raw_text 或 file_names），后续追问可带 session_id。
 */
export async function runSelectionAnalysis(
  request: SelectionRunRequest,
  onTrace?: (event: SelectionTraceEvent) => void,
): Promise<SelectionRunResult> {
  const events: SelectionTraceEvent[] = []
  let done: SelectionDone | null = null
  let failure: string | null = null
  let suggestions: string[] = []

  const resp = await fetch('/api/run', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  })
  if (!resp.ok) throw new Error(`选品后端 /api/run 不可用（HTTP ${resp.status}）`)

  await readSse(resp, (event, data) => {
    if (event === 'error') {
      failure = String(data.message ?? '选品 Agent 运行失败')
      return
    }
    if (event === 'done') {
      done = data as SelectionDone
      return
    }
    if (event === 'suggestions') {
      const items = (data as { items?: unknown }).items
      suggestions = Array.isArray(items) ? items.map(item => String(item)) : []
      return
    }
    if (event !== 'trace') return
    const trace = data as SelectionTraceEvent
    events.push(trace)
    onTrace?.(trace)
  })

  if (failure) throw new Error(failure)
  if (!done) throw new Error('选品后端未返回运行结果')
  return { done, events, suggestions }
}
