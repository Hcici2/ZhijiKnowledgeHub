/**
 * Auto-sync coordinator: debounce, coalescing, single-flight mutex,
 * exponential backoff, draft safety, and live refresh hooks.
 */
import { classifySyncError } from './syncState.js'

export const BACKOFF_STEPS_MS = [5000, 15000, 30000, 60000, 120000]

export function createSyncCoordinator({
  runExchange,
  readStatus,
  hasActiveDraft = () => false,
  isHidden = () => false,
  onStatus = () => {},
  onSynced = () => {},
  onError = () => {},
  debounceMs = 1200,
  pollMs = 30000,
  backoffSteps = BACKOFF_STEPS_MS,
  setTimer = (fn, ms) => setTimeout(fn, ms),
  clearTimer = id => clearTimeout(id)
}) {
  let inFlight = false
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

  function clearTimers() {
    if (debounceTimer != null) { clearTimer(debounceTimer); debounceTimer = null }
    if (retryTimer != null) { clearTimer(retryTimer); retryTimer = null }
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
    if (stopped || haltedByFatal || isHidden()) return
    if (retryTimer != null) { clearTimer(retryTimer); retryTimer = null }
    const delay = backoffSteps[Math.min(failCount - 1, backoffSteps.length - 1)]
    retryTimer = setTimer(() => {
      retryTimer = null
      if (!stopped && !haltedByFatal && !isHidden()) {
        trigger({ reason: 'retry', manual: false })
      }
    }, delay)
  }

  async function execute(reason, manual) {
    if (stopped) return null
    if (!manual && haltedByFatal) return null
    inFlight = true
    try {
      const pre = await readStatus()
      onStatus(pre)
      if (!pre?.peer) {
        failCount = 0
        return pre
      }
      if (!manual && !pre.auto) {
        return pre
      }
      const next = await runExchange(reason)
      failCount = 0
      haltedByFatal = false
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
      onError(info, reason, manual)
      if (info.revoked || info.message.includes('协议')) {
        haltedByFatal = true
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
        void execute(nextReason, nextManual)
      }
    }
  }

  function trigger({ reason = 'auto', manual = false } = {}) {
    if (stopped) return Promise.resolve(null)
    if (manual) haltedByFatal = false
    if (debounceTimer != null) { clearTimer(debounceTimer); debounceTimer = null }
    if (retryTimer != null) { clearTimer(retryTimer); retryTimer = null }
    if (inFlight) {
      queued = true
      queuedManual = queuedManual || manual
      queuedReason = manual ? 'manual' : reason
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
    if (stopped) return
    failCount = 0
    if (retryTimer != null) { clearTimer(retryTimer); retryTimer = null }
    trigger({ reason: 'network', manual: false })
  }

  function notifyForeground() {
    if (stopped) return
    failCount = 0
    if (retryTimer != null) { clearTimer(retryTimer); retryTimer = null }
    trigger({ reason: 'foreground', manual: false })
  }

  async function notifyDraftClosed() {
    if (deferredReload && !hasActiveDraft()) {
      deferredReload = false
      const st = await readStatus()
      await onSynced(st, 'draft_closed')
    }
  }

  function resetBackoff() {
    failCount = 0
    haltedByFatal = false
  }

  function destroy() {
    stopped = true
    clearTimers()
  }

  return {
    trigger,
    notifyLocalChange,
    notifyNetworkAvailable,
    notifyForeground,
    notifyDraftClosed,
    resetBackoff,
    destroy,
    getState: () => ({ inFlight, queued, failCount, haltedByFatal, deferredReload })
  }
}
