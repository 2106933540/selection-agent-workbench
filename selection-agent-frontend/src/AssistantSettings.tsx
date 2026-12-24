import { useEffect } from 'react'
import type { AuthUser } from './authApi'
import type { IndustryPack } from './industryApi'
import AppIcon from './icons'
import { ROLE_META, permissionLabels } from './roleMeta'

type Props = {
  user: AuthUser
  activePack: IndustryPack | null
  industryPacks: IndustryPack[]
  packId: string
  backendReady: boolean
  modelLabel: string
  onSwitchPack: (packId: string) => void
  onClose: () => void
  onProfessional: () => void
  onLogout: () => Promise<void> | void
}

export default function AssistantSettings({ user, activePack, industryPacks, packId, backendReady, modelLabel, onSwitchPack, onClose, onProfessional, onLogout }: Props) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') onClose() }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])

  const meta = ROLE_META[user.role]
  const labels = permissionLabels(user.permissions, 8)

  return <div className="asst-settings-layer">
    <button type="button" className="asst-settings-backdrop" aria-label="关闭设置" onClick={onClose} />
    <aside className="asst-settings-panel" role="dialog" aria-modal="true" aria-label="AI 助理设置">
      <header className="asst-settings-head">
        <div><span className="asst-settings-eyebrow">ACCOUNT & WORKSPACE</span><h2>设置</h2></div>
        <button type="button" className="asst-icon-button" aria-label="关闭设置" onClick={onClose}><AppIcon name="close" size={18} /></button>
      </header>

      <section className="asst-settings-section">
        <div className="asst-settings-profile">
          <span className="asst-settings-avatar">{user.name.slice(0, 1)}</span>
          <div><b>{user.name}</b><small>{user.role_label} · {activePack?.name ?? '当前行业包'}</small></div>
          <span className="asst-settings-role-chip"><AppIcon name={meta.icon} size={12} />{meta.label}</span>
        </div>
        <p className="asst-settings-note">{meta.description}</p>
      </section>

      <section className="asst-settings-section">
        <h3>工作台</h3>
        <div className="asst-settings-mode">
          <button type="button" className="asst-settings-mode-card active" aria-pressed="true">
            <span><AppIcon name="assistant" size={17} /></span>
            <div><b>AI 助理</b><small>浅色 · 任务入口与技能调度</small></div>
            <AppIcon name="approvals" size={15} />
          </button>
          <button type="button" className="asst-settings-mode-card" onClick={onProfessional}>
            <span><AppIcon name="management" size={17} /></span>
            <div><b>工作台</b><small>浅色 · 角色首页、审批与批量操作</small></div>
            <AppIcon name="chevron" size={15} />
          </button>
        </div>
      </section>

      <section className="asst-settings-section">
        <h3>行业包</h3>
        <label className="asst-settings-select">
          <AppIcon name="layers" size={16} />
          <select value={packId} onChange={event => onSwitchPack(event.target.value)} aria-label="切换行业包">
            {industryPacks.map(pack => <option key={pack.id} value={pack.id}>{pack.short_name || pack.name} · {pack.name}</option>)}
          </select>
          <AppIcon name="chevron" size={14} />
        </label>
        <p className="asst-settings-note">切换行业包会清空当前展示结果，历史任务和审批保留。</p>
      </section>

      <section className="asst-settings-section">
        <h3>本机服务</h3>
        <div className="asst-settings-facts">
          <div><span><i className={`asst-settings-status ${backendReady ? '' : 'off'}`} />本机后端</span><b>{backendReady ? '已连接' : '未连接'}</b></div>
          <div><span><AppIcon name="model" size={14} />当前模型</span><b>{modelLabel}</b></div>
          <div><span><AppIcon name="user" size={14} />岗位权限</span><b>{labels.length} 项</b></div>
        </div>
        <div className="asst-settings-permissions">{labels.map(label => <span key={label}>{label}</span>)}</div>
      </section>

      <section className="asst-settings-section asst-settings-account">
        <h3>账号</h3>
        <p className="asst-settings-note">退出后会回到角色选择页，并清除本浏览器里的当前工作区缓存。</p>
        <button type="button" className="asst-settings-logout" onClick={() => void onLogout()}><AppIcon name="arrow" size={15} />退出登录并切换角色</button>
      </section>

      <footer className="asst-settings-foot">运营 Agent · 同一后端 · 角色权限由服务端校验</footer>
    </aside>
  </div>
}
