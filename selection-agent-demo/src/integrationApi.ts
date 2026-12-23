/** 外部连接器：状态、发布包/网关、客服 feed、竞品 feed。 */

export interface IntegrationStatus {
  publish: { configured: boolean; mode: string; description: string }
  customer_feedback: { configured: boolean; mode: string; description: string }
  competitor: { configured: boolean; mode: string; description: string }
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

export async function fetchIntegrationStatus(): Promise<IntegrationStatus> {
  return jsonRequest('/api/integrations/status')
}

export async function publishWorkflow(workflowId: string, note = ''): Promise<Record<string, any>> {
  return jsonRequest(`/api/integrations/publish/${encodeURIComponent(workflowId)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ operator: 'human', note }),
  })
}

export async function syncCustomerFeedback(): Promise<Record<string, any>> {
  return jsonRequest('/api/integrations/customer/sync', { method: 'POST' })
}

export async function syncCompetitorSnapshots(): Promise<Record<string, any>> {
  return jsonRequest('/api/integrations/competitor/sync', { method: 'POST' })
}

export async function fetchCompetitorSnapshots(): Promise<Record<string, any>[]> {
  const payload = await jsonRequest<{ items: Record<string, any>[] }>('/api/integrations/competitor')
  return payload.items ?? []
}
