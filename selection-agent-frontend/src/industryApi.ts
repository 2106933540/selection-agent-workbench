/** 行业包列表与切换。 */

export interface IndustryPack {
  id: string
  name: string
  short_name: string
  description: string
  demo_product: { sku?: string; name?: string }
  labels: Record<string, string>
  review_themes: Record<string, string[]>
  market_template: { headers?: string[]; rows?: string[][] }
  review: Record<string, number>
  review_keywords: Record<string, string[]>
}

export async function fetchIndustryPacks(): Promise<{ packs: IndustryPack[]; default: string }> {
  const response = await fetch('/api/industry/packs')
  if (!response.ok) throw new Error(`行业包列表加载失败（HTTP ${response.status}）`)
  return response.json() as Promise<{ packs: IndustryPack[]; default: string }>
}
