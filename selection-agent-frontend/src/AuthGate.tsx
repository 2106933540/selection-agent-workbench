import { lazy, Suspense, useEffect, useState } from 'react'
import AppIcon from './icons'
import { ROLE_META, ROLE_ORDER } from './roleMeta'
import { fetchAuthConfig, fetchDemoAccounts, fetchMe, login, logout, type AuthConfig, type AuthUser, type DemoAccount } from './authApi'
import './login.css'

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
  const [role, setRole] = useState<AuthUser['role'] | ''>('')
  const [error, setError] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [accounts, setAccounts] = useState<DemoAccount[]>([])
  const [authConfig, setAuthConfig] = useState<AuthConfig | null>(null)

  useEffect(() => {
    let active = true
    const initialize = async () => {
      let config: AuthConfig | null = null
      try { config = await fetchAuthConfig() } catch { config = null }
      if (active) setAuthConfig(config)
      const inWorkspace = window.location.pathname === '/app' || window.location.pathname.startsWith('/app/')
      try {
        if (config?.mode === 'proxy' || inWorkspace) {
          const current = await fetchMe()
          if (active) setUser(current)
        }
      } catch (err) {
        if (active) setError((err as Error).message)
      } finally {
        if (active) setChecking(false)
      }
    }
    void initialize()
    fetchDemoAccounts().then(items => { if (active) setAccounts(items) }).catch(() => undefined)
    return () => { active = false }
  }, [])

  useEffect(() => {
    if (!checking && !user && authConfig?.mode === 'proxy' && authConfig.login_url) {
      window.location.assign(authConfig.login_url)
    }
  }, [checking, user, authConfig])

  const submitLogin = async () => {
    if (!username.trim() || !password) {
      setError('请输入账号和密码')
      return
    }
    if (!role) {
      setError('请选择身份')
      return
    }
    setSubmitting(true)
    setError('')
    try {
      const authenticated = await login(username.trim(), password, role)
      window.history.replaceState(null, '', '/app')
      setUser(authenticated)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setSubmitting(false)
    }
  }

  const fillDemoAccount = (account: DemoAccount) => {
    setUsername(account.username)
    setPassword(account.password)
    setRole(account.role)
    setError('')
  }

  const signOut = async () => {
    const logoutUrl = await logout()
    clearLocalWorkspace()
    window.history.replaceState(null, '', '/')
    setUser(null)
    setUsername('')
    setPassword('')
    setRole('')
    setError('')
    if (logoutUrl) window.location.assign(logoutUrl)
  }

  if (checking) {
    return <div className="login-page login-center"><div className="login-loading"><span className="login-loading-orb"><AppIcon name="assistant" size={20} /></span><span>正在检查登录状态…</span></div></div>
  }

  if (authConfig?.mode === 'proxy' && !user) {
    return <div className="login-page login-center"><div className="login-sso-card"><span className="login-loading-orb"><AppIcon name="assistant" size={20} /></span><b>正在通过企业 SSO 登录</b><p>本部署由企业身份网关认证。若未自动跳转，请打开 {authConfig.login_url || '/oauth2/start'}。</p></div></div>
  }

  if (user) {
    return <Suspense fallback={<div className="login-page login-center"><div className="login-loading"><span className="login-loading-orb"><AppIcon name="assistant" size={20} /></span><span>正在加载工作台…</span></div></div>}><App user={user} onLogout={signOut} /></Suspense>
  }

  return <div className="login-page">
    <div className="login-card">
      <div className="login-brand">
        <span className="login-mark"><AppIcon name="assistant" size={20} /></span>
        <div><b>运营 Agent</b><small>多行业商品运营 AI 助手</small></div>
      </div>
      <h1>账号登录</h1>
      <p>使用本机账号进入对应岗位工作台。</p>

      <label className="login-field"><span>账号</span><input autoComplete="username" value={username} onChange={event => setUsername(event.target.value)} placeholder="请输入账号" /></label>
      <div className="login-field"><span>密码</span>
        <div className="login-password-wrap">
          <input type={showPassword ? 'text' : 'password'} autoComplete="current-password" value={password} onChange={event => setPassword(event.target.value)} onKeyDown={event => { if (event.key === 'Enter') void submitLogin() }} placeholder="请输入密码" />
          <button type="button" className="login-password-toggle" aria-label={showPassword ? '隐藏密码' : '显示密码'} onClick={() => setShowPassword(current => !current)}>{showPassword ? '隐藏' : '显示'}</button>
        </div>
      </div>
      <label className="login-field"><span>身份</span>
        <select value={role} onChange={event => setRole(event.target.value as AuthUser['role'] | '')}>
          <option value="">请选择登录身份</option>
          {ROLE_ORDER.map(item => <option key={item} value={item}>{ROLE_META[item].label}</option>)}
        </select>
        <small className="login-role-hint">{role ? ROLE_META[role].description : '选择身份后显示该岗位的可执行范围。'}</small>
      </label>

      {error && <p className="login-error" role="alert">{error}</p>}
      <button type="button" className="login-primary" disabled={submitting} onClick={() => void submitLogin()}>
        {submitting ? <span className="login-spinner" /> : <AppIcon name="arrow" size={17} />}
        {submitting ? '正在登录…' : '登录'}
      </button>
      <p className="login-hint">所选身份必须与账号所属岗位一致；运营账号不能以其他身份登录。</p>

      {accounts.length > 0 && <details className="login-demo">
        <summary>查看本地演示账号</summary>
        <div className="login-demo-list">
          {accounts.map(account => <button type="button" key={account.username} className="login-demo-item" onClick={() => fillDemoAccount(account)}>
            <span>{account.role_label}</span>
            <small>{account.name} · {account.username} / {account.password}</small>
          </button>)}
        </div>
      </details>}

      <div className="login-foot">同一后端 · 不同岗位 · 不同权限 · 操作全程写入审计</div>
    </div>
  </div>
}
