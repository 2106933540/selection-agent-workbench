export function pctText(value: unknown): string {
  return typeof value === 'number' && Number.isFinite(value) ? `${(value * 100).toFixed(1)}%` : '—'
}

export function numText(value: unknown, digits = 0): string {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '—'
}

export function riskColor(level: unknown): string {
  return level === 'high' ? 'red' : level === 'medium' ? 'gold' : 'green'
}

export function usageText(usage?: Record<string, any>): string {
  if (!usage) return '未返回用量'
  const prompt = usage.prompt_tokens
  const completion = usage.completion_tokens
  if (prompt == null && completion == null) return '未返回用量'
  const cost = usage.pricing_configured === false
    ? '未配置费率'
    : (usage.cost == null ? '—' : `${usage.cost} ${usage.currency ?? ''}`.trim())
  return `${Number(prompt ?? 0)} 输入 / ${Number(completion ?? 0)} 输出 · 成本 ${cost}`
}
