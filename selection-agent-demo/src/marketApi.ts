/** 平台导出 CSV 市场对比。 */

export interface MarketCsvPayload {
  name: string
  file_name: string
  headers: string[]
  rows: string[][]
}

export interface MarketCompareRequest {
  platform: '淘宝' | '京东'
  category: string
  segments: MarketCsvPayload[]
  source_note?: string
  pack_id?: string
}

export interface MarketSegment {
  name: string
  file_name: string
  row_count: number
  usable_count: number
  column_mapping: Record<string, string>
  missing_fields: string[]
  sales_metric: string
  metrics: {
    price: { avg: number | null; median: number | null; min: number | null; max: number | null }
    sales: { avg: number | null; median: number | null; total: number | null }
    rating: { avg: number | null }
    reviews: { avg: number | null; median: number | null; total: number | null }
    return_rate: { avg: number | null }
  }
  review_themes: { theme: string; count: number }[]
  top_products: { title: string; price: number | null; sales: number | null; rating: number | null; reviews: number | null; shop: string; url: string }[]
}

export interface MarketComparisonResult {
  workflow_id: string
  platform: string
  category: string
  source_note: string
  pack_id?: string
  source_type: string
  segments: MarketSegment[]
  scoring: {
    metric: string | null
    components: { name: string; label: string; weight: number; first: number; second: number }[]
    first_score: number
    second_score: number
    score_diff: number
    winner: string | null
    confidence: string
  }
  recommendation: {
    segment: string | null
    confidence: string
    summary: string
    summary_source: string
    reasons: string[]
    limitations: string[]
  }
  usage: Record<string, any>
  approval_required: boolean
  approval_status: string
  created_at: string
}

export async function runMarketComparison(request: MarketCompareRequest): Promise<MarketComparisonResult> {
  const response = await fetch('/api/ops/market/compare', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  })
  if (!response.ok) {
    let detail = `对比失败（HTTP ${response.status}）`
    try {
      const payload = await response.json()
      if (payload.detail) detail = String(payload.detail)
    } catch {
      /* 保留状态码提示 */
    }
    throw new Error(detail)
  }
  return response.json() as Promise<MarketComparisonResult>
}
