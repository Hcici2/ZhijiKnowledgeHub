import test from 'node:test'
import assert from 'node:assert/strict'
import {
  buildSafeQrDataUrl,
  describeSyncState,
  directionLabel,
  extractConflictCustomInterval,
  extractConflictMergeDefault,
  formatCountdown,
  formatSyncTime,
  isTextMergeableConflict,
  isTimerConflict,
  syncRequest
} from '../src/sync.ts'

function baseStatus(overrides = {}) {
  return {
    protocol: 1,
    enabled: true,
    running: true,
    state: 'ready',
    auto_sync: true,
    auto_reconnect: true,
    wifi_only_attachments: true,
    bind_address: 'auto',
    active_address: '192.168.1.25',
    active_port: 38463,
    available_addresses: ['192.168.1.25'],
    devices: [],
    pending_count: 0,
    conflict_count: 0,
    last_sync_at: 0,
    transfer: '',
    history: [],
    data_version: 0,
    last_error: '',
    invite_expires_at: 0,
    ...overrides
  }
}

test('同步状态区分关闭、等待配对、近期访问、冲突与异常', () => {
  assert.equal(describeSyncState(null).badge, '读取中')

  const stopped = describeSyncState(baseStatus({ enabled: false, running: false, state: 'stopped' }))
  assert.equal(stopped.badge, '已关闭')
  assert.equal(stopped.tone, 'neutral')

  const ready = describeSyncState(baseStatus({ state: 'ready' }))
  assert.equal(ready.badge, '等待配对')
  assert.equal(ready.tone, 'active')
  assert.match(ready.summary, /192\.168\.1\.25:38463/)

  const connected = describeSyncState(baseStatus({
    state: 'connected',
    devices: [{ id: 'dev-1', name: 'Pixel', last_seen: 1700000000000, online: true }]
  }))
  assert.equal(connected.badge, '近期访问')
  assert.match(connected.summary, /1 台设备近期访问/)
  assert.match(connected.summary, /首次同步/)

  const conflict = describeSyncState(baseStatus({ state: 'conflict', conflict_count: 2 }))
  assert.equal(conflict.badge, '待处理冲突 (2)')
  assert.equal(conflict.tone, 'warn')

  const errored = describeSyncState(baseStatus({ running: false, state: 'error', last_error: '端口占用' }))
  assert.equal(errored.badge, '服务异常')
  assert.equal(errored.tone, 'danger')
  assert.equal(errored.summary, '端口占用')
})

test('旧连接标识不代表设备当前在线，成功确认后不再提示首次同步', () => {
  const peer = { id: 'a', online: false, last_seen: 1700000000000, last_sync_at: 1700000000000 }
  const stale = baseStatus({state: 'connected', devices: [peer], last_sync_at: peer.last_sync_at})
  assert.equal(describeSyncState(stale).badge, '已配对')
  assert.equal(describeSyncState({...stale, devices: []}).badge, '等待配对')
  const recent = describeSyncState({...stale, devices: [{...peer, online: true}]})
  assert.equal(recent.badge, '近期访问')
  assert.doesNotMatch(recent.summary, /首次同步|已连接/)
  assert.equal(directionLabel('finish'), '同步确认')
  assert.equal(directionLabel('unpair'), '解除配对')
})

test('最近同步时间与配对倒计时格式化正确处理空值与边界', () => {
  assert.equal(formatSyncTime(0), '尚未同步')
  assert.equal(formatSyncTime(null), '尚未同步')
  assert.equal(formatSyncTime(NaN), '尚未同步')
  assert.match(formatSyncTime(1700000000000), /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/)

  const active = formatCountdown(10_000 + 125_000, 10_000)
  assert.equal(active.active, true)
  assert.equal(active.remainingSeconds, 125)
  assert.equal(active.label, '剩余 02:05')

  const expired = formatCountdown(10_000, 10_500)
  assert.equal(expired.active, false)
  assert.equal(expired.remainingSeconds, 0)
  assert.match(expired.label, /已过期/)
})

test('本地二维码 SVG 安全转为 data URL 并拒绝脚本注入', () => {
  const svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10"/></svg>'
  const dataUrl = buildSafeQrDataUrl(svg)
  assert.ok(dataUrl.startsWith('data:image/svg+xml;charset=utf-8,'))
  assert.equal(buildSafeQrDataUrl(''), '')
  assert.equal(buildSafeQrDataUrl('<div>not svg</div>'), '')
  assert.equal(buildSafeQrDataUrl('<svg><script>alert(1)</script></svg>'), '')
})

test('冲突辅助逻辑正确区分文本合并、计时裁决与默认值提取', () => {
  assert.equal(isTextMergeableConflict('note'), true)
  assert.equal(isTextMergeableConflict('review'), true)
  assert.equal(isTextMergeableConflict('task'), true)
  assert.equal(isTextMergeableConflict('run'), false)
  assert.equal(isTimerConflict('run'), true)
  assert.equal(isTimerConflict('active'), true)
  assert.equal(isTimerConflict('note'), false)

  const noteConflict = {
    id: 'c1',
    kind: 'note',
    kind_label: '笔记冲突',
    title: '周报',
    version: 3,
    current: { body: '电脑版本正文' },
    incoming: { body: '手机版本正文' },
    overlapping_runs: [],
    diff: []
  }
  assert.equal(extractConflictMergeDefault(noteConflict), '电脑版本正文')

  const taskConflict = {
    id: 'c2',
    kind: 'task',
    kind_label: '任务冲突',
    title: '提交设计稿',
    version: 2,
    current: { title: '电脑端任务名' },
    incoming: { title: '手机端任务名' },
    overlapping_runs: [],
    diff: []
  }
  assert.equal(extractConflictMergeDefault(taskConflict), '电脑端任务名')

  const timerConflict = {
    id: 'c3',
    kind: 'run',
    kind_label: '计时区间冲突',
    title: '专注写作',
    version: 5,
    current: null,
    incoming: {
      intervals: [
        { start: 1700000000000, end: 1700001800000, work: true }
      ]
    },
    overlapping_runs: [],
    diff: []
  }
  const custom = extractConflictCustomInterval(timerConflict)
  assert.match(custom.start, /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/)
  assert.match(custom.end, /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/)
  assert.equal(directionLabel('revoke'), '撤销授权')
  assert.equal(directionLabel('conflict'), '冲突处理')
})

test('syncRequest 正确序列化请求体并透传后端中文错误信息', async () => {
  let capturedUrl = ''
  let capturedInit = null
  const okRequester = async (url, init) => {
    capturedUrl = url
    capturedInit = init
    return new Response(JSON.stringify({ enabled: true }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' }
    })
  }
  const data = await syncRequest(okRequester, '/settings', 'PUT', { auto_sync: false })
  assert.equal(capturedUrl, '/api/sync/settings')
  assert.equal(capturedInit.method, 'PUT')
  assert.equal(capturedInit.body, JSON.stringify({ auto_sync: false }))
  assert.deepEqual(data, { enabled: true })

  const failRequester = async () =>
    new Response(JSON.stringify({ detail: '未找到对应设备授权。' }), {
      status: 404,
      headers: { 'Content-Type': 'application/json' }
    })
  await assert.rejects(
    () => syncRequest(failRequester, '/devices/missing/revoke', 'POST'),
    /未找到对应设备授权/
  )
})
