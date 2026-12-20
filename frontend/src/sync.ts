import type { Requester } from './timer.ts'

export type SyncState = 'stopped' | 'error' | 'conflict' | 'connected' | 'listening' | 'ready'

export interface SyncDevice {
  id: string
  name: string
  last_seen: number
  last_sync_at: number
  /** A short window of authenticated access, not a live socket. */
  online: boolean
}

export interface SyncHistoryItem {
  id: number
  at: number
  device: string
  direction: string
  ok: boolean
  summary: string
}

export interface SyncStatus {
  protocol: number
  enabled: boolean
  running: boolean
  state: SyncState
  auto_sync: boolean
  auto_reconnect: boolean
  wifi_only_attachments: boolean
  bind_address: string
  active_address: string
  active_port: number
  available_addresses: string[]
  devices: SyncDevice[]
  pending_count: number | null
  conflict_count: number
  last_sync_at: number
  transfer: string
  history: SyncHistoryItem[]
  data_version: number
  last_error: string
  invite_expires_at: number
}

export interface SyncSettingsPatch {
  enabled?: boolean
  auto_sync?: boolean
  auto_reconnect?: boolean
  wifi_only_attachments?: boolean
  bind_address?: string
  port?: number
}

export interface SyncPairInfo {
  invite: string
  qr_svg: string
  expires_at: number
  address: string
  port: number
  protocol: number
}

export interface SyncDiffLine {
  type: 'same' | 'pc_only' | 'mobile_only'
  text: string
}

export interface SyncTimerInterval {
  id?: string
  start: number
  end: number | null
  duration?: number
  work?: boolean
  device?: string
}

export interface SyncConflict {
  id: string
  kind: string
  kind_label: string
  title: string
  version: number
  current: Record<string, unknown> | null
  incoming: Record<string, unknown> | null
  overlapping_runs: Array<{ seq: number; owner: string; doc: Record<string, unknown> }>
  diff: SyncDiffLine[]
}

export interface SyncConflictResolution {
  choice: string
  version: number
  text?: string
  intervals?: Array<{ start: number; end: number; work: boolean; device?: string }>
}

export interface SyncResolveResponse {
  ok: boolean
  result: Record<string, unknown>
  status: SyncStatus
}

export type SyncStateTone = 'neutral' | 'active' | 'warn' | 'danger'

export interface SyncStatePresentation {
  badge: string
  tone: SyncStateTone
  summary: string
}

export async function syncRequest<T>(
  request: Requester,
  path: string,
  method = 'GET',
  data?: unknown
): Promise<T> {
  const response = await request('/api/sync' + path, {
    method,
    headers: data === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: data === undefined ? undefined : JSON.stringify(data)
  })
  let payload: unknown = null
  try {
    payload = await response.json()
  } catch {
    payload = null
  }
  if (!response.ok) {
    const detail =
      payload && typeof payload === 'object' && 'detail' in payload && typeof (payload as { detail?: unknown }).detail === 'string'
        ? (payload as { detail: string }).detail
        : '同步服务请求失败，请稍后重试。'
    throw new Error(detail)
  }
  return payload as T
}

export function describeSyncState(status: SyncStatus | null): SyncStatePresentation {
  if (!status) {
    return {
      badge: '读取中',
      tone: 'neutral',
      summary: '正在获取本机局域网同步状态…'
    }
  }
  const endpoint = status.active_address && status.active_port
    ? `${status.active_address}:${status.active_port}`
    : ''
  const recentCount = status.devices.filter(device => device.online).length

  if (status.state === 'error') {
    return {
      badge: '服务异常',
      tone: 'danger',
      summary: status.last_error || '局域网同步服务暂时不可用，请检查局域网连接或重试。'
    }
  }
  if (!status.enabled || !status.running || status.state === 'stopped') {
    return {
      badge: '已关闭',
      tone: 'neutral',
      summary: '局域网同步当前未开启，开启后可与同一 Wi-Fi 下的手机同步笔记、待办与附件。'
    }
  }
  if (status.state === 'conflict' || status.conflict_count > 0) {
    return {
      badge: `待处理冲突 (${status.conflict_count})`,
      tone: 'warn',
      summary: `检测到 ${status.conflict_count} 条双端修改冲突，请核对后选择保留或合并方案。`
    }
  }
  if (recentCount > 0) {
    const hint = status.last_sync_at ? '' : '等待手机确认首次同步，请在手机端检查自动同步设置。'
    return {
      badge: '近期访问',
      tone: 'active',
      summary: `${recentCount} 台设备近期访问过本机${endpoint ? `（${endpoint}）` : ''}。${hint}`
    }
  }
  if (status.devices.length > 0) {
    return {
      badge: '已配对',
      tone: 'active',
      summary: endpoint
        ? `已授权 ${status.devices.length} 台设备，监听地址 ${endpoint}，等待同一局域网下的手机连接。`
        : `已授权 ${status.devices.length} 台设备，等待同一局域网下的手机连接。`
    }
  }
  return {
    badge: '等待配对',
    tone: 'active',
    summary: endpoint
      ? `同步服务已就绪（${endpoint}），可生成二维码或配对串连接手机。`
      : '同步服务已就绪，可生成二维码或配对串连接手机。'
  }
}

export function formatSyncTime(ms: number | null | undefined): string {
  if (!ms || !Number.isFinite(ms) || ms <= 0) return '尚未同步'
  const date = new Date(ms)
  if (Number.isNaN(date.getTime())) return '尚未同步'
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}

export function toLocalDateTimeInput(ms: number | null | undefined): string {
  if (!ms || !Number.isFinite(ms) || ms <= 0) return ''
  const date = new Date(ms)
  if (Number.isNaN(date.getTime())) return ''
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

export function formatCountdown(expiresAtMs: number, nowMs = Date.now()): {
  active: boolean
  remainingSeconds: number
  label: string
} {
  if (!expiresAtMs || !Number.isFinite(expiresAtMs)) {
    return { active: false, remainingSeconds: 0, label: '配对码已过期' }
  }
  const remainingSeconds = Math.max(0, Math.ceil((expiresAtMs - nowMs) / 1000))
  if (remainingSeconds <= 0) {
    return { active: false, remainingSeconds: 0, label: '配对码已过期，请重新生成' }
  }
  const minutes = Math.floor(remainingSeconds / 60)
  const seconds = remainingSeconds % 60
  const pad = (n: number) => String(n).padStart(2, '0')
  return {
    active: true,
    remainingSeconds,
    label: `剩余 ${pad(minutes)}:${pad(seconds)}`
  }
}

export function buildSafeQrDataUrl(svg: string | null | undefined): string {
  if (!svg || typeof svg !== 'string') return ''
  const trimmed = svg.trim()
  if (!trimmed.startsWith('<svg') || !trimmed.endsWith('</svg>')) return ''
  if (/<script\b/i.test(trimmed)) return ''
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(trimmed)}`
}

export function isTextMergeableConflict(kind: string): boolean {
  return kind === 'note' || kind === 'review' || kind === 'task'
}

export function isTimerConflict(kind: string): boolean {
  return kind === 'active' || kind === 'run'
}

export function extractConflictMergeDefault(conflict: SyncConflict): string {
  const current = conflict.current
  const incoming = conflict.incoming
  if (conflict.kind === 'task') {
    const currentTitle = typeof current?.title === 'string' ? current.title : ''
    const incomingTitle = typeof incoming?.title === 'string' ? incoming.title : ''
    return currentTitle || incomingTitle
  }
  const currentBody = typeof current?.body === 'string' ? current.body : ''
  const incomingBody = typeof incoming?.body === 'string' ? incoming.body : ''
  return currentBody || incomingBody
}

export function extractConflictCustomInterval(conflict: SyncConflict): { start: string; end: string } {
  const incoming = conflict.incoming
  const rawIntervals = Array.isArray(incoming?.intervals) ? (incoming.intervals as SyncTimerInterval[]) : []
  const first = rawIntervals.find(item => item && item.work) ?? rawIntervals[0]
  const startMs = typeof first?.start === 'number' ? first.start : 0
  const endCandidate =
    (typeof first?.end === 'number' && first.end > 0 ? first.end : 0) ||
    (typeof incoming?.ended === 'number' ? incoming.ended : 0) ||
    (typeof incoming?.updated === 'number' ? incoming.updated : 0)
  return {
    start: toLocalDateTimeInput(startMs),
    end: toLocalDateTimeInput(endCandidate)
  }
}

export function directionLabel(direction: string): string {
  const map: Record<string, string> = {
    sync: '同步',
    push: '接收',
    pull: '发送',
    pair: '配对',
    finish: '同步确认',
    unpair: '解除配对',
    revoke: '撤销授权',
    conflict: '冲突处理'
  }
  return map[direction] ?? (direction || '同步')
}
