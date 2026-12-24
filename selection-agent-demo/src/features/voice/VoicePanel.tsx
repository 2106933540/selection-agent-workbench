import { Button, Tag } from 'antd'

export type Feedback = { id: string; kind: '商品评价' | '退货原因' | '咨询记录'; text: string }
export type VoiceTheme = { name: string; count: number; evidence: Feedback[] }
export type VoiceResult = { sample_count: number; themes: VoiceTheme[] }

type VoicePanelProps = {
  voiceResult: VoiceResult | null
  onAddThemeTask: (themeName: string) => void
}

export default function VoicePanel({ voiceResult, onAddThemeTask }: VoicePanelProps) {
  if (!voiceResult) return null
  return (
    <div className="ops-themes">
      <b>主题归因 · {voiceResult.sample_count} 条样本</b>
      {voiceResult.themes.map(theme => <div className="ops-theme" key={theme.name}>
        <div><b>{theme.name}</b><Button size="small" onClick={() => onAddThemeTask(theme.name)}>加入任务</Button></div>
        <Tag>{theme.count} 条</Tag>
        {theme.evidence.slice(0, 3).map(item => <blockquote key={`${item.id}-${item.text}`}>{item.text}<small>{item.kind} · {item.id}</small></blockquote>)}
      </div>)}
    </div>
  )
}
