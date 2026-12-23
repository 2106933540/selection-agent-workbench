type ChartRow = Record<string, any>

const VERDICT_COLORS: Record<string, string> = {
  recommend: '#49c08a',
  trial: '#e4a445',
  reject: '#f07070',
}

function numeric(value: unknown): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : 0
}

function Donut({ rows }: { rows: { key: string; label: string; value: number }[] }) {
  const total = rows.reduce((sum, row) => sum + row.value, 0)
  const radius = 42
  const circumference = 2 * Math.PI * radius
  let offset = 0
  return <div className="wb-donut-wrap">
    <svg className="wb-donut" viewBox="0 0 120 120" role="img" aria-label="选品结论构成饼图">
      <circle cx="60" cy="60" r={radius} fill="none" stroke="rgba(154,184,220,.10)" strokeWidth="14" />
      {total > 0 && rows.filter(row => row.value > 0).map(row => {
        const length = (row.value / total) * circumference
        const dash = `${length} ${circumference - length}`
        const element = <circle key={row.key} cx="60" cy="60" r={radius} fill="none" stroke={VERDICT_COLORS[row.key] ?? '#93b4f7'} strokeWidth="14" strokeDasharray={dash} strokeDashoffset={-offset} transform="rotate(-90 60 60)" />
        offset += length
        return element
      })}
      <text x="60" y="58" textAnchor="middle" className="wb-donut-value">{total}</text>
      <text x="60" y="74" textAnchor="middle" className="wb-donut-label">SKU</text>
    </svg>
    <div className="wb-donut-legend">
      {rows.map(row => <div key={row.key}><span style={{ background: VERDICT_COLORS[row.key] ?? '#93b4f7' }} /><b>{row.label}</b><small>{row.value}</small></div>)}
    </div>
  </div>
}

function Bars({ rows, formatter }: { rows: { label: string; value: number }[]; formatter?: (value: number) => string }) {
  const max = Math.max(...rows.map(row => row.value), 0.001)
  return <div className="wb-bar-list">
    {rows.map(row => <div className="wb-bar-row" key={row.label}>
      <span className="wb-bar-label">{row.label}</span>
      <div className="wb-bar-track"><div className="wb-bar-fill" style={{ width: `${Math.max(0, Math.min(100, (row.value / max) * 100))}%` }} /></div>
      <small>{formatter ? formatter(row.value) : row.value}</small>
    </div>)}
  </div>
}

export default function SelectionCharts({ conclusions, findings }: { conclusions: ChartRow[]; findings: ChartRow[] }) {
  const verdicts = [
    { key: 'recommend', label: '主推', value: conclusions.filter(row => row.verdict === 'recommend').length },
    { key: 'trial', label: '试销', value: conclusions.filter(row => row.verdict === 'trial').length },
    { key: 'reject', label: '暂缓/放弃', value: conclusions.filter(row => row.verdict === 'reject' || row.verdict === 'reject_or_drop').length },
  ]
  const margins = conclusions
    .filter(row => typeof row.gross_margin_rate === 'number')
    .map(row => ({ label: String(row.sku || '—'), value: numeric(row.gross_margin_rate) }))
  const riskRows = ['high', 'medium', 'low'].map(level => ({
    label: level === 'high' ? '高风险' : level === 'medium' ? '中风险' : '低风险',
    value: findings.filter(row => row.level === level).length,
  }))
  return <div className="wb-chart-grid">
    <div className="wb-chart-panel">
      <div className="wb-chart-head"><b>结论构成</b><small>主推 / 试销 / 暂缓</small></div>
      <Donut rows={verdicts} />
    </div>
    <div className="wb-chart-panel">
      <div className="wb-chart-head"><b>毛利率</b><small>按 SKU</small></div>
      {margins.length ? <Bars rows={margins} formatter={value => `${(value * 100).toFixed(1)}%`} /> : <div className="wb-chart-empty">暂无可计算的毛利率</div>}
    </div>
    <div className="wb-chart-panel">
      <div className="wb-chart-head"><b>风险分布</b><small>按等级</small></div>
      <Bars rows={riskRows} />
    </div>
  </div>
}
