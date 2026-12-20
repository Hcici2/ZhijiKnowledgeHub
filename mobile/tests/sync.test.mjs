import test from 'node:test'
import assert from 'node:assert/strict'
import {
  SYNC_PHASES,
  validateInvite,
  classifySyncError,
  describeUnpairResult,
  parsePendingCount,
  parseConflictCount,
  parseLastSuccessAt,
  formatPendingCount,
  formatLastSyncTime,
  formatRetryDelay,
  deriveSyncSnapshot
} from '../syncState.js'
import { createSyncCoordinator, BACKOFF_STEPS_MS } from '../syncCoordinator.js'

function createFakeClock(startMs = 1765180800000) {
  let currentMs = startMs
  let nextId = 1
  const timers = new Map()
  return {
    now: () => currentMs,
    setTimer(fn, ms) {
      const id = nextId++
      timers.set(id, { id, fn, runAt: currentMs + ms, delay: ms })
      return id
    },
    clearTimer(id) {
      timers.delete(id)
    },
    pending() {
      return Array.from(timers.values()).sort((a, b) => a.runAt - b.runAt)
    },
    async advanceBy(ms) {
      currentMs += ms
      while (true) {
        const due = Array.from(timers.values())
          .filter(t => t.runAt <= currentMs)
          .sort((a, b) => a.runAt - b.runAt)
        if (!due.length) break
        const next = due[0]
        timers.delete(next.id)
        next.fn()
        await Promise.resolve()
        await Promise.resolve()
      }
    }
  }
}

test('validateInvite accepts valid ZH1 invite and rejects malformed values', () => {
  const pin = 'a'.repeat(64)
  assert.equal(validateInvite(`ZH1|192.168.31.10|38463|${pin}|one-time-code`), '')
  assert.notEqual(validateInvite(''), '')
  assert.notEqual(validateInvite(`ZH2|192.168.31.10|38463|${pin}|code`), '')
  assert.notEqual(validateInvite(`ZH1|999.1.1.1|38463|${pin}|code`), '')
  assert.notEqual(validateInvite(`ZH1|192.168.31.10|0|${pin}|code`), '')
  assert.notEqual(validateInvite('ZH1|192.168.31.10|38463|shortpin|code'), '')
  assert.notEqual(validateInvite(`ZH1|192.168.31.10|38463|${pin}|`), '')
})

test('classifySyncError distinguishes revocation, protocol mismatch, Wi-Fi policy and offline errors', () => {
  const revoked = classifySyncError(new Error('同步授权无效或已在电脑端撤销（HTTP 403）'))
  assert.equal(revoked.code, 'revoked')
  assert.equal(revoked.revoked, true)
  assert.equal(revoked.fatal, true)
  assert.equal(revoked.offerLocalUnpair, true)

  const protocol = classifySyncError(new Error('同步协议版本不兼容，已拒绝配对'))
  assert.equal(protocol.code, 'protocol_error')
  assert.equal(protocol.revoked, false)
  assert.equal(protocol.fatal, true)
  assert.equal(protocol.offerLocalUnpair, false)

  const wifi = classifySyncError(new Error('当前非 Wi-Fi 网络，已暂停同步附件'))
  assert.equal(wifi.code, 'wifi_required')
  assert.equal(wifi.revoked, false)
  assert.equal(wifi.fatal, false)
  assert.equal(wifi.offerLocalUnpair, false)

  const offline = classifySyncError(new Error('failed to connect to /192.168.1.9'))
  assert.equal(offline.code, 'offline')
  assert.equal(offline.revoked, false)
  assert.equal(offline.fatal, false)
  assert.equal(offline.offerLocalUnpair, true)
})

test('describeUnpairResult clearly differentiates remote+local vs local-only unpair', () => {
  const both = describeUnpairResult({ unpairMode: 'remote_and_local' })
  const local = describeUnpairResult({ unpairMode: 'local_only' })
  assert.match(both, /撤销电脑端授权/)
  assert.match(local, /仅清除本机配对凭据/)
  assert.match(local, /电脑同步中心/)
})

test('pending count and last successful sync time report 未知 when reliable data is absent', () => {
  assert.equal(parsePendingCount(null), null)
  assert.equal(parsePendingCount({}), null)
  assert.equal(parsePendingCount({ pending: '' }), null)
  assert.equal(parsePendingCount({ pending: -2 }), null)
  assert.equal(parsePendingCount({ pending: Number.NaN }), null)
  assert.equal(formatPendingCount(null), '未知')
  assert.equal(formatPendingCount(0), '0 条')
  assert.equal(formatPendingCount('3'), '3 条')

  assert.equal(parseLastSuccessAt(null), null)
  assert.equal(parseLastSuccessAt({ last: '0' }), null)
  assert.equal(
    parseLastSuccessAt({
      last: '0',
      history: [{ at: 1765180800000, ok: false, summary: '未完成：连接超时' }]
    }),
    null
  )
  assert.equal(formatLastSyncTime(null), '未知')
  assert.equal(formatLastSyncTime(0), '未知')

  const fromHistory = parseLastSuccessAt({
    last: '0',
    history: [
      { at: 1765180900000, ok: false, summary: '未完成：断网' },
      { at: 1765180800000, ok: true, summary: '自动同步：已是最新' }
    ]
  })
  assert.equal(fromHistory, 1765180800000)
  assert.match(formatLastSyncTime(fromHistory), /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/)
  assert.equal(formatRetryDelay(5000), '5 秒后重试')
  assert.equal(formatRetryDelay(120000), '2 分钟后重试')
})

test('deriveSyncSnapshot distinguishes all 8 sync phases with readable labels and unknown fallbacks', () => {
  const initial = deriveSyncSnapshot(null)
  assert.equal(initial.phase, SYNC_PHASES.UNPAIRED)
  assert.equal(initial.label, '未配对')
  assert.equal(initial.statusLoaded, false)
  assert.equal(initial.pendingCount, null)
  assert.equal(initial.pendingText, '未知')
  assert.equal(initial.lastSuccessAt, null)
  assert.equal(initial.lastSuccessText, '未知')

  const basePaired = {
    peer: '192.168.31.10',
    port: 38463,
    peerOnline: true,
    state: 'connected',
    auto: true,
    autoReconnect: true,
    wifiOnlyAttachments: true,
    onWifi: true,
    conflictCount: 0,
    pending: 0,
    last: '1765180800000',
    history: []
  }

  const connected = deriveSyncSnapshot(basePaired)
  assert.equal(connected.phase, SYNC_PHASES.CONNECTED)
  assert.equal(connected.label, '近期连接过')
  assert.equal(connected.pendingCount, 0)
  assert.equal(connected.pendingText, '0 条')
  assert.equal(connected.lastSuccessAt, 1765180800000)
  assert.notEqual(connected.lastSuccessText, '未知')

  const syncing = deriveSyncSnapshot(
    { ...basePaired, transfer: '正在同步附件', transferPercent: 45 },
    { inFlight: true }
  )
  assert.equal(syncing.phase, SYNC_PHASES.SYNCING)
  assert.equal(syncing.label, '同步中')
  assert.match(syncing.detail, /正在同步附件（45%）/)

  const retrying = deriveSyncSnapshot(
    { ...basePaired, peerOnline: false, state: 'offline' },
    {
      failCount: 1,
      retryPending: true,
      retryDelayMs: 5000,
      nextRetryAt: 1765180805000,
      lastError: classifySyncError(new Error('连接超时'))
    }
  )
  assert.equal(retrying.phase, SYNC_PHASES.RETRYING)
  assert.equal(retrying.label, '等待重试')
  assert.match(retrying.detail, /5 秒后重试/)

  const offline = deriveSyncSnapshot(
    { ...basePaired, peerOnline: false, state: 'offline' },
    { lastError: classifySyncError(new Error('网络不可达')) }
  )
  assert.equal(offline.phase, SYNC_PHASES.OFFLINE)
  assert.equal(offline.label, '离线')
  assert.equal(offline.errorMessage, '网络不可达')

  const revoked = deriveSyncSnapshot(basePaired, {
    haltedByFatal: true,
    lastError: classifySyncError(new Error('HTTP 403 授权已撤销'))
  })
  assert.equal(revoked.phase, SYNC_PHASES.REVOKED)
  assert.equal(revoked.label, '授权已撤销')
  assert.equal(revoked.offerLocalUnpair, true)

  const protocolErr = deriveSyncSnapshot(basePaired, {
    haltedByFatal: true,
    lastError: classifySyncError(new Error('协议版本不兼容'))
  })
  assert.equal(protocolErr.phase, SYNC_PHASES.PROTOCOL_ERROR)
  assert.equal(protocolErr.label, '协议异常')
  assert.equal(protocolErr.offerLocalUnpair, false)

  const conflict = deriveSyncSnapshot({
    ...basePaired,
    state: 'conflict',
    conflictCount: 2
  })
  assert.equal(conflict.phase, SYNC_PHASES.CONFLICT)
  assert.equal(conflict.label, '待处理冲突')
  assert.equal(conflict.hasConflicts, true)
  assert.match(conflict.detail, /2 项/)
})

test('coordinator publishes subscribable live snapshots across sync lifecycle and applyStatus', async () => {
  const clock = createFakeClock()
  let currentStatus = {
    peer: '192.168.31.10',
    port: 38463,
    peerOnline: true,
    state: 'connected',
    auto: true,
    pending: 2,
    conflictCount: 0,
    last: '0'
  }
  const seenPhases = []
  const coordinator = createSyncCoordinator({
    readStatus: async () => currentStatus,
    runExchange: async () => {
      currentStatus = {
        ...currentStatus,
        pending: 0,
        last: String(clock.now())
      }
      return currentStatus
    },
    setTimer: clock.setTimer,
    clearTimer: clock.clearTimer,
    now: clock.now
  })

  const unsubscribe = coordinator.subscribe(snap => {
    seenPhases.push(snap.phase)
  })
  // throwing subscriber must not break coordinator notifications
  coordinator.subscribe(() => {
    throw new Error('ui error')
  })

  assert.deepEqual(seenPhases, [SYNC_PHASES.UNPAIRED])
  await coordinator.trigger({ reason: 'manual', manual: true })
  assert.deepEqual(seenPhases, [SYNC_PHASES.UNPAIRED, SYNC_PHASES.SYNCING, SYNC_PHASES.CONNECTED])
  assert.equal(coordinator.getSnapshot().pendingCount, 0)
  assert.equal(coordinator.getSnapshot().lastSuccessAt, clock.now())

  coordinator.applyStatus({ ...currentStatus, conflictCount: 1, state: 'conflict' })
  assert.equal(coordinator.getSnapshot().phase, SYNC_PHASES.CONFLICT)

  coordinator.applyStatus({ peer: '', state: 'unpaired', pending: 0, conflictCount: 0, last: '0' })
  assert.equal(coordinator.getSnapshot().phase, SYNC_PHASES.UNPAIRED)

  unsubscribe()
  const countAfterUnsub = seenPhases.length
  await coordinator.refreshStatus()
  assert.equal(seenPhases.length, countAfterUnsub)
  coordinator.destroy()
})

test('coordinator preserves debounce coalescing and single-flight mutex queuing', async () => {
  const clock = createFakeClock()
  const reasons = []
  let releaseFirst = null
  let callIndex = 0

  const pairedStatus = {
    peer: '192.168.31.10',
    port: 38463,
    peerOnline: true,
    state: 'connected',
    auto: true,
    pending: 1,
    conflictCount: 0,
    last: '0'
  }

  const coordinator = createSyncCoordinator({
    readStatus: async () => pairedStatus,
    runExchange: async reason => {
      reasons.push(reason)
      callIndex += 1
      if (callIndex === 1) {
        await new Promise(resolve => { releaseFirst = resolve })
      }
      return { ...pairedStatus, pending: 0, last: String(clock.now()) }
    },
    debounceMs: 1200,
    pollMs: 30000,
    setTimer: clock.setTimer,
    clearTimer: clock.clearTimer,
    now: clock.now
  })

  // Debounce coalesces rapid local edits into a single sync run
  coordinator.notifyLocalChange('edit_1')
  await clock.advanceBy(600)
  coordinator.notifyLocalChange('edit_2')
  await clock.advanceBy(600)
  assert.equal(reasons.length, 0)

  await clock.advanceBy(600)
  assert.deepEqual(reasons, ['edit_2'])
  assert.equal(coordinator.getState().inFlight, true)
  assert.equal(coordinator.getSnapshot().phase, SYNC_PHASES.SYNCING)

  // Concurrent triggers while in-flight coalesce into one follow-up run
  await coordinator.trigger({ reason: 'network', manual: false })
  const queuedRun = coordinator.trigger({ reason: 'manual', manual: true })
  assert.equal(coordinator.getState().queued, true)
  assert.equal(reasons.length, 1)

  releaseFirst()
  await new Promise(resolve => setImmediate(resolve))
  assert.deepEqual(reasons, ['edit_2', 'manual'])
  assert.equal(coordinator.getState().inFlight, false)
  assert.equal(coordinator.getState().queued, false)
  coordinator.destroy()
})

test('coordinator applies exponential backoff, halts on fatal errors, and recovers cleanly', async () => {
  const clock = createFakeClock()
  let mode = 'offline'
  let hidden = false
  let exchangeCalls = 0

  const pairedStatus = {
    peer: '192.168.31.10',
    port: 38463,
    peerOnline: false,
    state: 'offline',
    auto: true,
    pending: 1,
    conflictCount: 0,
    last: '0'
  }

  const coordinator = createSyncCoordinator({
    readStatus: async () => pairedStatus,
    runExchange: async () => {
      exchangeCalls += 1
      if (mode === 'offline') throw new Error('failed to connect')
      if (mode === 'revoked') throw new Error('HTTP 403 授权无效')
      if (mode === 'protocol') throw new Error('协议版本不匹配')
      return {
        ...pairedStatus,
        peerOnline: true,
        state: 'connected',
        pending: 0,
        last: String(clock.now())
      }
    },
    isHidden: () => hidden,
    setTimer: clock.setTimer,
    clearTimer: clock.clearTimer,
    now: clock.now
  })

  // First failure schedules step 0 backoff (5000ms)
  await coordinator.trigger({ reason: 'startup', manual: false })
  let snap = coordinator.getSnapshot()
  assert.equal(snap.phase, SYNC_PHASES.RETRYING)
  assert.equal(snap.failCount, 1)
  assert.equal(snap.retryDelayMs, BACKOFF_STEPS_MS[0])
  assert.equal(snap.nextRetryAt, clock.now() + BACKOFF_STEPS_MS[0])
  assert.equal(snap.lastSuccessAt, null)
  assert.equal(snap.lastSuccessText, '未知')

  // Advancing 5000ms triggers retry #1, fails again -> step 1 backoff (15000ms)
  await clock.advanceBy(BACKOFF_STEPS_MS[0])
  snap = coordinator.getSnapshot()
  assert.equal(snap.phase, SYNC_PHASES.RETRYING)
  assert.equal(snap.failCount, 2)
  assert.equal(snap.retryDelayMs, BACKOFF_STEPS_MS[1])

  // When hidden, failure does not schedule retry and settles in offline phase
  hidden = true
  await coordinator.trigger({ reason: 'manual_hidden', manual: false })
  snap = coordinator.getSnapshot()
  assert.equal(snap.phase, SYNC_PHASES.OFFLINE)
  assert.equal(snap.retryPending, false)
  hidden = false

  // Revoked error halts auto retries and network triggers
  mode = 'revoked'
  await coordinator.trigger({ reason: 'network', manual: false })
  snap = coordinator.getSnapshot()
  assert.equal(snap.phase, SYNC_PHASES.REVOKED)
  assert.equal(snap.haltedByFatal, true)
  assert.equal(snap.retryPending, false)

  const callsWhenHalted = exchangeCalls
  coordinator.notifyNetworkAvailable()
  coordinator.notifyForeground()
  await Promise.resolve()
  assert.equal(exchangeCalls, callsWhenHalted)

  // Protocol error via manual trigger rejects and keeps fatal halt
  mode = 'protocol'
  await assert.rejects(() => coordinator.trigger({ reason: 'manual', manual: true }), /协议版本不匹配/)
  snap = coordinator.getSnapshot()
  assert.equal(snap.phase, SYNC_PHASES.PROTOCOL_ERROR)
  assert.equal(snap.haltedByFatal, true)

  // Manual trigger succeeds once issue is resolved and clears fatal state
  mode = 'ok'
  await coordinator.trigger({ reason: 'manual', manual: true })
  snap = coordinator.getSnapshot()
  assert.equal(snap.phase, SYNC_PHASES.CONNECTED)
  assert.equal(snap.haltedByFatal, false)
  assert.equal(snap.failCount, 0)
  assert.equal(snap.error, null)
  coordinator.destroy()
})

test('coordinator preserves draft protection and defers reload until draft closes', async () => {
  const clock = createFakeClock()
  let activeDraft = true
  const syncedReasons = []

  const status = {
    peer: '192.168.31.10',
    port: 38463,
    peerOnline: true,
    state: 'connected',
    auto: true,
    pending: 0,
    conflictCount: 0,
    last: String(clock.now())
  }

  const coordinator = createSyncCoordinator({
    readStatus: async () => status,
    runExchange: async () => status,
    hasActiveDraft: () => activeDraft,
    onSynced: async (_st, reason) => { syncedReasons.push(reason) },
    setTimer: clock.setTimer,
    clearTimer: clock.clearTimer,
    now: clock.now
  })

  await coordinator.trigger({ reason: 'periodic', manual: false })
  assert.deepEqual(syncedReasons, [])
  assert.equal(coordinator.getState().deferredReload, true)
  assert.equal(coordinator.getSnapshot().deferredReload, true)
  assert.match(coordinator.getSnapshot().detail, /草稿/)

  // Still active draft: notifyDraftClosed must not reload prematurely
  await coordinator.notifyDraftClosed()
  assert.deepEqual(syncedReasons, [])

  // Draft closed: deferred reload fires and clears flag
  activeDraft = false
  await coordinator.notifyDraftClosed()
  assert.deepEqual(syncedReasons, ['draft_closed'])
  assert.equal(coordinator.getState().deferredReload, false)
  assert.equal(coordinator.getSnapshot().deferredReload, false)
  coordinator.destroy()
})

test('coordinator skips auto exchange when auto is disabled but still honors manual trigger', async () => {
  const clock = createFakeClock()
  let exchangeCount = 0
  const status = {
    peer: '192.168.31.10',
    port: 38463,
    peerOnline: true,
    state: 'connected',
    auto: false,
    pending: 3,
    conflictCount: 0,
    last: '0'
  }

  const coordinator = createSyncCoordinator({
    readStatus: async () => status,
    runExchange: async () => {
      exchangeCount += 1
      return { ...status, pending: 0, last: String(clock.now()) }
    },
    setTimer: clock.setTimer,
    clearTimer: clock.clearTimer,
    now: clock.now
  })

  await coordinator.trigger({ reason: 'startup', manual: false })
  assert.equal(exchangeCount, 0)
  assert.equal(coordinator.getSnapshot().phase, SYNC_PHASES.CONNECTED)
  assert.equal(coordinator.getSnapshot().pendingCount, 3)

  await coordinator.trigger({ reason: 'manual', manual: true })
  assert.equal(exchangeCount, 1)
  assert.equal(coordinator.getSnapshot().pendingCount, 0)
  coordinator.destroy()
})

test('late success cannot reinstate a forgotten device', async () => {
  let finish
  const sync=createSyncCoordinator({
    readStatus:async()=>({peer:'pc',auto:true}),
    runExchange:()=>new Promise(resolve=>{finish=resolve})
  })
  const run=sync.trigger()
  await Promise.resolve()
  sync.applyStatus({peer:'',state:'unpaired'})
  finish({peer:'pc',last:500})
  await run
  assert.equal(sync.getSnapshot().paired,false)
  sync.destroy()
})
test('queued manual request observes failure from its own exchange', async () => {
  let release, n=0
  const sync=createSyncCoordinator({
    readStatus:async()=>({peer:'pc',auto:true}),
    runExchange:async()=>{if(++n===1)return new Promise(resolve=>{release=resolve});throw Error('network')}
  })
  const first=sync.trigger()
  await Promise.resolve()
  const later=sync.trigger({manual:true})
  release({peer:'pc'})
  await first
  await assert.rejects(later,/network/)
  sync.destroy()
})

test('offline edit reconnects on network callback, publishes native progress and polls for desktop changes',async()=>{
  const clock=createFakeClock()
  let online=false
  const reasons=[], reloads=[], progress=[]
  const status={peer:'desktop',auto:true}
  const sync=createSyncCoordinator({
    readStatus:async()=>status,
    runExchange:async reason=>{
      reasons.push(reason)
      if(!online)throw Error('network unavailable')
      sync.progress({transfer:'attachment',transferPercent:43})
      return status
    },
    onSynced:async(_,reason)=>reloads.push(reason),
    setTimer:clock.setTimer,clearTimer:clock.clearTimer,now:clock.now,
    debounceMs:100,pollMs:9000
  })
  sync.subscribe(snapshot=>{if(snapshot.transfer)progress.push(snapshot.transferPercent)})
  sync.notifyLocalChange()
  await clock.advanceBy(101)
  await new Promise(resolve=>setImmediate(resolve))
  assert.equal(sync.getSnapshot().retryPending,true)
  online=true
  sync.notifyNetworkAvailable()
  await new Promise(resolve=>setImmediate(resolve))
  assert.deepEqual(reloads,['network'])
  assert.ok(progress.includes(43))
  assert.equal(sync.getSnapshot().retryPending,false)
  await clock.advanceBy(9001)
  await new Promise(resolve=>setImmediate(resolve))
  assert.deepEqual(reloads,['network','periodic'])
  assert.equal(reasons.length,3)
  sync.destroy()
})

test('pairing and revocation are never sync receipts',()=>{
  const s=deriveSyncSnapshot({peer:'pc',peerOnline:true,pending:0,last:'0',
    history:[{ok:true,at:1765180800000,summary:'完成安全配对'}]})
  assert.equal(s.lastSuccessAt,null)
  assert.doesNotMatch(s.detail,/已同步/)
})

test('S23 数量只接受非负安全整数与 ASCII 十进制数字，不猜测未知值', () => {
  const samples = [0, 7, '023', '0', Number.MAX_SAFE_INTEGER, String(Number.MAX_SAFE_INTEGER),
    false, true, {}, [], [1], null, undefined, NaN, Infinity, '', ' ', ' 0', '5 ', '4.5', '0x20', '2e3',
    '+1', '-1', 3.2, -5, 9007199254740992, '9007199254740992', '１２', Symbol('1'), 1n, '2\n']
  for (const [index, value] of samples.entries()) {
    const expected = index < 6 ? Number(value) : null
    for (const name of ['pending', 'pendingCount']) assert.equal(parsePendingCount({ [name]:value }), expected)
    for (const name of ['conflictCount', 'conflicts']) assert.equal(parseConflictCount({ [name]:value }), expected)
    assert.equal(formatPendingCount(value), expected === null ? '未知' : expected + ' 条')
  }
  assert.equal(parsePendingCount({ get pending() { throw Error('offline') } }), null)
  assert.equal(parseConflictCount({ get conflicts() { throw Error('offline') } }), null)
  assert.equal(parsePendingCount({pending:null,pendingCount:3}),null)
  assert.equal(parseConflictCount({conflictCount:'',conflicts:0}),null)
  assert.equal(formatRetryDelay(5000),'5 秒后重试')
  assert.equal(formatRetryDelay('120000'),'2 分钟后重试')
})

test('pair errors never tell the user to unlink an unrelated library', () => {
  for (const message of ['配对邀请无效（HTTP 403）', '此测试资料库已绑定其他电脑资料库', 'connect timed out']) {
    const issue = classifySyncError(new Error(message), 'pair')
    assert.equal(issue.revoked, false)
    assert.equal(issue.offerLocalUnpair, false)
    assert.doesNotMatch(issue.message, /仅解除|撤销/)
  }
  assert.match(classifySyncError('HTTP 403', 'pair').message, /重新生成/)
  assert.match(classifySyncError('failed to connect after 6000ms', 'pair').message, /监听/)
  assert.equal(classifySyncError('HTTP 403').revoked, true)
})
