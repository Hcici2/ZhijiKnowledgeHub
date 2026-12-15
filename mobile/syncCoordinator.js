/**
 * Auto-sync coordinator: debounce, coalescing, single-flight mutex,
 * exponential backoff, draft safety, live refresh hooks, and subscribable state snapshots.
 */
import { classifySyncError, deriveSyncSnapshot } from './syncState.js'

export const BACKOFF_STEPS_MS = [5000, 15000, 30000, 60000, 120000]

export function createSyncCoordinator({
  runExchange,
  readStatus,
  hasActiveDraft = () => false,
  isHidden = () => false,
  onStatus = () => {},
  onSnapshot = () => {},
  onSynced = () => {},
  onError = () => {},
  debounceMs = 1200,
  pollMs = 30000,
  backoffSteps = BACKOFF_STEPS_MS,
  setTimer = (fn, ms) => setTimeout(fn, ms),
  clearTimer = id => clearTimeout(id),
  now = () => Date.now()
}) {
  let inFlight = false
  let epoch = 0
  let waiters = []
  function invalidate() {
    epoch++
    clearTimers()
    queued = queuedManual = false
    for (const waiter of waiters.splice(0)) waiter.resolve(null)
  }
  let queued = false
  let queuedManual = false
  let queuedReason = 'auto'
  let debounceTimer = null
  let retryTimer = null
  let pollTimer = null
  let failCount = 0
  let stopped = false
  let haltedByFatal = false
  let deferredReload = false
  let lastRawStatus = null
  let lastError = null
  let retryDelayMs = null
  let nextRetryAt = null
  const listeners = new Set()

  function buildSnapshot() {
    return deriveSyncSnapshot(lastRawStatus, {
      inFlight,
      queued,
      failCount,
      haltedByFatal,
      deferredReload,
      retryPending: retryTimer != null,
      retryDelayMs,
      nextRetryAt,
      lastError
    })
  }

  let currentSnapshot = buildSnapshot()

  function emitSnapshot() {
    currentSnapshot = buildSnapshot()
    try { onSnapshot(currentSnapshot) } catch {}
    for (const listener of Array.from(listeners)) {
      try { listener(currentSnapshot) } catch {}
    }
    return currentSnapshot
  }

  function clearRetryTimer() {
    if (retryTimer != null) {
      clearTimer(retryTimer)
      retryTimer = null
    }
    retryDelayMs = null
    nextRetryAt = null
  }

  function clearTimers() {
    if (debounceTimer != null) { clearTimer(debounceTimer); debounceTimer = null }
    clearRetryTimer()
    if (pollTimer != null) { clearTimer(pollTimer); pollTimer = null }
  }

  function schedulePoll() {
    if (stopped || haltedByFatal || isHidden()) return
    if (pollTimer != null) { clearTimer(pollTimer); pollTimer = null }
    pollTimer = setTimer(() => {
      pollTimer = null
      if (!stopped && !haltedByFatal && !isHidden()) {
        trigger({ reason: 'periodic', manual: false })
      }
    }, pollMs)
  }

  function scheduleRetry() {
    if (stopped || haltedByFatal || isHidden()) {
      clearRetryTimer()
      return
    }
    clearRetryTimer()
    const delay = backoffSteps[Math.min(Math.max(0, failCount - 1), backoffSteps.length - 1)]
    retryDelayMs = delay
    nextRetryAt = now() + delay
    retryTimer = setTimer(() => {
      retryTimer = null
      retryDelayMs = null
      nextRetryAt = null
      if (!stopped && !haltedByFatal && !isHidden()) {
        trigger({ reason: 'retry', manual: false })
      } else {
        emitSnapshot()
      }
    }, delay)
  }

  function applyStatus(status, { clearError = false } = {}) {
    const wasPaired = Boolean(String(lastRawStatus?.peer || '').trim())
    const nowPaired = Boolean(String(status?.peer || '').trim()) && status?.state !== 'unpaired'
    if (!nowPaired || (wasPaired && lastRawStatus.peer !== status?.peer)) invalidate()
    lastRawStatus = status && typeof status === 'object' ? status : null
    if (!nowPaired) {
      clearTimers()
      failCount = 0
      haltedByFatal = false
      lastError = null
      deferredReload = false
    } else if ((!wasPaired && nowPaired) || clearError) {
      clearRetryTimer()
      failCount = 0
      haltedByFatal = false
      lastError = null
    }
    onStatus(lastRawStatus)
    return emitSnapshot()
  }

  async function refreshStatus() {
    if (stopped) return currentSnapshot
    const token = epoch
    try {
      const st = await readStatus()
      if (token !== epoch || stopped) return currentSnapshot
      return applyStatus(st)
    } catch (err) {
      if (stopped || token !== epoch) return currentSnapshot
      const info = classifySyncError(err)
      lastError = info
      if (info.fatal) {
        haltedByFatal = true
        clearRetryTimer()
        if (pollTimer != null) { clearTimer(pollTimer); pollTimer = null }
      }
      onError(info, 'status', false)
      return emitSnapshot()
    }
  }

  async function execute(reason, manual) {
    if (stopped) return null
    if (!manual && haltedByFatal) return null
    const token = epoch
    inFlight = true
    clearRetryTimer()
    if (manual) lastError = null
    emitSnapshot()
    try {
      const pre = await readStatus()
      if (token !== epoch || stopped) return null
      lastRawStatus = pre
      onStatus(pre)
      if (!pre?.peer || pre?.state === 'unpaired') {
        clearTimers()
        failCount = 0
        haltedByFatal = false
        lastError = null
        deferredReload = false
        return pre
      }
      if (!manual && !pre.auto) {
        return pre
      }
      const next = await runExchange(reason)
      if (token !== epoch || stopped) return null
      failCount = 0
      haltedByFatal = false
      lastError = null
      clearRetryTimer()
      lastRawStatus = next
      onStatus(next)
      if (hasActiveDraft()) {
        deferredReload = true
      } else {
        deferredReload = false
        await onSynced(next, reason)
      }
      schedulePoll()
      return next
    } catch (err) {
      const info = classifySyncError(err)
      if (token !== epoch || stopped) return null
      lastError = info
      onError(info, reason, manual)
      if (info.fatal || info.revoked || info.message.includes('协议')) {
        haltedByFatal = true
        clearRetryTimer()
        if (pollTimer != null) { clearTimer(pollTimer); pollTimer = null }
      } else if (!manual || !haltedByFatal) {
        failCount += 1
        scheduleRetry()
      }
      if (manual) throw err
      return null
    } finally {
      inFlight = false
      if (queued && !stopped) {
        const nextManual = queuedManual
        const nextReason = queuedReason
        queued = false
        queuedManual = false
        queuedReason = 'auto'
        emitSnapshot()
        const batch = waiters.splice(0)
        execute(nextReason, nextManual).then(
          value => batch.forEach(w => w.resolve(value)),
          error => batch.forEach(w => w.reject(error))
        )
      } else {
        emitSnapshot()
      }
    }
  }

  function trigger({ reason = 'auto', manual = false } = {}) {
    if (stopped) return Promise.resolve(null)
    if (manual) haltedByFatal = false
    if (debounceTimer != null) { clearTimer(debounceTimer); debounceTimer = null }
    clearRetryTimer()
    if (inFlight) {
      queued = true
      queuedManual = queuedManual || manual
      queuedReason = queuedManual ? 'manual' : reason
      emitSnapshot()
      if (manual) return new Promise((resolve,reject) => waiters.push({resolve,reject}))
      return Promise.resolve(null)
    }
    return execute(reason, manual)
  }

  function notifyLocalChange(reason = 'local_edit') {
    if (stopped || haltedByFatal) return
    failCount = 0
    if (debounceTimer != null) clearTimer(debounceTimer)
    debounceTimer = setTimer(() => {
      debounceTimer = null
      trigger({ reason, manual: false })
    }, debounceMs)
  }

  function notifyNetworkAvailable() {
    if (stopped || haltedByFatal) return
    failCount = 0
    clearRetryTimer()
    trigger({ reason: 'network', manual: false })
  }

  function notifyForeground() {
    if (stopped || haltedByFatal) return
    failCount = 0
    clearRetryTimer()
    trigger({ reason: 'foreground', manual: false })
  }

  async function notifyDraftClosed() {
    if (deferredReload && !hasActiveDraft()) {
      const token = epoch
      try {
        const st = await readStatus()
        if (token !== epoch || stopped || hasActiveDraft()) return currentSnapshot
        lastRawStatus = st
        onStatus(st)
        await onSynced(st, 'draft_closed')
        if (token === epoch && !stopped) deferredReload = false
      } catch (err) {
        if (token !== epoch || stopped) return currentSnapshot
        lastError = classifySyncError(err)
        onError(lastError, 'draft_closed', false)
        if (lastRawStatus?.auto) scheduleRetry()
      }
      emitSnapshot()
    }
  }

  function resetBackoff() {
    clearRetryTimer()
    failCount = 0
    haltedByFatal = false
    lastError = null
    emitSnapshot()
  }

  function subscribe(listener, { immediate = true } = {}) {
    if (typeof listener !== 'function') return () => {}
    listeners.add(listener)
    if (immediate) {
      try { listener(currentSnapshot) } catch {}
    }
    return () => { listeners.delete(listener) }
  }

  function destroy() {
    stopped = true
    invalidate()
    clearTimers()
    listeners.clear()
  }

  return {
    trigger,
    notifyLocalChange,
    notifyNetworkAvailable,
    notifyForeground,
    notifyDraftClosed,
    resetBackoff,
    refreshStatus,
    applyStatus,
    progress({transfer, transferPercent}) {
      if (stopped || !inFlight || !lastRawStatus?.peer) return
      lastRawStatus = {...lastRawStatus, transfer, transferPercent}
      emitSnapshot()
    },
    subscribe,
    getSnapshot: () => currentSnapshot,
    destroy,
    getState: () => ({
      inFlight,
      queued,
      failCount,
      haltedByFatal,
      deferredReload,
      phase: currentSnapshot.phase,
      retryPending: retryTimer != null,
      retryDelayMs,
      nextRetryAt
    })
  }
}
