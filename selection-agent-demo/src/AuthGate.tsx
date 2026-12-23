import { lazy, Suspense, useEffect, useState } from 'react'
import { Button, Input, message, Spin } from 'antd'
const App = lazy(() => import('./App'))
import ThemeSwatches from './ThemeSwatches'
import { fetchAuthConfig, fetchDemoAccounts, fetchMe, login, logout, type AuthConfig, type AuthUser, type DemoAccount } from './authApi'

export default function AuthGate() {
  const [user, setUser] = useState<AuthUser | null>(null)
  const [checking, setChecking] = useState(true)
  const [submitting, setSubmitting] = useState(false)
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [accounts, setAccounts] = useState<DemoAccount[]>([])
  const [authConfig, setAuthConfig] = useState<AuthConfig | null>(null)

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

  const submit = async (nextUsername = username, nextPassword = password) => {
    if (!nextUsername.trim() || !nextPassword) {
      setError('请输入账号和密码')
      return
    }
    setSubmitting(true)
    setError('')
    try {
      const authenticated = await login(nextUsername.trim(), nextPassword)
      setUser(authenticated)
      message.success(`已进入${authenticated.role_label}工作台`)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setSubmitting(false)
    }
  }

  const signOut = async () => {
    const logoutUrl = await logout()
    // 浏览器本地只保存当前页面缓存；退出时清理，避免同一浏览器换岗位后看到上一个岗位的选品/上新结果。
    const localKeys = [
      'ops-agent.tasks.v1', 'ops-agent.listing-materials.v1', 'ops-agent.conversations.v1',
      'ops-agent.listing-context.v1', 'ops-agent.selection-result.v1', 'ops-agent.listing-result.v1',
      'ops-agent.industry-pack.v1', 'ops-agent.handoff.v1', 'ops-agent.feedback.v1',
    ]
    for (const key of localKeys) localStorage.removeItem(key)
    setUser(null)
    setPassword('')
    setError('')
    if (logoutUrl) window.location.assign(logoutUrl)
  }

  if (checking) {
    return <div className="auth-gate"><div className="auth-card"><span className="auth-loading">正在检查登录状态…</span></div></div>
  }

  if (user) return <Suspense fallback={<div className="auth-gate"><div className="auth-card"><Spin tip="正在加载工作台..."><div style={{ minHeight: 96 }} /></Spin></div></div>}><App user={user} onLogout={signOut} /></Suspense>

  if (authConfig?.mode === 'proxy') {
    return <div className="auth-gate"><div className="auth-card"><div className="auth-brand"><span className="ops-mark">O</span><div><b>运营 Agent</b><small>企业 SSO</small></div></div><h1>正在通过 SSO 登录</h1><p className="auth-subtitle">本部署由企业身份网关认证。若未自动跳转，请打开 {authConfig.login_url || '/oauth2/start'}。</p></div></div>
  }

  return (
    <div className="auth-gate">
      <div className="auth-card">
        <div className="auth-brand"><span className="ops-mark">O</span><div><b>运营 Agent</b><small>多行业商品运营工作台</small></div></div>
        <h1>登录工作台</h1>
        <p className="auth-subtitle">同一后端，不同岗位进入不同工作台。登录身份和操作都写入审计。</p>
        <label className="auth-field"><span>账号</span><Input autoComplete="username" value={username} onChange={event => setUsername(event.target.value)} placeholder="请输入账号" /></label>
        <label className="auth-field"><span>密码</span><Input.Password autoComplete="current-password" value={password} onChange={event => setPassword(event.target.value)} onPressEnter={() => void submit()} placeholder="请输入密码" /></label>
        {error && <p className="auth-error">{error}</p>}
        <Button type="primary" block loading={submitting} onClick={() => void submit()}>登录</Button>
        {accounts.length > 0 && <div className="auth-demo">
          <b>演示账号</b>
          <p>不同账号会进入不同岗位工作台。仅用于本地演示，生产环境请替换为 SSO。</p>
          <div className="auth-demo-list">
            {accounts.map(item => <button
              type="button"
              key={item.username}
              className="auth-demo-item"
              onClick={() => { setUsername(item.username); setPassword(item.password); setError('') }}
            >
              <span>{item.role_label}</span>
              <small>{item.name} · {item.username}</small>
            </button>)}
          </div>
        </div>}
        <div className="auth-theme"><span>页面配色</span><ThemeSwatches /></div>
      </div>
    </div>
  )
}
