export const SYNC_PHASES = Object.freeze({
  UNPAIRED: 'unpaired',
  CONNECTED: 'connected',
  SYNCING: 'syncing',
  RETRYING: 'retrying',
  OFFLINE: 'offline',
  REVOKED: 'revoked',
  PROTOCOL_ERROR: 'protocol_error',
  CONFLICT: 'conflict'
})

const PHASE_META = Object.freeze({
  unpaired: { label: '未配对', tone: 'neutral' },
  connected: { label: '近期连接过', tone: 'ok' },
  syncing: { label: '同步中', tone: 'active' },
  retrying: { label: '等待重试', tone: 'warn' },
  offline: { label: '离线', tone: 'warn' },
  revoked: { label: '授权已撤销', tone: 'error' },
  protocol_error: { label: '协议异常', tone: 'error' },
  conflict: { label: '待处理冲突', tone: 'warn' }
})

export function validateInvite(raw) {
  const parts = String(raw || '').trim().split('|')
  if (parts.length !== 5 || parts[0] !== 'ZH1') return '请粘贴电脑显示的 ZH1 开头完整配对串。'
  const [, host, portText, pin, code] = parts
  const port = Number(portText)
  if (!/^(\d{1,3}\.){3}\d{1,3}$/.test(host) || host.split('.').some(n => Number(n) > 255)) {
    return '配对串中的局域网 IPv4 地址无效。'
  }
  if (!Number.isInteger(port) || port < 1 || port > 65535) return '配对串中的端口无效。'
  if (!/^[0-9a-f]{64}$/.test(pin)) return '配对串中的证书指纹格式无效。'
  if (!code) return '配对串缺少一次性配对码。'
  return ''
}

export function classifySyncError(error, operation) {
  const text = String(error?.message || error || '').trim()
  if (operation === 'pair') {
    let message = text || '配对失败，请检查电脑同步中心。'
    if (text.includes('403')) message = '配对邀请无效、已使用或已过期，请在电脑重新生成。'
    else if (/timed? ?out|failed to connect|refused|超时|unreachable/i.test(text)) {
      message = '连不上电脑，请确认两端在同一局域网，电脑同步服务正在监听，并使用当前地址的新二维码。'
    }
    return {code: 'pair_failed', revoked: false, fatal: false, offerLocalUnpair: false, message}
  }
  if (text.includes('403') || text.includes('撤销') || text.includes('授权无效')) {
    return {
      code: 'revoked',
      revoked: true,
      fatal: true,
      offerLocalUnpair: true,
      message: text || '同步授权已在电脑端撤销，可点击“仅解除本机配对”清理旧凭据。'
    }
  }
  if (text.includes('协议')) {
    return {
      code: 'protocol_error',
      revoked: false,
      fatal: true,
      offerLocalUnpair: false,
      message: text
    }
  }
  if (text.includes('Wi-Fi') || text.includes('WLAN')) {
    return {
      code: 'wifi_required',
      revoked: false,
      fatal: false,
      offerLocalUnpair: false,
      message: text
    }
  }
  return {
    code: 'offline',
    revoked: false,
    fatal: false,
    offerLocalUnpair: true,
    message: text || '连接失败，请检查同一 Wi-Fi 和电脑同步窗口，再重试。'
  }
}

export function describeUnpairResult(result) {
  if (result?.unpairMode === 'remote_and_local') {
    return '已撤销电脑端授权并清除本机配对凭据（本地资料已保留）。'
  }
  if (result?.unpairMode === 'local_only') {
    return '已仅清除本机配对凭据（本地资料已保留）。若电脑端仍保留该设备，请在电脑同步中心手动撤销授权。'
  }
  return '已更新配对状态。'
}

function parseNonNegativeInt(value) {
  if (value == null || value === '' || typeof value === 'boolean') return null
  const num = Number(value)
  if (!Number.isFinite(num) || !Number.isInteger(num) || num < 0) return null
  return num
}

function parsePositiveTimestamp(value) {
  if (value == null || value === '' || typeof value === 'boolean') return null
  if (typeof value === 'number') {
    return Number.isFinite(value) && value > 0 ? Math.trunc(value) : null
  }
  const text = String(value).trim()
  if (!text) return null
  if (/^\d+$/.test(text)) {
    const num = Number(text)
    return Number.isFinite(num) && num > 0 ? Math.trunc(num) : null
  }
  const parsed = Date.parse(text)
  return Number.isFinite(parsed) && parsed > 0 ? Math.trunc(parsed) : null
}

function parseCount(value) {
  if (typeof value === 'string' && /^[0-9]+$/.test(value)) value = Number(value)
  return Number.isSafeInteger(value) && value >= 0 ? value : null
}

function readCount(status, primary, alias) {
  if (!status || typeof status !== 'object') return null
  try {
    if (Object.prototype.hasOwnProperty.call(status,primary)) return parseCount(status[primary])
    return Object.prototype.hasOwnProperty.call(status,alias) ? parseCount(status[alias]) : null
  } catch {
    return null
  }
}

export function parsePendingCount(status) {
  return readCount(status,'pending','pendingCount')
}

export function parseConflictCount(status) {
  return readCount(status,'conflictCount','conflicts')
}

export function parseLastSuccessAt(status) {
  if (!status || typeof status !== 'object') return null
  const direct =
    parsePositiveTimestamp(status.lastSuccessAt) ??
    parsePositiveTimestamp(status.lastSyncAt) ??
    parsePositiveTimestamp(status.last_sync_at) ??
    parsePositiveTimestamp(status.last)
  if (direct != null) return direct

  if (Array.isArray(status.history)) {
    let latest = null
    for (const entry of status.history) {
      if (entry?.ok !== true || !/^(自动|手动)同步：/.test(entry.summary || '')) continue
      const at = parsePositiveTimestamp(entry.at)
      if (at != null && (latest == null || at > latest)) latest = at
    }
    if (latest != null) return latest
  }
  return null
}

export function formatPendingCount(pendingCount, unknownText = '未知') {
  const count = parseCount(pendingCount)
  if (count == null) return unknownText
  return `${count} 条`
}

export function formatLastSyncTime(timestampMs, unknownText = '未知') {
  const ms = parsePositiveTimestamp(timestampMs)
  if (ms == null) return unknownText
  const d = new Date(ms)
  if (Number.isNaN(d.getTime())) return unknownText
  const pad = n => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
}

export function formatRetryDelay(delayMs) {
  const ms = parseNonNegativeInt(delayMs)
  if (ms == null || ms <= 0) return ''
  const sec = Math.max(1, Math.round(ms / 1000))
  if (sec < 60) return `${sec} 秒后重试`
  const min = Math.floor(sec / 60)
  const rem = sec % 60
  return rem ? `${min} 分 ${rem} 秒后重试` : `${min} 分钟后重试`
}

function buildPhaseDetail(phase, ctx) {
  const {
    statusLoaded,
    pendingCount,
    conflictCount,
    error,
    retryDelayMs,
    deferredReload,
    notice,
    transfer,
    transferPercent
  } = ctx

  switch (phase) {
    case SYNC_PHASES.UNPAIRED:
      return statusLoaded
        ? '尚未与电脑配对，配对后可在同一局域网内自动同步。'
        : '正在获取同步状态或尚未配对。'
    case SYNC_PHASES.SYNCING:
      if (transfer) {
        return transferPercent != null ? `${transfer}（${transferPercent}%）` : transfer
      }
      return '正在与电脑交换最新更改…'
    case SYNC_PHASES.REVOKED:
      return error?.message || '同步授权已在电脑端撤销，可解除本机配对后重新配对。'
    case SYNC_PHASES.PROTOCOL_ERROR:
      return error?.message || '双端同步协议版本不兼容，请升级到同一版本后再同步。'
    case SYNC_PHASES.RETRYING: {
      const retryText = formatRetryDelay(retryDelayMs)
      const reason = error?.message || '暂时无法连接电脑'
      return retryText ? `${reason}，将在 ${retryText}。` : `${reason}，等待自动重试。`
    }
    case SYNC_PHASES.CONFLICT: {
      const countText = conflictCount != null && conflictCount > 0 ? `${conflictCount} 项` : ''
      return `存在 ${countText}待处理冲突，请查看并手动选择保留或合并版本。`
    }
    case SYNC_PHASES.OFFLINE:
      return error?.message || notice || '暂时无法连接电脑，请确认处于同一 Wi-Fi 且电脑端已开启同步。'
    case SYNC_PHASES.CONNECTED:
    default:
      if (deferredReload) return '已同步最新内容，关闭当前编辑草稿后将自动刷新视图。'
      if (notice) return notice
      if (pendingCount != null && pendingCount > 0) return `有 ${pendingCount} 条本地变更待同步。`
      return pendingCount === 0 ? '本机发送队列为空。对端变更以同步回执为准。' : '本机待发送数量暂时未知。'
  }
}

export function deriveSyncSnapshot(rawStatus, runtime = {}) {
  const raw = rawStatus && typeof rawStatus === 'object' ? rawStatus : null
  const statusLoaded = raw != null
  const peer = String(raw?.peer || '').trim()
  const paired = Boolean(peer) && raw?.state !== SYNC_PHASES.UNPAIRED
  const port = parseNonNegativeInt(raw?.port) ?? 0
  const peerOnline = typeof raw?.peerOnline === 'boolean' ? raw.peerOnline : null
  const auto = typeof raw?.auto === 'boolean' ? raw.auto : null
  const autoReconnect = typeof raw?.autoReconnect === 'boolean' ? raw.autoReconnect : null
  const wifiOnlyAttachments = typeof raw?.wifiOnlyAttachments === 'boolean' ? raw.wifiOnlyAttachments : null
  const onWifi = typeof raw?.onWifi === 'boolean' ? raw.onWifi : null
  const pendingCount = parsePendingCount(raw)
  const conflictCount = parseConflictCount(raw)
  const lastSuccessAt = parseLastSuccessAt(raw)
  const notice = String(raw?.notice || '').trim()
  const transfer = String(raw?.transfer || '').trim()
  const transferPercent = parseNonNegativeInt(raw?.transferPercent)
  const history = Array.isArray(raw?.history) ? raw.history : []

  const inFlight = Boolean(runtime.inFlight)
  const queued = Boolean(runtime.queued)
  const failCount = parseNonNegativeInt(runtime.failCount) ?? 0
  const haltedByFatal = Boolean(runtime.haltedByFatal)
  const deferredReload = Boolean(runtime.deferredReload)
  const retryPending = Boolean(runtime.retryPending)
  const retryDelayMs = retryPending ? parseNonNegativeInt(runtime.retryDelayMs) : null
  const nextRetryAt = retryPending ? parsePositiveTimestamp(runtime.nextRetryAt) : null
  const error = runtime.lastError && typeof runtime.lastError === 'object' ? runtime.lastError : null

  let phase = SYNC_PHASES.UNPAIRED
  if (inFlight && (!statusLoaded || paired)) {
    phase = SYNC_PHASES.SYNCING
  } else if (statusLoaded && !paired) {
    phase = SYNC_PHASES.UNPAIRED
  } else if (error?.revoked || error?.code === 'revoked' || raw?.state === SYNC_PHASES.REVOKED) {
    phase = SYNC_PHASES.REVOKED
  } else if (error?.code === 'protocol_error' || raw?.state === SYNC_PHASES.PROTOCOL_ERROR) {
    phase = SYNC_PHASES.PROTOCOL_ERROR
  } else if (retryPending) {
    phase = SYNC_PHASES.RETRYING
  } else if ((conflictCount != null && conflictCount > 0) || raw?.state === SYNC_PHASES.CONFLICT) {
    phase = SYNC_PHASES.CONFLICT
  } else if (error || raw?.state === SYNC_PHASES.OFFLINE || peerOnline === false) {
    phase = SYNC_PHASES.OFFLINE
  } else if (paired) {
    phase = SYNC_PHASES.CONNECTED
  } else {
    phase = SYNC_PHASES.UNPAIRED
  }

  const meta = PHASE_META[phase] || PHASE_META.unpaired
  const effectiveError = phase === SYNC_PHASES.UNPAIRED ? null : error
  const detail = buildPhaseDetail(phase, {
    statusLoaded,
    pendingCount,
    conflictCount,
    error: effectiveError,
    retryDelayMs,
    deferredReload,
    notice,
    transfer,
    transferPercent
  })

  return Object.freeze({
    phase,
    label: meta.label,
    tone: meta.tone,
    detail,
    statusLoaded,
    paired,
    peer,
    port,
    peerOnline,
    auto,
    autoReconnect,
    wifiOnlyAttachments,
    onWifi,
    pendingCount,
    pendingText: formatPendingCount(pendingCount),
    conflictCount,
    hasConflicts: (conflictCount != null && conflictCount > 0) || raw?.state === SYNC_PHASES.CONFLICT,
    lastSuccessAt,
    lastSuccessText: formatLastSyncTime(lastSuccessAt),
    inFlight,
    queued,
    failCount,
    haltedByFatal,
    deferredReload,
    retryPending,
    retryDelayMs,
    nextRetryAt,
    error: effectiveError,
    errorMessage: effectiveError?.message || '',
    offerLocalUnpair: Boolean(effectiveError?.offerLocalUnpair),
    notice,
    transfer,
    transferPercent,
    history,
    raw
  })
}
