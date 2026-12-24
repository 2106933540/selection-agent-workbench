import { Button, Tag } from 'antd'

export type Feedback = { id: string; kind: '商品评价' | '退货原因' | '咨询记录'; text: string }
export type VoiceTheme = { name: string; count: number; evidence: Feedback[] }
export type VoiceResult = {
  sample_count: number
  themes: VoiceTheme[]
  summary?: string
  recommendations?: string[]
  workflow_id?: string
  method?: string
  model?: string
  usage?: Record<string, any>
}

type VoicePanelProps = {
  voiceResult: VoiceResult | null
  onAddThemeTask: (themeName: string) => void
  onOpenWorkflow?: (workflowId: string) => void
}

export default function VoicePanel({ voiceResult, onAddThemeTask, onOpenWorkflow }: VoicePanelProps) {
  if (!voiceResult) return null
  return (
    <div className="ops-themes">
      {voiceResult.summary && <div className="wb-agent-summary"><b>Agent 归因摘要</b><p>{voiceResult.summary}</p>{voiceResult.recommendations?.length ? <ul>{voiceResult.recommendations.map((item, index) => <li key={index}>{item}</li>)}</ul> : null}{voiceResult.workflow_id && onOpenWorkflow ? <Button size="small" type="link" onClick={() => onOpenWorkflow(voiceResult.workflow_id!)}>查看归因工作流</Button> : null}</div>}
      <b>主题归因 · {voiceResult.sample_count} 条样本</b>
      {voiceResult.themes.map(theme => <div className="ops-theme" key={theme.name}>
        <div><b>{theme.name}</b><Button size="small" onClick={() => onAddThemeTask(theme.name)}>加入任务</Button></div>
        <Tag>{theme.count} 条</Tag>
        {theme.evidence.slice(0, 3).map(item => <blockquote key={`${item.id}-${item.text}`}>{item.text}<small>{item.kind} · {item.id}</small></blockquote>)}
      </div>)}
    </div>
  )
}
