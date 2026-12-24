import type { AuthUser } from './authApi'
import type { IconName } from './icons'

export type Domain = 'selection' | 'listing' | 'voice' | 'general'
export type Page = Domain | 'cases' | 'assistant' | 'home' | 'policy' | 'data' | 'management' | 'workspace' | 'market' | 'approvals' | 'review' | 'audit' | 'agents' | 'competitor' | 'automation' | 'more'
export type Tab = 'chat' | 'result' | 'evidence' | 'collab' | 'run'
export type RoleCard = { name: string; role: string; stage: string; color?: string; desc: string; tools?: string }

export const agents = [
  { id: 'general', number: '00', name: '通用运营问答', desc: '回答电商运营问题；数据型结论只基于你提供的资料。', status: '模型对话' },
  { id: 'selection', number: '01', name: '选品分析', desc: '解析商品资料，测算经营空间并识别选品风险。', status: '选品 Agent' },
  { id: 'listing', number: '02', name: '商品上新', desc: '基于上传资料分析上新准备情况并给出内容建议。', status: '模型对话' },
  { id: 'voice', number: '03', name: '客服问题归因', desc: '基于评价、退货原因和咨询记录归纳问题与证据。', status: '模型对话' },
]

export type NavModule = { id: Page; label: string; icon: IconName; hint?: string }

export const roleNavigation: Record<AuthUser['role'], { primary: NavModule[]; secondary: NavModule[] }> = {
  operator: {
    primary: [
      { id: 'cases', label: '我的工作', icon: 'workbench', hint: '按角色处理案件' },
      { id: 'assistant', label: 'AI 助理', icon: 'assistant', hint: '一句话下达运营任务' },
      { id: 'home', label: '工作台', icon: 'workbench', hint: '开始一项运营任务' },
      { id: 'selection', label: '选品分析', icon: 'selection', hint: '资料 → 结论 → 转交' },
      { id: 'data', label: '数据接入', icon: 'layers', hint: 'CSV 上传 → 映射 → 校验' },
      { id: 'workspace', label: '任务中心', icon: 'tasks' },
    ],
    secondary: [
      { id: 'voice', label: '客服归因', icon: 'voice' },
      { id: 'general', label: '运营问答', icon: 'chat' },
      { id: 'agents', label: 'Agent 中心', icon: 'chat' },
    ],
  },
  listing: {
    primary: [
      { id: 'cases', label: '我的工作', icon: 'workbench', hint: '待接手和待处理案件' },
      { id: 'assistant', label: 'AI 助理', icon: 'assistant', hint: '一句话下达运营任务' },
      { id: 'home', label: '工作台', icon: 'workbench', hint: '待接手的上新任务' },
      { id: 'workspace', label: '任务中心', icon: 'tasks' },
    ],
    secondary: [
      { id: 'voice', label: '客服归因', icon: 'voice' },
      { id: 'agents', label: 'Agent 中心', icon: 'chat' },
    ],
  },
  manager: {
    primary: [
      { id: 'cases', label: '我的工作', icon: 'workbench', hint: '待审批和待处理案件' },
      { id: 'assistant', label: 'AI 助理', icon: 'assistant', hint: '一句话下达运营任务' },
      { id: 'management', label: '管理总览', icon: 'management', hint: '进度、审批、催办' },
      { id: 'approvals', label: '审批', icon: 'approvals', hint: '选品和上新决策' },
    ],
    secondary: [
      { id: 'policy', label: '策略配置', icon: 'settings', hint: 'SLA 与风险准入（只读）' },
      { id: 'data', label: '数据接入', icon: 'layers', hint: '只读查看已导入数据集' },
      { id: 'review', label: '上线复盘', icon: 'review' },
      { id: 'agents', label: 'Agent 中心', icon: 'chat' },
      { id: 'audit', label: '审计日志', icon: 'approvals' },
      { id: 'more', label: '连接器', icon: 'server' },
    ],
  },
  admin: {
    primary: [{ id: 'cases', label: '我的工作', icon: 'workbench', hint: '待审批和待处理案件' }, { id: 'assistant', label: 'AI 助理', icon: 'assistant', hint: '一句话下达运营任务' }, { id: 'management', label: '管理总览', icon: 'management' }],
    secondary: [
      { id: 'policy', label: '策略配置', icon: 'settings', hint: 'SLA 与风险准入' },
      { id: 'data', label: '数据接入', icon: 'layers', hint: '只读查看已导入数据集' },
      { id: 'agents', label: 'Agent 中心', icon: 'chat' },
      { id: 'audit', label: '审计日志', icon: 'approvals' },
      { id: 'more', label: '连接器', icon: 'server' },
    ],
  },
}
export const tabItems: { id: Tab; label: string }[] = [
  { id: 'chat', label: '对话' },
  { id: 'result', label: '结果' },
  { id: 'evidence', label: '证据' },
  { id: 'collab', label: '协作' },
  { id: 'run', label: '运行' },
]
export const pageLabels: Record<Page, string> = {
  cases: '我的工作',
  assistant: 'AI 助理',
  home: '工作台',
  policy: '策略配置',
  data: '数据接入',
  management: '管理总览',
  selection: '选品分析',
  listing: '商品上新',
  voice: '客服问题归因',
  general: '通用运营问答',
  workspace: '任务中心',
  market: '市场对比',
  approvals: '审批队列',
  review: '上线复盘',
  audit: '审计日志',
  agents: 'Agent 中心',
  competitor: '竞品监控',
  automation: '自动化任务',
  more: '连接器',
}
export const pageDescriptions: Record<Page, string> = {
  cases: '按角色看待办案件、下一步、证据、审批和交接',
  assistant: '直接下达任务，由 AI 选择技能并调度流程',
  home: '按当前岗位开始工作',
  policy: '组织级 Case SLA 与选品风险准入规则',
  data: '真实 CSV 上传 → 字段映射 → 逐行校验 → 数据集 → 选品',
  management: '全局进度、审批、交接待办和催办',
  selection: '资料 → 选品结论 → 证据',
  listing: '选品结论 → 上新清单 → 内容与合规',
  voice: '评价 / 退货 / 咨询归因',
  general: '电商运营通用问答',
  workspace: 'AI 任务、材料、待办、最近运行和已保存结果',
  market: '官方导出 CSV 一键对比两个关键词/款式',
  approvals: '人工审批 / 审批 diff / 工作流回放',
  review: '基线 vs 实际 / 复盘发现 / 规则建议',
  audit: '登录、Copilot、审批、确认、交接和 SLA 的动作追溯',
  agents: '五个单 Agent 的统一入口、状态与最近运行',
  competitor: '竞品价格带、评分/评价变化和历史快照',
  automation: '定时选品、审批、交接资料与竞品检查',
  more: '发布网关、客服 feed 与竞品 feed 的连接器状态',
}
export const pageIcons: Record<Page, IconName> = {
  cases: 'workbench',
  assistant: 'assistant',
  home: 'workbench',
  policy: 'settings',
  data: 'layers',
  management: 'management',
  selection: 'selection',
  listing: 'listing',
  voice: 'voice',
  general: 'chat',
  workspace: 'tasks',
  market: 'market',
  approvals: 'approvals',
  review: 'review',
  audit: 'approvals',
  agents: 'chat',
  competitor: 'market',
  automation: 'tasks',
  more: 'server',
}
export const ROLE_CARDS: Record<'selection' | 'listing', RoleCard[]> = {
  selection: [
    { name: 'Coordinator', role: '工作流编排', stage: '规划中', color: 'default', desc: '负责任务图、步骤路由、handoff 和审批状态；当前 MVP 会话先以对话模式运行。', tools: '工作流状态 / 审批 / 事件流' },
    { name: 'Selection Analyst', role: '选品分析', stage: '已接入', color: 'green', desc: '复用现有资料解析、信息提取、财务、风险、检索和报告 Skill；选品结果通过 /api/run 适配并展示。', tools: 'parse_materials / extract_product_info / finance_calc / assess_risk / search_knowledge / build_report' },
    { name: 'Competitor Analyst', role: '竞品分析', stage: 'MVP 内覆盖', color: 'blue', desc: 'MVP 由 Selection Analyst 的竞品卡、评论和价格提取覆盖；独立角色与监控留到增强阶段。', tools: '竞品卡 / 评论 / 价格表' },
  ],
  listing: [
    { name: 'Coordinator', role: '工作流编排', stage: '规划中', color: 'default', desc: '串联选品结论、渠道规则、内容生成、合规审核和人工确认。', tools: '工作流状态 / 审批 / 事件流' },
    { name: 'Listing Planner', role: '上新计划', stage: '已接入', color: 'green', desc: '将选品结论、材料清单与渠道规则转成渠道检查清单、缺口、排期和任务草案。', tools: '材料清单 / 渠道规则 / 任务草案' },
    { name: 'Content Creator', role: '内容草案', stage: '已接入', color: 'green', desc: '真实模型优先，Mock/调用失败时使用规则草案；输出标题、卖点、属性、主图/详情 brief 与 claim。', tools: '已审批事实 / 渠道文案规范' },
    { name: 'Compliance Reviewer', role: '合规预审', stage: '已接入', color: 'green', desc: '检查必填字段、标题长度、禁用词、claim 和资料缺口；阻断项必须修复后再审批。', tools: '规则包 / 内容草案 / 证据' },
  ],
}
