import { useEffect, useMemo, useState } from 'react'
import { Alert, Button, Card, Checkbox, Empty, Input, Modal, Select, Skeleton, Switch, Tag, message } from 'antd'
import type { AuthUser } from './authApi'
import './access.css'

type RoleRow = { role: string; label: string; note: string; default_permissions: string[]; permissions: string[]; core_permissions: string[]; allowed_permissions: string[]; overridden: boolean }
type AccessUser = { id: string; username: string; name: string; role: string; role_label: string; org: string; enabled: boolean; source: string }
type AccessView = { users: AccessUser[]; roles: RoleRow[]; permission_labels: Record<string, string>; permission_groups: Record<string, string[]>; local_accounts_available: boolean }

export default function AccessPage({ user }: { user: AuthUser }) {
  const [data, setData] = useState<AccessView | null>(null)
  const [loading, setLoading] = useState(true)
  const [activeRole, setActiveRole] = useState('admin')
  const [draft, setDraft] = useState<string[]>([])
  const [saving, setSaving] = useState(false)
  const [createOpen, setCreateOpen] = useState(false)
  const [userBusy, setUserBusy] = useState('')
  const [newUser, setNewUser] = useState({ username: '', name: '', role: 'operator', password: '' })

  const load = async () => {
    setLoading(true)
    try {
      const response = await fetch('/api/access-control', { credentials: 'include' })
      const payload = await response.json()
      if (!response.ok) throw new Error(payload.detail || '无法读取权限配置')
      setData(payload)
      const role = payload.roles.find((item: RoleRow) => item.role === activeRole) || payload.roles[0]
      setActiveRole(role.role); setDraft(role.permissions)
    } catch (error) { message.error((error as Error).message) }
    finally { setLoading(false) }
  }
  useEffect(() => { void load() }, [])
  const role = useMemo(() => data?.roles.find(item => item.role === activeRole), [data, activeRole])
  const toggle = (permission: string, checked: boolean) => setDraft(current => checked ? [...new Set([...current, permission])] : current.filter(item => item !== permission))
  const save = async () => {
    if (!role || saving) return
    setSaving(true)
    try {
      const response = await fetch(`/api/access-control/roles/${role.role}`, { method: 'PUT', credentials: 'include', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ permissions: draft }) })
      const payload = await response.json()
      if (!response.ok) throw new Error(payload.detail || '保存失败')
      setData(payload); setDraft(payload.roles.find((item: RoleRow) => item.role === role.role).permissions)
      message.success(`已保存「${role.label}」的权限`)
    } catch (error) { message.error((error as Error).message) }
    finally { setSaving(false) }
  }
  const createUser = async () => {
    if (userBusy) return
    setUserBusy('create')
    try {
      const response = await fetch('/api/access-control/users', { method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(newUser) })
      const payload = await response.json()
      if (!response.ok) throw new Error(payload.detail || '创建账号失败')
      setData(payload); setCreateOpen(false); setNewUser({ username: '', name: '', role: 'operator', password: '' })
      message.success(`已创建本地账号 ${payload.created_user.username}，可立即登录`)
    } catch (error) { message.error((error as Error).message) }
    finally { setUserBusy('') }
  }
  const updateUser = async (member: AccessUser, patch: Record<string, unknown>) => {
    if (userBusy) return
    setUserBusy(member.id)
    try {
      const response = await fetch(`/api/access-control/users/${encodeURIComponent(member.id)}`, { method: 'PATCH', credentials: 'include', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(patch) })
      const payload = await response.json()
      if (!response.ok) throw new Error(payload.detail || '更新成员失败')
      setData(payload); message.success(`已更新成员 ${member.username}`)
    } catch (error) { message.error((error as Error).message) }
    finally { setUserBusy('') }
  }
  if (loading || !data) return <div className="wb-page-stack"><Card className="ops-panel"><Skeleton active paragraph={{ rows: 8 }} /></Card></div>
  if (!user.permissions.includes('user:manage')) return <Alert type="warning" showIcon message="只有系统管理员可以管理用户与角色权限。" />
  return <div className="wb-page-stack access-page">
    <div className="access-hero"><div><span className="case-eyebrow">ACCESS CONTROL · 服务端强制</span><h1>用户与权限</h1><p>管理员治理数据与权限；老板负责业务审批；运营和上新负责各自内容。角色核心权限不可移除，其余权限可按组织需要调整。</p></div><div className="access-stats"><div><b>{data.users.length}</b><span>成员</span></div><div><b>{data.roles.length}</b><span>角色</span></div></div></div>
    <Alert type="info" showIcon message="权限修改立即作用于后续请求；只能在角色职责边界内调整。管理员不能移除数据/权限核心能力，老板不能失去最终审批能力，也不能被授予运营/上新执行权限。" />
    <div className="access-layout">
      <Card className="ops-panel" size="small" title="角色边界">
        {data.roles.map(item => <button type="button" key={item.role} className={`access-role ${item.role === activeRole ? 'active' : ''}`} onClick={() => { setActiveRole(item.role); setDraft(item.permissions) }}><span><b>{item.label}</b><small>{item.role}</small></span><span className="access-role-tags">{item.overridden && <Tag color="blue">已自定义</Tag>}{item.role === 'admin' && <Tag>系统治理</Tag>}{item.role === 'manager' && <Tag>业务决策</Tag>}{(item.role === 'operator' || item.role === 'listing') && <Tag>内容执行</Tag>}</span></button>)}
      </Card>
      <Card className="ops-panel" size="small" title={role ? `${role.label} · 权限矩阵` : '权限矩阵'} extra={role && <Tag color={role.overridden ? 'blue' : 'default'}>{role.overridden ? '已自定义' : '安全默认'}</Tag>}>
        {role && <><p className="wb-note">{role.note}</p>
          {Object.entries(data.permission_groups).map(([group, permissions]) => <div className="access-group" key={group}><h4>{group}</h4><div className="access-permissions">{permissions.map(permission => { const core = role.core_permissions.includes(permission); const allowed = role.allowed_permissions.includes(permission); return <label key={permission} className={`access-permission ${core ? 'core' : ''} ${!allowed ? 'blocked' : ''}`}><Checkbox checked={draft.includes(permission)} disabled={core || !allowed} onChange={event => toggle(permission, event.target.checked)} /><span><b>{data.permission_labels[permission] || permission}</b><small>{permission}{core ? ' · 角色核心，不可移除' : !allowed ? ' · 超出该角色职责边界' : ''}</small></span></label> })}</div></div>)}
          <div className="access-actions"><span>{draft.length} 项权限{role.role === 'admin' && ' · 禁止授予业务审批'}{role.role === 'manager' && ' · 禁止授予内容运行'}</span><Button onClick={() => setDraft(role.role === activeRole ? data.roles.find(item => item.role === activeRole)?.default_permissions || [] : [])}>恢复该角色默认</Button><Button type="primary" loading={saving} onClick={() => void save()}>保存权限</Button></div>
        </>}
      </Card>
    </div>
    <Card className="ops-panel" size="small" title="成员目录" extra={<>{data.local_accounts_available && <Button size="small" type="primary" onClick={() => setCreateOpen(true)}>创建本地账号</Button>}<span className="wb-note"> 本地账号仅小团队试点；生产由 OIDC/SSO 管理</span></>}>
      <div className="data-table-wrap"><table className="data-table"><thead><tr><th>成员</th><th>账号</th><th>角色</th><th>状态</th><th>账号来源</th></tr></thead><tbody>{data.users.map(member => <tr key={member.id}><td><b>{member.name}</b></td><td><code>{member.username}</code></td><td>{member.source === 'local' ? <Select size="small" aria-label={`${member.username} 角色`} value={member.role} loading={userBusy === member.id} style={{ width: 130 }} options={data.roles.map(item => ({ value: item.role, label: item.label }))} onChange={role => void updateUser(member, { role })} /> : <Tag color={member.role === 'admin' ? 'blue' : member.role === 'manager' ? 'gold' : 'default'}>{member.role_label}</Tag>}</td><td>{member.source === 'local' ? <Switch size="small" checked={member.enabled} loading={userBusy === member.id} disabled={member.username === user.username} onChange={enabled => void updateUser(member, { enabled })} /> : <Tag color="green">启用</Tag>}</td><td><Tag>{member.source === 'local' ? '本地账号' : '身份目录'}</Tag></td></tr>)}</tbody></table></div>
      {!data.users.length && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="当前组织没有成员" />}
    </Card>
    <Modal open={createOpen} onCancel={() => setCreateOpen(false)} onOk={() => void createUser()} okText="创建账号" cancelText="取消" confirmLoading={userBusy === 'create'} title="创建本地账号">
      <div className="access-user-form">
        <label>登录账号<Input aria-label="新成员登录账号" value={newUser.username} onChange={event => setNewUser({ ...newUser, username: event.target.value })} placeholder="例如 zhangsan（仅字母数字 . _ -）" /></label>
        <label>姓名<Input aria-label="新成员姓名" value={newUser.name} onChange={event => setNewUser({ ...newUser, name: event.target.value })} /></label>
        <label>角色<Select aria-label="新成员角色" value={newUser.role} style={{ width: '100%' }} options={data.roles.map(item => ({ value: item.role, label: item.label }))} onChange={role => setNewUser({ ...newUser, role })} /></label>
        <label>初始密码<Input.Password aria-label="新成员初始密码" value={newUser.password} onChange={event => setNewUser({ ...newUser, password: event.target.value })} placeholder="至少 8 位" /></label>
        <p className="wb-note">账号可立即登录；管理员可后续调整角色或停用。上线到生产时应切换到 OIDC/SSO，并停用本地账号。</p>
      </div>
    </Modal>
  </div>
}
