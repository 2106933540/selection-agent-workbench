import { useEffect, useMemo, useState } from 'react'
import type { AuthUser, DemoAccount } from './authApi'
import AppIcon from './icons'
import { ROLE_META, ROLE_ORDER, permissionLabels } from './roleMeta'
import './role-entry.css'

type Props = {
  accounts: DemoAccount[]
  currentUser: AuthUser | null
  busy: boolean
  error: string
  onEnter: (account: DemoAccount) => void
  onContinue: () => void
  onUsePassword: () => void
}

export default function RoleEntry({ accounts, currentUser, busy, error, onEnter, onContinue, onUsePassword }: Props) {
  const [selectedRole, setSelectedRole] = useState<AuthUser['role']>(currentUser?.role ?? accounts[0]?.role ?? 'operator')
  const [selectedAccount, setSelectedAccount] = useState<DemoAccount | null>(null)

  useEffect(() => {
    const role = currentUser?.role ?? accounts[0]?.role ?? 'operator'
    setSelectedRole(role)
    const currentAccount = currentUser ? accounts.find(account => account.username === currentUser.username) : null
    setSelectedAccount(currentAccount ?? accounts.find(account => account.role === role) ?? null)
  }, [accounts, currentUser])

  const roleAccounts = useMemo(() => accounts.filter(account => account.role === selectedRole), [accounts, selectedRole])
  const meta = ROLE_META[selectedRole]
  const permissions = permissionLabels(selectedAccount?.permissions)
  const isCurrent = Boolean(currentUser && selectedAccount && selectedAccount.username === currentUser.username)
  const canEnter = Boolean(selectedAccount)

  const chooseRole = (role: AuthUser['role']) => {
    setSelectedRole(role)
    const current = currentUser && currentUser.role === role ? accounts.find(account => account.username === currentUser.username) : null
    setSelectedAccount(current ?? accounts.find(account => account.role === role) ?? null)
  }

  return <div className="role-entry">
    <div className="role-entry-shell">
      <header className="role-entry-topbar">
        <div className="role-entry-brand">
          <span className="role-entry-mark"><AppIcon name="assistant" size={20} /></span>
          <div><b>运营 Agent</b><small>多行业商品运营 AI 助手</small></div>
        </div>
        <span className="role-entry-env">本地演示环境</span>
      </header>

      <main className="role-entry-main">
        <section className="role-entry-hero">
          <div className="role-orb-wrap">
            <div className="role-orb-halo" />
            <span className="role-spark role-spark-large">✦</span>
            <div className="role-orb"><i className="role-orb-eye left" /><i className="role-orb-eye right" /><i className="role-orb-smile" /></div>
            <span className="role-spark role-spark-small">✧</span>
          </div>
          <h1>选择你的工作身份</h1>
          <p>先选择岗位，再进入对应的 AI 助理首页。<br />技能、审批和可操作范围都由后端按岗位权限校验。</p>
        </section>

        {currentUser && <div className="role-current">
          <span className="role-current-avatar">{currentUser.name.slice(0, 1)}</span>
          <div><b>当前已登录：{currentUser.name}</b><small>{currentUser.role_label} · 或选择下面的其他身份切换</small></div>
          <button type="button" onClick={onContinue} disabled={busy}>继续当前身份</button>
        </div>}

        <section className="role-grid">
          {ROLE_ORDER.map(role => {
            const item = ROLE_META[role]
            const count = accounts.filter(account => account.role === role).length
            return <button
              type="button"
              key={role}
              className={`role-card ${selectedRole === role ? 'selected' : ''}`}
              onClick={() => chooseRole(role)}
              aria-pressed={selectedRole === role}
            >
              <span className="role-card-icon"><AppIcon name={item.icon} size={19} /></span>
              <span className="role-card-copy">
                <small>{count} 个演示账号</small>
                <b>{item.label}</b>
                <span>{item.description}</span>
              </span>
              <span className="role-card-check"><AppIcon name="approvals" size={16} /></span>
            </button>
          })}
        </section>

        <section className="role-accounts">
          <div className="role-accounts-head">
            <div><b>{meta.label} · 选择演示账号</b><small>{meta.tagline}</small></div>
            <div className="role-permission-chips">{permissions.map(label => <span key={label}>{label}</span>)}</div>
          </div>
          <div className="role-account-grid">
            {roleAccounts.map(account => <button
              type="button"
              key={account.username}
              className={`role-account ${selectedAccount?.username === account.username ? 'selected' : ''}`}
              onClick={() => setSelectedAccount(account)}
            >
              <span className="role-account-avatar">{account.name.slice(0, 1)}</span>
              <span><b>{account.name}</b><small>{account.username}</small></span>
              {currentUser?.username === account.username && <em>当前</em>}
            </button>)}
          </div>
          {error && <p className="role-error" role="alert">{error}</p>}
          <div className="role-actions">
            <button type="button" className="role-primary" disabled={!canEnter || busy} onClick={() => isCurrent ? onContinue() : selectedAccount && onEnter(selectedAccount)}>
              {busy ? <span className="role-spinner" /> : <AppIcon name="arrow" size={17} />}
              {busy ? '正在进入…' : isCurrent ? `继续以 ${currentUser?.name} 进入` : selectedAccount ? `进入 ${selectedAccount.name} 的 AI 助理` : '选择一个账号'}
            </button>
            <button type="button" className="role-link" onClick={onUsePassword} disabled={busy}>使用账号密码登录</button>
          </div>
        </section>
        <footer className="role-entry-foot">同一后端 · 不同岗位 · 不同权限 · 操作全程写入审计</footer>
      </main>
    </div>
  </div>
}
