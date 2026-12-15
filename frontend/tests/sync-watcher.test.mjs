import test from 'node:test'
import assert from 'node:assert/strict'
import { createSyncWatcher } from '../src/syncWatcher.ts'

function makeStatus(overrides = {}) {
  return {
    protocol: 1,
    enabled: true,
    running: true,
    state: 'connected',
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

function createFakeClock() {
  let nextId = 1
  const timers = new Map()
  return {
    timers,
    setTimer(fn, ms) {
      const id = nextId++
      timers.set(id, { fn, ms })
      return id
    },
    clearTimer(id) {
      timers.delete(id)
    },
    tickAll() {
      for (const { fn } of [...timers.values()]) fn()
    }
  }
}

test('防止重复轮询与并发请求：重复 start 和并发 pollNow 只发送一次请求且仅维护一个定时器', async () => {
  const clock = createFakeClock()
  let fetchCount = 0
  let resolveFetch
  const watcher = createSyncWatcher({
    fetchStatus: () => new Promise(resolve => {
      fetchCount += 1
      resolveFetch = resolve
    }),
    isDraftProtected: () => false,
    onRemoteChangeSafe: () => {},
    setTimer: clock.setTimer,
    clearTimer: clock.clearTimer
  })

  watcher.start()
  watcher.start()
  const concurrent = await watcher.pollNow()
  assert.equal(concurrent, false)
  assert.equal(fetchCount, 1)

  resolveFetch(makeStatus({ data_version: 3 }))
  await new Promise(r => setTimeout(r, 0))
  assert.equal(clock.timers.size, 1)
  assert.equal(watcher.getState().lastDataVersion, 3)

  // Timer tick while idle triggers one poll; second concurrent poll is blocked
  clock.tickAll()
  assert.equal(fetchCount, 2)
  assert.equal(await watcher.pollNow(), false)
  assert.equal(fetchCount, 2)

  watcher.stop()
  assert.equal(clock.timers.size, 0)
})

test('基线版本不误刷新；data_version 递增时自动刷新，编辑草稿期间延迟并在安全时机补刷', async () => {
  const clock = createFakeClock()
  let draftProtected = false
  let version = 1
  const safeRefreshes = []
  const editNotices = []

  const watcher = createSyncWatcher({
    fetchStatus: async () => makeStatus({ data_version: version }),
    isDraftProtected: () => draftProtected,
    onRemoteChangeSafe: async v => { safeRefreshes.push(v) },
    onRemoteChangeWhileEditing: async v => { editNotices.push(v) },
    setTimer: clock.setTimer,
    clearTimer: clock.clearTimer
  })

  watcher.start()
  await new Promise(r => setTimeout(r, 0))
  assert.deepEqual(safeRefreshes, [])
  assert.deepEqual(editNotices, [])

  // Remote change while NOT editing -> immediate safe refresh
  version = 2
  await watcher.pollNow()
  await new Promise(r => setTimeout(r, 0))
  assert.deepEqual(safeRefreshes, [2])
  assert.deepEqual(editNotices, [])

  // Remote change while editing draft -> protected, deferred, notified
  draftProtected = true
  version = 3
  await watcher.pollNow()
  await new Promise(r => setTimeout(r, 0))
  assert.deepEqual(safeRefreshes, [2])
  assert.deepEqual(editNotices, [3])
  assert.equal(watcher.getState().deferredVersion, 3)

  // Flushing while still editing does nothing
  assert.equal(await watcher.flushDeferredRefresh(), false)
  assert.deepEqual(safeRefreshes, [2])

  // Ending edit -> safe flush runs once
  draftProtected = false
  assert.equal(await watcher.flushDeferredRefresh(), true)
  assert.deepEqual(safeRefreshes, [2, 3])
  assert.equal(watcher.getState().deferredVersion, null)

  watcher.stop()
})

test('刷新并发合并：上一次刷新未完成时收到新版本会合并为一次后续刷新', async () => {
  const clock = createFakeClock()
  const started = []
  const resolvers = []
  const watcher = createSyncWatcher({
    fetchStatus: async () => makeStatus({ data_version: 1 }),
    isDraftProtected: () => false,
    onRemoteChangeSafe: v => new Promise(resolve => {
      started.push(v)
      resolvers.push(resolve)
    }),
    setTimer: clock.setTimer,
    clearTimer: clock.clearTimer
  })

  watcher.start()
  await new Promise(r => setTimeout(r, 0))

  watcher.ingestStatus(makeStatus({ data_version: 2 }))
  watcher.ingestStatus(makeStatus({ data_version: 3 }))
  watcher.ingestStatus(makeStatus({ data_version: 4 }))
  assert.deepEqual(started, [2])

  resolvers[0]()
  await new Promise(r => setTimeout(r, 0))
  assert.deepEqual(started, [2, 4])

  resolvers[1]()
  await new Promise(r => setTimeout(r, 0))
  assert.equal(watcher.getState().refreshInFlight, false)
  watcher.stop()
})

test('锁定/退出停止监听并丢弃过期响应；同步关闭时停止定时器并在重开后恢复', async () => {
  const clock = createFakeClock()
  let resolveSlow
  const statuses = []
  const refreshes = []

  const watcher = createSyncWatcher({
    fetchStatus: () => new Promise(resolve => { resolveSlow = resolve }),
    isDraftProtected: () => false,
    onStatus: s => statuses.push(s),
    onRemoteChangeSafe: v => { refreshes.push(v) },
    setTimer: clock.setTimer,
    clearTimer: clock.clearTimer
  })

  // Start then immediately stop while poll is in flight -> stale response MUST be ignored
  watcher.start()
  watcher.stop()
  resolveSlow(makeStatus({ data_version: 9, enabled: true, running: true }))
  await new Promise(r => setTimeout(r, 0))
  assert.equal(clock.timers.size, 0)
  assert.deepEqual(refreshes, [])
  assert.equal(watcher.getState().running, false)

  // Start again with sync disabled -> no background polling timer
  watcher.start()
  resolveSlow(makeStatus({ data_version: 1, enabled: false, running: false, state: 'stopped' }))
  await new Promise(r => setTimeout(r, 0))
  assert.equal(clock.timers.size, 0)
  assert.equal(watcher.getState().polling, false)

  // Re-enable sync via SyncCenter ingestStatus -> polling resumes with single timer
  watcher.ingestStatus(makeStatus({ data_version: 1, enabled: true, running: true, state: 'ready' }))
  assert.equal(clock.timers.size, 1)
  assert.equal(watcher.getState().polling, true)

  // Disable sync via SyncCenter -> timer immediately stops
  watcher.ingestStatus(makeStatus({ data_version: 1, enabled: false, running: false, state: 'stopped' }))
  assert.equal(clock.timers.size, 0)
  assert.equal(watcher.getState().polling, false)

  watcher.stop()
})

test('failed refresh retries the same version',async()=>{
  let count=0
  const watcher=createSyncWatcher({fetchStatus:async()=>makeStatus(),isDraftProtected:()=>false,
    onRemoteChangeSafe:async()=>{ if(++count===1)throw Error('offline') }})
  watcher.start()
  try {
    await new Promise(resolve=>setImmediate(resolve))
    watcher.ingestStatus(makeStatus({data_version:1}))
    await new Promise(resolve=>setImmediate(resolve))
    watcher.ingestStatus(makeStatus({data_version:1}))
    await new Promise(resolve=>setImmediate(resolve))
    assert.equal(count,2)
  }finally{watcher.stop()}
})
