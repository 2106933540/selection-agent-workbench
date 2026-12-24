import { useEffect, useMemo, useRef, useState } from 'react'
import type { AuthUser } from './authApi'
import type { IndustryPack } from './industryApi'
import { roleNavigation, type Page } from './appConfig'
import AppIcon from './icons'
import AssistantSettings from './AssistantSettings'
import { taskStatusLabel } from './assistantTaskStatus'
import { createAssistantTask, fetchAssistantSkills, fetchAssistantTasks, type AssistantPlan, type AssistantSkill, type AssistantTask } from './assistantApi'
import './assistant.css'

type Props = {
  user: AuthUser
  activePack: IndustryPack | null
  backendReady: boolean
  llmMode: string | null
  taskCount: number
  approvalCount: number
  onNavigate: (page: Page) => void
  onLaunch: (plan: AssistantPlan, goal: string, taskId?: string, task?: AssistantTask) => void
  onUpload: (file: File) => void | Promise<void>
  onProfessional: () => void
  onOpenWorkflows: () => void
  industryPacks: IndustryPack[]
  packId: string
  onSwitchPack: (packId: string) => void
  onLogout: () => Promise<void> | void
  requestSettings?: boolean
  onSettingsRequestHandled?: () => void
  embedded?: boolean
  context?: Record<string, unknown>
}

const isManager = (role: string) => role === 'manager' || role === 'admin'

export default function AssistantHome({ user, activePack, backendReady, llmMode, taskCount, approvalCount, onNavigate, onLaunch, onUpload, onProfessional, onOpenWorkflows, industryPacks, packId, onSwitchPack, onLogout, requestSettings, onSettingsRequestHandled, embedded = false, context = {} }: Props) {
  const [skills, setSkills] = useState<AssistantSkill[]>([])
  const [tasks, setTasks] = useState<AssistantTask[]>([])
  const [skillsError, setSkillsError] = useState('')
  const [model, setModel] = useState('')
  const [goal, setGoal] = useState('')
  const [planning, setPlanning] = useState(false)
  const [planError, setPlanError] = useState('')
  const [skillOpen, setSkillOpen] = useState(false)
  const [skillQuery, setSkillQuery] = useState('')
  const [selectedSkill, setSelectedSkill] = useState<AssistantSkill | null>(null)
  const [uploadName, setUploadName] = useState('')
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const skillSearchRef = useRef<HTMLInputElement>(null)
  const fileRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    let mounted = true
    fetchAssistantSkills()
      .then(payload => {
        if (!mounted) return
        setSkills(payload.skills)
        setModel(payload.model)
        setSkillsError('')
      })
      .catch(() => {
        if (mounted) setSkillsError('技能列表暂不可用，请确认本机服务已连接后刷新。')
      })
    return () => { mounted = false }
  }, [])

  useEffect(() => {
    if (!requestSettings) return
    setSettingsOpen(true)
    onSettingsRequestHandled?.()
  }, [requestSettings, onSettingsRequestHandled])

  useEffect(() => {
    let mounted = true
    fetchAssistantTasks(6).then(items => { if (mounted) setTasks(items) }).catch(() => { /* 任务历史暂不可用不影响任务入口 */ })
    return () => { mounted = false }
  }, [])

  useEffect(() => {
    const area = textareaRef.current
    if (!area) return
    area.style.height = 'auto'
    area.style.height = `${Math.min(Math.max(area.scrollHeight, 38), 120)}px`
  }, [goal])

  useEffect(() => {
    if (!skillOpen) return
    const close = (event: MouseEvent) => {
      if (!(event.target as Element).closest('.asst-composer-wrap')) setSkillOpen(false)
    }
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') setSkillOpen(false) }
    document.addEventListener('mousedown', close)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', close)
      document.removeEventListener('keydown', onKey)
    }
  }, [skillOpen])

  const modelLabel = model ? (/deepseek/i.test(model) ? 'DeepSeek' : model) : (llmMode ? (/deepseek/i.test(llmMode) ? 'DeepSeek' : llmMode) : '模型待检测')


  const navSkills = useMemo(() => skills.filter(skill => skill.id !== 'general'), [skills])
  const visibleSkills = useMemo(() => {
    const term = skillQuery.trim().toLowerCase()
    if (!term) return skills
    return skills.filter(skill => `${skill.label} ${skill.description} ${skill.examples.join(' ')}`.toLowerCase().includes(term))
  }, [skills, skillQuery])

  const roleNav = [...roleNavigation[user.role].primary, ...roleNavigation[user.role].secondary]
  const extraNav = roleNav.filter(module => ['agents', 'audit', 'more'].includes(module.id))
  const moreModule = extraNav.find(module => module.id === 'more')

  const go = (target: Page) => { setSidebarOpen(false); onNavigate(target) }
  const goProfessional = () => { setSidebarOpen(false); onProfessional() }
  const goWorkflows = () => { setSidebarOpen(false); onOpenWorkflows() }

  const openSkills = () => {
    setSidebarOpen(false)
    setSkillOpen(true)
    setSkillQuery('')
    window.setTimeout(() => skillSearchRef.current?.focus(), 0)
  }

  const chooseSkill = (skill: AssistantSkill) => {
    if (!skill.available) {
      setPlanError(`「${skill.label}」需要${skill.permissionLabel}，当前岗位暂时不能执行。`)
      return
    }
    setSelectedSkill(skill)
    setPlanError('')
    setSkillOpen(false)
    window.setTimeout(() => textareaRef.current?.focus(), 0)
  }

  const submit = async () => {
    const message = goal.trim()
    if (!message || planning) return
    if (selectedSkill && !selectedSkill.available) {
      setPlanError(`「${selectedSkill.label}」需要${selectedSkill.permissionLabel}，当前岗位暂时不能执行。`)
      return
    }
    setPlanning(true)
    setPlanError('')
    try {
      const result = await createAssistantTask(message, selectedSkill?.id, context)
      const plan = result.plan
      if (!plan.available) {
        setPlanError(plan.message)
        setPlanning(false)
        return
      }
      setTasks(current => [result.task, ...current].slice(0, 6))
      if (result.task.status === 'needs_input' || plan.missingInputs.length) {
        setPlanError(result.task.questions.length ? result.task.questions.map(item => `· ${item}`).join('\n') : plan.message)
        setPlanning(false)
        return
      }
      onLaunch(plan, message, result.task.id, result.task)
    } catch (error) {
      setPlanError((error as Error).message || 'AI 助理暂时无法理解这个任务，请稍后重试。')
      setPlanning(false)
    }
  }

  return <div className={embedded ? 'asst-shell asst-embedded' : 'asst-shell'}>
    {!embedded && <>
    <aside className={`asst-sidebar ${sidebarOpen ? 'open' : ''}`}>
      <div className="asst-brand">
        <span className="asst-brand-mark"><AppIcon name="assistant" size={19} /></span>
        <div><b>运营 Agent</b><small>商品运营 AI 助手</small></div>
      </div>

      <div className="asst-sidebar-scroll">
        <div className="asst-nav">
          <button type="button" className="asst-nav-item active" onClick={() => { setSidebarOpen(false); setSkillOpen(false); setPlanError('') }}><AppIcon name="workbench" size={17} /><span>首页</span></button>
          <button type="button" className="asst-nav-item" onClick={() => go('workspace')}><AppIcon name="tasks" size={17} /><span>任务中心</span>{taskCount > 0 && <small>{taskCount}</small>}</button>
          <button type="button" className="asst-nav-item" onClick={openSkills}><AppIcon name="assistant" size={17} /><span>技能</span></button>
          <button type="button" className="asst-nav-item" onClick={goProfessional}><AppIcon name="management" size={17} /><span>工作台</span></button>
        </div>

        <div className="asst-nav-label">运营工作台</div>
        <div className="asst-nav">
          {navSkills.map(skill => <button
            type="button"
            key={skill.id}
            className={`asst-nav-item ${skill.available ? '' : 'locked'}`}
            disabled={!skill.available}
            title={skill.available ? skill.description : `需要${skill.permissionLabel}`}
            onClick={() => go(skill.route)}
          ><AppIcon name={skill.icon} size={17} /><span>{skill.label}</span>{skill.id === 'approvals' && approvalCount > 0 && <small>{approvalCount}</small>}{!skill.available && <AppIcon name="lock" size={12} />}</button>)}
          <button type="button" className="asst-nav-item" onClick={goWorkflows}><AppIcon name="review" size={17} /><span>工作流</span></button>
        </div>

        <div className="asst-nav-label">更多能力</div>
        <div className="asst-nav">
          {extraNav.filter(module => module.id !== 'more').map(module => <button type="button" key={module.id} className="asst-nav-item" onClick={() => go(module.id)}>
            <AppIcon name={module.icon} size={17} /><span>{module.label}</span>
          </button>)}
          {isManager(user.role) && <button type="button" className="asst-nav-item" onClick={() => go('automation')}><AppIcon name="server" size={17} /><span>自动化</span></button>}
          {isManager(user.role) && <button type="button" className="asst-nav-item" onClick={() => go('competitor')}><AppIcon name="market" size={17} /><span>竞品监控</span></button>}
          {moreModule && <button type="button" className="asst-nav-item" onClick={() => go(moreModule.id)}><AppIcon name={moreModule.icon} size={17} /><span>{moreModule.label}</span></button>}
        </div>
      </div>

      <div className="asst-sidebar-bottom">
        <div className="asst-automation-card">
          <b>AI 任务已接入选品流程</b>
          <span>选品可由助手自动启动；上新、市场、客服会打开对应工作流补资料，审批和发布前仍会暂停。</span>
        </div>
        <div className="asst-user">
          <div className="asst-user-avatar">{user.name.slice(0, 1)}</div>
          <div><div className="asst-user-name">{user.name}</div><div className="asst-user-role">{user.role_label} · {activePack?.name ?? '当前行业包'}</div></div>
          <button type="button" className="asst-icon-button" aria-label="设置" onClick={() => setSettingsOpen(true)}><AppIcon name="settings" size={16} /></button>
        </div>
      </div>
    </aside>
    {sidebarOpen && <button type="button" className="asst-overlay" aria-label="关闭导航菜单" onClick={() => setSidebarOpen(false)} />}
    </>}

    <div className={embedded ? 'asst-embedded-main' : 'asst-main'}>
      {!embedded && <header className="asst-topbar">
        <button type="button" className="asst-mobile-menu" aria-label="打开导航菜单" aria-expanded={sidebarOpen} onClick={() => setSidebarOpen(true)}><AppIcon name="menu" size={19} /></button>
        <div className="asst-workspace"><AppIcon name="layers" size={14} /><span>{activePack?.name ?? '当前行业包'}</span><span>·</span><b>{user.role_label}</b></div>
        <div className="asst-top-actions">
          <span className="asst-status-pill"><i className={`asst-status-dot ${backendReady ? '' : 'off'}`} />{backendReady ? '本机服务正常' : '本机服务未连接'}</span>
          <span className="asst-model-pill" title="DeepSeek 用于领域对话；首页意图路由当前为关键词匹配">领域模型 · {modelLabel}</span>
          <button type="button" className="asst-icon-button" aria-label="通知" onClick={() => go(isManager(user.role) ? 'approvals' : 'workspace')}><AppIcon name="bell" size={16} /></button>
        </div>
      </header>}

      <section className="asst-content" aria-label="AI 助理工作区">
        <section className="asst-hero">
          <div className="asst-orb-wrap">
            <div className="asst-orb-halo" />
            <span className="asst-spark asst-spark-large">✦</span>
            <div className="asst-orb"><i className="asst-orb-eye left" /><i className="asst-orb-eye right" /><i className="asst-orb-smile" /></div>
            <span className="asst-spark asst-spark-small">✧</span>
          </div>
          <h1>Hello，我是 <span>运营 Agent</span></h1>
          <div className="asst-hero-kicker">多行业商品运营 AI 助手</div>
          <p className="asst-hero-copy">把目标交给我，我来选择技能、补齐资料、运行流程，<br />并在关键节点请你确认。</p>
          <div className="asst-trust">
            <span><AppIcon name="approvals" size={13} />自动执行</span>
            <span><AppIcon name="user" size={13} />人工确认</span>
            <span><AppIcon name="review" size={13} />全程可追溯</span>
          </div>
        </section>

        <div className="asst-composer-wrap">
          <div className="asst-composer">
            <textarea
              ref={textareaRef}
              className="asst-composer-input"
              value={goal}
              rows={1}
              maxLength={4000}
              onChange={event => setGoal(event.target.value)}
              onKeyDown={event => {
                if (event.key === 'Enter' && !event.shiftKey) {
                  event.preventDefault()
                  void submit()
                }
              }}
              placeholder={selectedSkill ? `已选择「${selectedSkill.label}」，直接描述你的目标…` : '直接下达任务，例如：帮我分析这批羽绒服能不能上，或输入 / 调用技能'}
              aria-label="向运营 Agent 下达任务"
            />
            <div className="asst-composer-bar">
              <div className="asst-composer-left">
                <button type="button" className="asst-tool-pill" onClick={() => fileRef.current?.click()}><AppIcon name="clip" size={14} />{uploadName || '上传资料'}</button>
                <span className="asst-tool-pill model" title="DeepSeek 用于领域对话；首页意图路由当前为关键词匹配">{modelLabel}</span>
                <button type="button" className={`asst-tool-pill skill ${skillOpen ? 'active' : ''}`} onClick={() => skillOpen ? setSkillOpen(false) : openSkills()}><AppIcon name="assistant" size={14} />{selectedSkill?.label ?? '技能'}</button>
                <input ref={fileRef} type="file" accept=".txt,.md,.csv" hidden onChange={event => { const file = event.target.files?.[0]; event.target.value = ''; if (file) { setUploadName(file.name); setPlanError(''); void onUpload(file) } }} />
              </div>
              <div className="asst-composer-right">
                <button type="button" className="asst-icon-button" aria-label="语音输入即将支持" title="语音输入即将支持" disabled><AppIcon name="mic" size={17} /></button>
                <button type="button" className="asst-send-button" aria-label="发送任务" disabled={!goal.trim() || planning} onClick={() => void submit()}>
                  {planning ? <span className="asst-spinner" /> : <AppIcon name="arrow" size={17} />}
                </button>
              </div>
            </div>
            {planError && <p className="asst-plan-error" role="alert">{planError}</p>}
            {!planError && skillsError && <p className="asst-plan-error" role="alert">{skillsError}</p>}
          </div>

          {skillOpen && <div className="asst-skills">
            <div className="asst-skills-search"><AppIcon name="selection" size={15} /><input ref={skillSearchRef} value={skillQuery} onChange={event => setSkillQuery(event.target.value)} placeholder="搜索技能" aria-label="搜索技能" /></div>
            <div className="asst-skills-list">
              {visibleSkills.map(skill => <button
                type="button"
                key={skill.id}
                className={`asst-skill-row ${skill.available ? '' : 'locked'}`}
                disabled={!skill.available}
                onClick={() => chooseSkill(skill)}
              >
                <span className="asst-skill-icon"><AppIcon name={skill.icon} size={15} /></span>
                <span className="asst-skill-copy"><b>{skill.label}</b><span>{skill.description}</span></span>
                {!skill.available ? <AppIcon name="lock" size={13} /> : <span className="asst-skill-chevron"><AppIcon name="chevron" size={13} /></span>}
              </button>)}
              {!visibleSkills.length && <div className="asst-skill-empty">没有匹配的技能</div>}
            </div>
            <button type="button" className="asst-skills-foot" onClick={() => { setSkillOpen(false); setSettingsOpen(true) }}><AppIcon name="settings" size={13} />查看角色权限</button>
          </div>}
        </div>

        <div className="asst-home-note"><b>AI 自动执行</b> · 选品确认、审批和发布前会暂停，等你确认后再继续</div>

        <section className="asst-recent">
          <div className="asst-recent-head"><b>最近任务</b><button type="button" onClick={() => go('workspace')}>查看全部</button></div>
          {tasks.length ? <div className="asst-recent-grid">{tasks.slice(0, 4).map(task => <button type="button" className="asst-task-card" key={task.id} onClick={() => go(task.route)}>
            <span className="asst-task-icon"><AppIcon name={skills.find(skill => skill.id === task.skillId)?.icon ?? 'assistant'} size={15} /></span>
            <span className="asst-task-copy"><b>{task.goal}</b><small>{task.skillLabel}</small></span>
            <span className={`asst-task-status ${task.status}`}>{taskStatusLabel(task.status)}</span>
          </button>)}</div> : <div className="asst-recent-empty">还没有 AI 任务。输入一个目标，我会把它保存为任务并选择技能。</div>}
        </section>
      </section>
    </div>
    {settingsOpen && <AssistantSettings
      user={user}
      activePack={activePack}
      industryPacks={industryPacks}
      packId={packId}
      backendReady={backendReady}
      modelLabel={modelLabel}
      onSwitchPack={onSwitchPack}
      onClose={() => setSettingsOpen(false)}
      onProfessional={() => { setSettingsOpen(false); onProfessional() }}
      onLogout={onLogout}
    />}
  </div>
}
