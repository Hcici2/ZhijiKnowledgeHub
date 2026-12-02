export type TaskSection = '逾期' | '今天' | '即将到期' | '未安排' | '已完成'
export const taskSections: readonly TaskSection[] = ['逾期', '今天', '即将到期', '未安排', '已完成']

export function taskSection(task: { completed_at: string | null; due_date: string | null }, today: string, overdue: boolean): TaskSection {
  if (task.completed_at) return '已完成'
  if (!task.due_date) return '未安排'
  if (overdue) return '逾期'
  return task.due_date === today ? '今天' : '即将到期'
}

export function siteDomain(url: string): string {
  try {
    const site = new URL(url)
    return ['http:', 'https:'].includes(site.protocol) ? site.hostname : ''
  } catch {
    return ''
  }
}
