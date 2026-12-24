import type { AuthUser } from './authApi'
import type { IconName } from './icons'

export const ROLE_ORDER: AuthUser['role'][] = ['operator', 'listing', 'manager', 'admin']

export const ROLE_META: Record<AuthUser['role'], { label: string; icon: IconName; tagline: string; description: string; highlights: string[] }> = {
  operator: {
    label: '运营',
    icon: 'selection',
    tagline: '判断商品，提交选品结论',
    description: '负责选品分析、市场对比和确认结论；确认后交给主决策审批。',
    highlights: ['选品分析', '市场对比', '确认结论'],
  },
  listing: {
    label: '上新专员',
    icon: 'listing',
    tagline: '接手结论，准备商品上新',
    description: '从待接手交接开始，生成渠道清单、内容草案、合规预审和任务草案。',
    highlights: ['接手交接', '上新准备', '内容与合规'],
  },
  manager: {
    label: '主决策',
    icon: 'management',
    tagline: '审批与调度，推动任务流转',
    description: '查看全局进度，处理审批、催办、改派和上线复盘。',
    highlights: ['管理总览', '审批决策', '催办与改派'],
  },
  admin: {
    label: '管理员',
    icon: 'server',
    tagline: '管理连接器、配置与审计',
    description: '维护行业包、外部连接器、审计日志和自动化策略。',
    highlights: ['连接器', '审计日志', '系统配置'],
  },
}

const PERMISSION_LABELS: Record<string, string> = {
  'selection:run': '选品运行',
  'selection:confirm': '确认结论',
  'selection:read': '选品查看',
  'listing:read': '上新查看',
  'listing:prepare': '上新准备',
  'listing:submit': '提交上新',
  'market:run': '市场对比',
  'review:run': '上线复盘',
  'report:read': '报告查看',
  'report:read_all': '全局报告',
  'report:export': '导出报告',
  'workspace:read': '工作区查看',
  'workspace:write': '工作区编辑',
  'task:read': '任务查看',
  'task:write': '任务编辑',
  'task:read_all': '全局任务',
  'task:remind': '催办',
  'task:urge': '督办',
  'task:escalate': 'SLA 升级',
  'task:reassign': '改派',
  'task:prioritize': '提优先级',
  'task:request_update': '请求更新',
  'task:return_for_rework': '退回重做',
  'workflow:control': '工作流控制',
  'workflow:read_all': '全局工作流',
  'approval:read_all': '审批查看',
  'approval:decide': '审批决策',
  'management:read_all': '管理总览',
  'connector:read': '连接器查看',
  'connector:manage': '连接器管理',
  'audit:read': '审计日志',
  'config:manage': '配置管理',
  'pack:manage': '行业包管理',
}

const PERMISSION_PRIORITY = [
  'selection:run', 'selection:confirm', 'market:run', 'review:run',
  'listing:prepare', 'listing:submit', 'approval:decide', 'management:read_all',
  'task:remind', 'task:reassign', 'task:prioritize', 'task:escalate',
  'task:request_update', 'task:return_for_rework', 'workflow:control',
  'connector:manage', 'audit:read', 'config:manage', 'pack:manage',
]

export function permissionLabels(permissions: string[] | undefined, limit = 4): string[] {
  const items = Array.from(new Set(permissions ?? []))
  const rank = (permission: string) => {
    const index = PERMISSION_PRIORITY.indexOf(permission)
    return index === -1 ? PERMISSION_PRIORITY.length : index
  }
  return items
    .sort((a, b) => rank(a) - rank(b) || a.localeCompare(b))
    .map(permission => PERMISSION_LABELS[permission] ?? permission)
    .slice(0, limit)
}
