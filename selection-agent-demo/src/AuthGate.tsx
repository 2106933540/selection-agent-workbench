import { lazy, Suspense, useEffect, useState } from 'react'
import AppIcon from './icons'
import RoleEntry from './RoleEntry'
import { fetchAuthConfig, fetchDemoAccounts, fetchMe, login, logout, type AuthConfig, type AuthUser, type DemoAccount } from './authApi'
import './role-entry.css'

const App = lazy(() => import('./App'))

const LOCAL_KEYS = [
  'ops-agent.tasks.v1', 'ops-agent.listing-materials.v1', 'ops-agent.conversations.v1',
  'ops-agent.listing-context.v1', 'ops-agent.selection-result.v1', 'ops-agent.listing-result.v1',
  'ops-agent.industry-pack.v1', 'ops-agent.handoff.v1', 'ops-agent.feedback.v1',
]

function clearLocalWorkspace() {
  for (const key of LOCAL_KEYS) localStorage.removeItem(key)
}

export default function AuthGate() {
  const [user, setUser] = useState<AuthUser | null>(null)
  const [checking, setChecking] = useState(true)
  const [submitting, setSubmitting] = useState(false)
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [accounts, setAccounts] = useState<DemoAccount[]>([])
  const [authConfig, setAuthConfig] = useState<AuthConfig | null>(null)
  const [roleGate, setRoleGate] = useState(true)
  const [showPassword, setShowPassword] = useState(false)

  useEffect(() => {
    let active = true
    fetchMe()
      .then(current => { if (active) setUser(current) })
      .catch(err => { if (active) setError((err as Error).message) })
      .finally(() => { if (active) setChecking(false) })
    fetchDemoAccounts().then(items => { if (active) setAccounts(items) }).catch(() => undefined)
    fetchAuthConfig().then(config => { if (active) setAuthConfig(config) }).catch(() => undefined)
    return () => { active = false }
  }, [])

  useEffect(() => {
    if (!checking && !user && authConfig?.mode === 'proxy' && authConfig.login_url) {
      window.location.assign(authConfig.login_url)
    }
  }, [checking, user, authConfig])

  const submitPassword = async () => {
    if (!username.trim() || !password) {
      setError('请输入账号和密码')
      return
    }
    setSubmitting(true)
    setError('')
    try {
      const authenticated = await login(username.trim(), password)
      setUser(authenticated)
      setRoleGate(false)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setSubmitting(false)
    }
  }

  const enterAccount = async (account: DemoAccount) => {
    if (user && user.username === account.username) {
      setRoleGate(false)
      setError('')
      return
    }
    setSubmitting(true)
    setError('')
    try {
      if (user) {
        await logout()
        clearLocalWorkspace()
        setUser(null)
      }
      const authenticated = await login(account.username, account.password)
      setUser(authenticated)
      setRoleGate(false)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setSubmitting(false)
    }
  }

  const signOut = async () => {
    const logoutUrl = await logout()
    clearLocalWorkspace()
    setUser(null)
    setRoleGate(true)
    setShowPassword(false)
    setPassword('')
    setError('')
    if (logoutUrl) window.location.assign(logoutUrl)
  }

  if (checking) {
    return <div className="role-entry role-entry-center"><div className="role-loading"><span className="role-loading-orb"><AppIcon name="assistant" size={20} /></span><span>正在检查登录状态…</span></div></div>
  }

  if (authConfig?.mode === 'proxy' && !user) {
    return <div className="role-entry role-entry-center"><div className="role-sso-card"><span className="role-loading-orb"><AppIcon name="assistant" size={20} /></span><b>正在通过企业 SSO 登录</b><p>本部署由企业身份网关认证。若未自动跳转，请打开 {authConfig.login_url || '/oauth2/start'}。</p></div></div>
  }

  if (user && roleGate && accounts.length > 0 && !showPassword) {
    return <RoleEntry
      accounts={accounts}
      currentUser={user}
      busy={submitting}
      error={error}
      onEnter={account => void enterAccount(account)}
      onContinue={() => { setError(''); setRoleGate(false) }}
      onUsePassword={() => { setError(''); setShowPassword(true) }}
    />
  }

  if (user && (!roleGate || accounts.length === 0 || authConfig?.mode === 'proxy')) {
    return <Suspense fallback={<div className="role-entry role-entry-center"><div className="role-loading"><span className="role-loading-orb"><AppIcon name="assistant" size={20} /></span><span>正在加载工作台…</span></div></div>}><App user={user} onLogout={signOut} /></Suspense>
  }

  if (accounts.length > 0 && !showPassword) {
    return <RoleEntry
      accounts={accounts}
      currentUser={null}
      busy={submitting}
      error={error}
      onEnter={account => void enterAccount(account)}
      onContinue={() => setRoleGate(false)}
      onUsePassword={() => { setError(''); setShowPassword(true) }}
    />
  }

  return <div className="role-entry role-entry-center">
    <div className="role-password-card">
      <div className="role-entry-brand">
        <span className="role-entry-mark"><AppIcon name="assistant" size={20} /></span>
        <div><b>运营 Agent</b><small>多行业商品运营 AI 助手</small></div>
      </div>
      <h1>账号登录</h1>
      <p>使用本机账号进入对应岗位工作台。</p>
      <label className="role-password-field"><span>账号</span><input autoComplete="username" value={username} onChange={event => setUsername(event.target.value)} placeholder="请输入账号" /></label>
      <label className="role-password-field"><span>密码</span><input type="password" autoComplete="current-password" value={password} onChange={event => setPassword(event.target.value)} onKeyDown={event => { if (event.key === 'Enter') void submitPassword() }} placeholder="请输入密码" /></label>
      {error && <p className="role-error" role="alert">{error}</p>}
      <button type="button" className="role-primary role-password-submit" disabled={submitting} onClick={() => void submitPassword()}>
        {submitting ? <span className="role-spinner" /> : <AppIcon name="arrow" size={17} />}
        {submitting ? '正在登录…' : '登录'}
      </button>
      {accounts.length > 0 && <button type="button" className="role-link role-password-back" onClick={() => { setShowPassword(false); setError('') }}>返回角色选择</button>}
      <div className="role-entry-foot">同一后端 · 不同岗位 · 不同权限 · 操作全程写入审计</div>
    </div>
  </div>
}
