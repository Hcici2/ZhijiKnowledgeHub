import type { SyncStatus } from './sync.ts'

export interface SyncWatcherOptions {
  fetchStatus: () => Promise<SyncStatus>
  isDraftProtected: () => boolean
  onRemoteChangeSafe: (version: number, status: SyncStatus) => Promise<void> | void
  onRemoteChangeWhileEditing?: (version: number, status: SyncStatus) => Promise<void> | void
  onStatus?: (status: SyncStatus | null) => void
  onError?: (error: unknown) => void
  intervalMs?: number
  setTimer?: (fn: () => void, ms: number) => unknown
  clearTimer?: (handle: unknown) => void
}

export interface SyncWatcherState {
  running: boolean
  polling: boolean
  pollInFlight: boolean
  refreshInFlight: boolean
  lastDataVersion: number | null
  deferredVersion: number | null
  status: SyncStatus | null
}

export interface SyncWatcher {
  start: (catchUp?: boolean) => void
  stop: () => void
  pollNow: () => Promise<boolean>
  ingestStatus: (status: SyncStatus) => void
  flushDeferredRefresh: () => Promise<boolean>
  getState: () => SyncWatcherState
}

export function createSyncWatcher(options: SyncWatcherOptions): SyncWatcher {
  const intervalMs = options.intervalMs ?? 4000
  const scheduleInterval = options.setTimer ?? ((fn, ms) => setInterval(fn, ms))
  const cancelInterval = options.clearTimer ?? (handle => clearInterval(handle as ReturnType<typeof setInterval>))

  let running = false
  let sessionGen = 0
  let timerHandle: unknown = null
  let timerDelay = 0
  let probeFailures = 0
  let statusEpoch = 0
  let pollInFlight = false
  let refreshInFlight = false
  let refreshQueuedVersion: number | null = null
  let refreshQueuedStatus: SyncStatus | null = null
  let lastDataVersion: number | null = null
  let deferredVersion: number | null = null
  let lastStatus: SyncStatus | null = null

  function stopTimer() {
    if (timerHandle !== null) {
      cancelInterval(timerHandle)
      timerHandle = null
    }
  }

  function ensureTimer(delay = intervalMs) {
    if (!running || (timerHandle !== null && timerDelay === delay)) return
    stopTimer()
    timerDelay = delay
    const generation = sessionGen
    timerHandle = scheduleInterval(() => {
      if (running && generation === sessionGen) void pollNow()
    }, delay)
  }

  function needsProbe(status: SyncStatus | null) {
    return !status || (status.enabled && (status.running || status.auto_reconnect))
  }

  async function runSafeRefresh(version: number, status: SyncStatus, gen: number): Promise<void> {
    if (!running || gen !== sessionGen) return
    if (refreshInFlight) {
      refreshQueuedVersion = version
      refreshQueuedStatus = status
      return
    }
    refreshInFlight = true
    try {
      await options.onRemoteChangeSafe(version, status)
    } catch (error) {
      if (gen === sessionGen) {
        deferredVersion = Math.max(version, deferredVersion ?? 0)
        options.onError?.(error)
      }
    } finally {
      if (gen === sessionGen) {
        refreshInFlight = false
        if (running && refreshQueuedVersion !== null && refreshQueuedStatus !== null) {
          const nextVer = refreshQueuedVersion
          const nextStatus = refreshQueuedStatus
          refreshQueuedVersion = null
          refreshQueuedStatus = null
          if (options.isDraftProtected()) {
            deferredVersion = nextVer
            void Promise.resolve(options.onRemoteChangeWhileEditing?.(nextVer, nextStatus)).catch(error => {
              if (gen === sessionGen) options.onError?.(error)
            })
          } else {
            // A queued newer snapshot supersedes a failed older refresh.
            deferredVersion = null
            void runSafeRefresh(nextVer, nextStatus, gen)
          }
        }
      }
    }
  }

  function handleDataVersionChange(version: number, status: SyncStatus, gen: number) {
    if (!running || gen !== sessionGen) return
    if (options.isDraftProtected()) {
      deferredVersion = version
      void Promise.resolve(options.onRemoteChangeWhileEditing?.(version, status)).catch(error => {
        if (gen === sessionGen) options.onError?.(error)
      })
      return
    }
    deferredVersion = null
    void runSafeRefresh(version, status, gen)
  }

  function ingestStatus(status: SyncStatus) {
    if (!running) return
    const gen = sessionGen
    statusEpoch++
    const missedBaseline = lastStatus === null && probeFailures > 0
    probeFailures = 0
    lastStatus = status
    options.onStatus?.(status)

    if (needsProbe(status)) {
      ensureTimer()
    } else {
      stopTimer()
    }

    if (lastDataVersion === null) {
      lastDataVersion = status.data_version
      // Data may have changed while the very first status request was offline.
      if (missedBaseline && status.enabled && status.data_version > 0) {
        handleDataVersionChange(status.data_version, status, gen)
      }
      return
    }

    if (deferredVersion !== null && !refreshInFlight && !options.isDraftProtected() && status.data_version === lastDataVersion) {
      void flushDeferredRefresh()
    }
    if (status.data_version > lastDataVersion) {
      deferredVersion = null
      lastDataVersion = status.data_version
      handleDataVersionChange(status.data_version, status, gen)
    }
  }

  async function pollNow(): Promise<boolean> {
    if (!running || pollInFlight) return false
    const gen = sessionGen
    const epoch = statusEpoch
    pollInFlight = true
    try {
      const status = await options.fetchStatus()
      if (!running || gen !== sessionGen || epoch !== statusEpoch) return false
      ingestStatus(status)
      return true
    } catch (error) {
      if (running && gen === sessionGen && epoch === statusEpoch) {
        if (needsProbe(lastStatus)) {
          ensureTimer(Math.min(intervalMs * 2 ** probeFailures, 60_000))
          probeFailures = Math.min(probeFailures + 1, 16)
        }
        options.onError?.(error)
      }
      return false
    } finally {
      if (gen === sessionGen) {
        pollInFlight = false
      }
    }
  }

  async function flushDeferredRefresh(): Promise<boolean> {
    if (!running || deferredVersion === null || !lastStatus) return false
    if (options.isDraftProtected()) return false
    const gen = sessionGen
    const version = deferredVersion
    const status = lastStatus
    deferredVersion = null
    await runSafeRefresh(version, status, gen)
    return true
  }

  function start(catchUp = false) {
    if (running) return
    running = true
    sessionGen += 1
    stopTimer()
    probeFailures = catchUp ? 1 : 0
    pollInFlight = false
    refreshInFlight = false
    refreshQueuedVersion = null
    refreshQueuedStatus = null
    lastDataVersion = null
    deferredVersion = null
    lastStatus = null
    void pollNow()
  }

  function stop() {
    running = false
    sessionGen += 1
    stopTimer()
    probeFailures = 0
    pollInFlight = false
    refreshInFlight = false
    refreshQueuedVersion = null
    refreshQueuedStatus = null
    lastDataVersion = null
    deferredVersion = null
    lastStatus = null
    options.onStatus?.(null)
  }

  function getState(): SyncWatcherState {
    return {
      running,
      polling: timerHandle !== null,
      pollInFlight,
      refreshInFlight,
      lastDataVersion,
      deferredVersion,
      status: lastStatus
    }
  }

  return {
    start,
    stop,
    pollNow,
    ingestStatus,
    flushDeferredRefresh,
    getState
  }
}
