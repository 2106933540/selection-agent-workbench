export type AuthUser = {
  id: string
  username: string
  name: string
  role: 'operator' | 'listing' | 'manager' | 'admin'
  role_label: string
  permissions: string[]
  scope: Record<string, unknown>
}

export type AuthConfig = {
  mode: 'local' | 'proxy'
  environment: string
  demo_enabled: boolean
  login_url: string
  logout_url: string
}

export type DemoAccount = {
  username: string
  password: string
  name: string
  role: AuthUser['role']
  role_label: string
  permissions?: string[]
  org?: string
}

async function readJson(response: Response): Promise<any> {
  const text = await response.text()
  try { return text ? JSON.parse(text) : {} } catch { return {} }
}

export async function fetchMe(): Promise<AuthUser | null> {
  const response = await fetch('/api/auth/me', { credentials: 'include' })
  if (response.status === 401) return null
  const payload = await readJson(response)
  if (!response.ok) throw new Error(payload.detail || `登录状态检查失败（HTTP ${response.status}）`)
  return payload.user as AuthUser
}

export async function login(username: string, password: string, role?: AuthUser['role']): Promise<AuthUser> {
  const response = await fetch('/api/auth/login', {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password, role }),
  })
  const payload = await readJson(response)
  if (!response.ok) throw new Error(payload.detail || `登录失败（HTTP ${response.status}）`)
  return payload.user as AuthUser
}

export async function logout(): Promise<string | null> {
  try {
    const payload = await readJson(await fetch('/api/auth/logout', { method: 'POST', credentials: 'include' }))
    return typeof payload.logout_url === 'string' ? payload.logout_url : null
  } catch {
    return null
  }
}

export async function fetchAuthConfig(): Promise<AuthConfig | null> {
  try {
    const response = await fetch('/api/auth/config', { credentials: 'include' })
    const payload = await readJson(response)
    if (!response.ok) return null
    return payload as AuthConfig
  } catch {
    return null
  }
}

export async function fetchDemoAccounts(): Promise<DemoAccount[]> {
  const response = await fetch('/api/auth/demo-accounts', { credentials: 'include' })
  const payload = await readJson(response)
  if (!response.ok) return []
  return Array.isArray(payload.accounts) ? payload.accounts as DemoAccount[] : []
}
