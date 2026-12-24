export const TASK_STATUS_LABELS: Record<string, string> = {
  routed: '已分发',
  needs_input: '待补充资料',
  waiting_confirmation: '待运营确认',
  waiting_approval: '待主决策审批',
  waiting_handoff: '待上新接手',
  completed: '已完成',
  failed: '失败',
  cancelled: '已取消',
}

export function taskStatusLabel(status: string): string {
  return TASK_STATUS_LABELS[status] ?? status
}

export function isTaskActive(status: string): boolean {
  return !['completed', 'failed', 'cancelled'].includes(status)
}

export function taskNeedsAttention(status: string): boolean {
  return ['needs_input', 'waiting_confirmation', 'waiting_approval', 'waiting_handoff'].includes(status)
}

export function taskNextAction(status: string): string {
  return {
    routed: '打开工作流',
    needs_input: '去补充资料',
    waiting_confirmation: '去确认结论',
    waiting_approval: '查看审批状态',
    waiting_handoff: '查看交接状态',
    completed: '查看结果',
    failed: '查看原因',
    cancelled: '查看任务',
  }[status] ?? '打开'
}
