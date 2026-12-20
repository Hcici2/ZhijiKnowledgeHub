<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import AppIcon from './AppIcon.vue'
import SyncPairingCard from './SyncPairingCard.vue'
import SyncConflictPanel from './SyncConflictPanel.vue'
import type { Requester } from '../timer'
import {
  describeSyncState,
  directionLabel,
  formatSyncTime,
  syncRequest,
  type SyncPairInfo,
  type SyncSettingsPatch,
  type SyncStatus
} from '../sync'

const props = withDefaults(
  defineProps<{
    request: Requester
    active: boolean
    integrated?: boolean
    syncLabAvailable?: boolean
    sharedStatus?: SyncStatus | null
    managedPolling?: boolean
  }>(),
  {
    integrated: true,
    syncLabAvailable: false,
    sharedStatus: null,
    managedPolling: false
  }
)

const emit = defineEmits<{
  'data-changed': []
  'status-updated': [status: SyncStatus]
  'request-status': []
  'open-legacy': []
}>()

const status = ref<SyncStatus | null>(props.sharedStatus ?? null)
const pairInfo = ref<SyncPairInfo | null>(null)
const conflictsOpen = ref(false)
const loading = ref(false)
const syncNowBusy = ref(false)
const pairingBusy = ref(false)
const settingsBusy = ref(false)
const revokingId = ref('')
const confirmRevokeId = ref('')
const notice = ref('')
const error = ref('')

let pollTimer: ReturnType<typeof setInterval> | undefined
let lastDataVersion: number | null = null
let disposed = false

const statePresentation = computed(() => describeSyncState(status.value))
const recentCount = computed(() => status.value?.devices.filter(device => device.online).length ?? 0)
const lastSyncLabel = computed(() => status.value ? formatSyncTime(status.value.last_sync_at) : '—')

function applyStatus(next: SyncStatus, fromParent = false) {
  const pair = pairInfo.value
  if (pair && (!next.running || next.active_address !== pair.address ||
      next.active_port !== pair.port || !next.invite_expires_at)) {
    pairInfo.value = null
    notice.value = '之前的配对码已失效。如需连接新设备，请重新生成。'
  }
  const previousVersion = lastDataVersion
  status.value = next
  lastDataVersion = next.data_version
  if (!fromParent) {
    emit('status-updated', next)
  }
  if (!props.managedPolling && previousVersion !== null && next.data_version > previousVersion) {
    emit('data-changed')
  }
}

async function fetchStatus(silent = false) {
  if (!props.integrated) return
  if (!silent) {
    loading.value = true
    error.value = ''
  }
  try {
    const next = await syncRequest<SyncStatus>(props.request, '/status')
    if (disposed) return
    applyStatus(next)
  } catch (err) {
    if (!disposed && !silent) {
      error.value = err instanceof Error ? err.message : '无法读取局域网同步状态。'
    }
  } finally {
    if (!disposed && !silent) loading.value = false
  }
}

async function patchSettings(patch: SyncSettingsPatch, successMessage: string) {
  if (settingsBusy.value) return
  settingsBusy.value = true
  error.value = ''
  notice.value = ''
  try {
    const next = await syncRequest<SyncStatus>(props.request, '/settings', 'PUT', patch)
    if (disposed) return
    applyStatus(next)
    notice.value = next.enabled && !next.running ? '' : successMessage
  } catch (err) {
    error.value = err instanceof Error ? err.message : '保存同步设置失败，请稍后重试。'
  } finally {
    settingsBusy.value = false
  }
}

async function triggerSyncNow() {
  if (syncNowBusy.value) return
  syncNowBusy.value = true
  error.value = ''
  notice.value = ''
  try {
    const next = await syncRequest<SyncStatus>(props.request, '/check', 'POST')
    if (disposed) return
    applyStatus(next)
    if (next.enabled && !next.running) return
    notice.value = next.conflict_count > 0
      ? `已完成同步检查，发现 ${next.conflict_count} 条待处理冲突。`
      : next.running
        ? '已完成本机变更检查，同步服务状态已刷新。'
        : '局域网同步未开启。开启后可检查本机变更并与手机同步。'
  } catch (err) {
    error.value = err instanceof Error ? err.message : '立即同步检查失败，请稍后重试。'
  } finally {
    syncNowBusy.value = false
  }
}

async function startPairing() {
  if (pairingBusy.value) return
  pairingBusy.value = true
  error.value = ''
  notice.value = ''
  try {
    const nextPair = await syncRequest<SyncPairInfo>(props.request, '/pair/start', 'POST')
    if (disposed) return
    pairInfo.value = nextPair
    await fetchStatus(true)
    if (pairInfo.value) notice.value = '已生成新的 3 分钟一次性配对二维码与配对串。'
  } catch (err) {
    error.value = err instanceof Error ? err.message : '生成配对码失败，请检查局域网连接。'
  } finally {
    pairingBusy.value = false
  }
}

async function revokeDevice(deviceId: string, deviceName: string) {
  if (revokingId.value) return
  revokingId.value = deviceId
  error.value = ''
  notice.value = ''
  try {
    const next = await syncRequest<SyncStatus>(
      props.request,
      `/devices/${encodeURIComponent(deviceId)}/revoke`,
      'POST'
    )
    if (disposed) return
    applyStatus(next)
    confirmRevokeId.value = ''
    notice.value = `已撤销「${deviceName}」的同步授权，本机资料完整保留。`
  } catch (err) {
    error.value = err instanceof Error ? err.message : '撤销设备授权失败，请重试。'
  } finally {
    revokingId.value = ''
  }
}

function handleConflictResolved(next: SyncStatus) {
  applyStatus(next)
  notice.value = next.conflict_count > 0
    ? `冲突已裁决，剩余 ${next.conflict_count} 条待处理。`
    : '全部冲突已处理完成。'
}

function startPolling() {
  stopPolling()
  if (props.managedPolling || !props.integrated || !props.active) return
  pollTimer = setInterval(() => {
    if (props.active && !settingsBusy.value && !syncNowBusy.value) {
      void fetchStatus(true)
    }
  }, 5000)
}

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = undefined
  }
}

watch(
  () => props.sharedStatus,
  next => {
    if (next) applyStatus(next, true)
    else if (props.managedPolling) status.value = null
  },
  { immediate: true }
)

watch(
  () => props.active,
  isActive => {
    if (isActive) {
      if (props.managedPolling) {
        emit('request-status')
      } else {
        void fetchStatus(false)
        startPolling()
      }
    } else {
      stopPolling()
    }
  }
)

onMounted(() => {
  if (props.active) {
    if (props.managedPolling) {
      emit('request-status')
    } else {
      void fetchStatus(false)
      startPolling()
    }
  }
})

onBeforeUnmount(() => {
  disposed = true
  stopPolling()
})
</script>

<template>
  <section class="settings-section sync-center" aria-labelledby="settings-sync-heading">
    <div class="sync-page-head">
      <div>
        <h2 id="settings-sync-heading">设备与同步</h2>
        <p class="sync-subtitle">在同一 Wi-Fi 局域网内安全同步本机与手机端知己数据，不经过任何云端服务器。</p>
      </div>
      <span class="sync-status-pill" :class="'tone-' + statePresentation.tone">
        <span class="sync-dot" aria-hidden="true" />
        {{ statePresentation.badge }}
      </span>
    </div>

    <template v-if="!integrated">
      <div class="sync-card">
        <p class="sync-muted">当前实例尚未启用集成同步运行服务。</p>
        <div v-if="syncLabAvailable" class="sync-action-row">
          <button type="button" class="sync-secondary-btn" @click="emit('open-legacy')">
            打开独立同步中心
          </button>
        </div>
      </div>
    </template>

    <template v-else>
      <!-- 同步状态概览 -->
      <div class="sync-card sync-overview-card">
        <div class="sync-overview-summary">
          <p class="sync-state-text">{{ statePresentation.summary }}</p>
          <p v-if="status?.transfer" class="sync-transfer-text" role="status">
            当前传输：{{ status.transfer }}
          </p>
        </div>

        <dl class="sync-metrics">
          <div class="sync-metric-box">
            <dt>最近成功同步</dt>
            <dd>{{ lastSyncLabel }}</dd>
          </div>
          <div class="sync-metric-box">
            <dt>近期访问 / 已配对</dt>
            <dd>
              {{ status ? `${recentCount} / ${status.devices.length} 台` : '—' }}
            </dd>
          </div>
          <div class="sync-metric-box">
            <dt>待同步 / 冲突</dt>
            <dd>
              {{ status ? `${status.pending_count ?? '—'} 待转换 · ${status.conflict_count} 冲突` : '—' }}
            </dd>
          </div>
        </dl>

        <div class="sync-action-row">
          <button
            type="button"
            class="sync-primary-btn"
            :disabled="syncNowBusy || loading"
            @click="triggerSyncNow"
          >
            <AppIcon name="sync" :size="15" />
            {{ syncNowBusy ? '正在检查…' : status?.enabled && !status.running ? '重新连接' : '检查本机变更' }}
          </button>

          <button
            type="button"
            class="sync-secondary-btn"
            :disabled="pairingBusy"
            @click="startPairing"
          >
            <AppIcon name="qrcode" :size="15" />
            {{ pairingBusy ? '正在生成配对码…' : pairInfo ? '刷新配对二维码' : '配对新设备' }}
          </button>

          <button
            type="button"
            class="sync-secondary-btn"
            :class="{ 'has-conflicts': (status?.conflict_count ?? 0) > 0 }"
            @click="conflictsOpen = !conflictsOpen"
          >
            <AppIcon name="alert" :size="15" />
            冲突记录
            <span v-if="(status?.conflict_count ?? 0) > 0" class="sync-inline-badge">
              {{ status?.conflict_count }}
            </span>
          </button>

          <button
            v-if="status"
            type="button"
            class="sync-ghost-btn"
            :disabled="settingsBusy"
            @click="patchSettings({ enabled: !status.enabled }, status.enabled ? '已关闭局域网同步服务。' : '已开启局域网同步服务。')"
          >
            {{ status.enabled ? '关闭同步服务' : '开启同步服务' }}
          </button>
        </div>

        <p v-if="notice" class="sync-notice-text" role="status">{{ notice }}</p>
        <p v-if="error" class="sync-error-text" role="alert">{{ error }}</p>
      </div>

      <!-- 设备配对二维码与手动配对串 -->
      <SyncPairingCard
        v-if="pairInfo"
        :pair-info="pairInfo"
        :busy="pairingBusy"
        @refresh="startPairing"
        @close="pairInfo = null"
      />

      <!-- 冲突记录入口面板 -->
      <SyncConflictPanel
        :request="request"
        :open="conflictsOpen"
        :conflict-count="status?.conflict_count ?? 0"
        @resolved="handleConflictResolved"
        @close="conflictsOpen = false"
      />

      <!-- 自动同步设置 -->
      <div class="sync-card" aria-labelledby="sync-settings-heading">
        <div class="sync-section-head">
          <h3 id="sync-settings-heading">自动同步设置</h3>
          <span v-if="status?.active_address && status?.active_port" class="sync-endpoint-chip">
            {{ status.active_address }}:{{ status.active_port }}
          </span>
        </div>

        <div class="sync-toggle-list">
          <label class="sync-toggle-row">
            <span class="sync-toggle-copy">
              <strong>启用局域网同步服务</strong>
              <small>随知己桌面端启动本地 HTTPS 局域网同步服务，允许已授权手机连接。</small>
            </span>
            <input
              type="checkbox"
              :checked="status?.enabled ?? false"
              :disabled="!status || settingsBusy"
              @change="patchSettings({ enabled: ($event.target as HTMLInputElement).checked }, ($event.target as HTMLInputElement).checked ? '已启用局域网同步服务。' : '已关闭局域网同步服务。')"
            />
          </label>

          <label class="sync-toggle-row">
            <span class="sync-toggle-copy">
              <strong>自动同步变更（本机偏好）</strong>
              <small>此开关仅保存偏好。当前由手机发起同步，请在手机的「设备与同步」中开启自动同步。</small>
            </span>
            <input
              type="checkbox"
              :checked="status?.auto_sync ?? true"
              :disabled="!status || settingsBusy"
              @change="patchSettings({ auto_sync: ($event.target as HTMLInputElement).checked }, '已更新自动同步设置。')"
            />
          </label>

          <label class="sync-toggle-row">
            <span class="sync-toggle-copy">
              <strong>局域网 IP 变化自动重连</strong>
              <small>自动模式下仅在私网地址唯一时重新监听。指定地址后只等待原地址恢复。</small>
            </span>
            <input
              type="checkbox"
              :checked="status?.auto_reconnect ?? true"
              :disabled="!status || settingsBusy"
              @change="patchSettings({ auto_reconnect: ($event.target as HTMLInputElement).checked }, '已更新自动重连设置。')"
            />
          </label>

          <label class="sync-toggle-row">
            <span class="sync-toggle-copy">
              <strong>仅 Wi-Fi 同步附件（本机偏好）</strong>
              <small>此开关仅保存偏好。附件的实际传输限制由手机端的 Wi-Fi 设置决定。</small>
            </span>
            <input
              type="checkbox"
              :checked="status?.wifi_only_attachments ?? true"
              :disabled="!status || settingsBusy"
              @change="patchSettings({ wifi_only_attachments: ($event.target as HTMLInputElement).checked }, '已更新附件传输策略。')"
            />
          </label>

          <label class="sync-select-row">
            <span class="sync-toggle-copy">
              <strong>监听网卡地址</strong>
              <small>多网卡或虚拟机环境下可手动指定本机私网 IP。</small>
            </span>
            <select
              class="sync-select"
              aria-label="监听网卡地址"
              :value="status?.bind_address ?? 'auto'"
              :disabled="!status || settingsBusy"
              @change="patchSettings({ bind_address: ($event.target as HTMLSelectElement).value }, '已更新监听地址。')"
            >
              <option value="auto">自动选择私网地址</option>
              <option
                v-if="status?.bind_address && status.bind_address !== 'auto' && !status.available_addresses.includes(status.bind_address)"
                :value="status.bind_address"
              >{{ status.bind_address }}{{ status.active_address ? '' : '（离线）' }}</option>
              <option
                v-for="addr in status?.available_addresses ?? []"
                :key="addr"
                :value="addr"
              >
                {{ addr }}
              </option>
            </select>
          </label>
        </div>
      </div>

      <!-- 配对授权、访问和成功回执分别展示 -->
      <div class="sync-card" aria-labelledby="sync-devices-heading">
        <div class="sync-section-head">
          <h3 id="sync-devices-heading">已配对设备</h3>
          <span class="sync-muted">
            {{ status ? `共 ${status.devices.length} 台授权设备` : '' }}
          </span>
        </div>

        <div v-if="!status || !status.devices.length" class="sync-empty-box">
          暂无已配对手机。点击上方「配对新设备」生成二维码或手动配对串即可绑定。
        </div>

        <ul v-else class="sync-device-list">
          <li v-for="device in status.devices" :key="device.id" class="sync-device-row">
            <div class="sync-device-info">
              <div class="sync-device-name-line">
                <AppIcon name="device" :size="16" />
                <strong>{{ device.name }}</strong>
                <span class="sync-device-state" :class="device.online ? 'online' : 'offline'">
                  {{ device.online ? '近期访问' : '已配对' }}
                </span>
                <span class="sync-device-meta">设备标识 {{ device.id.slice(0, 8) }}</span>
              </div>
              <p class="sync-device-meta">
                最近访问 {{ device.last_seen ? formatSyncTime(device.last_seen) : '暂无记录' }}
              </p>
              <p class="sync-device-meta">
                最近成功同步 {{ formatSyncTime(device.last_sync_at) }}
              </p>
            </div>

            <div class="sync-device-actions">
              <template v-if="confirmRevokeId === device.id">
                <span class="sync-revoke-prompt">确认撤销？</span>
                <button
                  type="button"
                  class="sync-danger-btn"
                  :disabled="revokingId === device.id"
                  @click="revokeDevice(device.id, device.name)"
                >
                  {{ revokingId === device.id ? '撤销中…' : '确认撤销' }}
                </button>
                <button
                  type="button"
                  class="sync-secondary-btn"
                  :disabled="revokingId === device.id"
                  @click="confirmRevokeId = ''"
                >
                  取消
                </button>
              </template>
              <button
                v-else
                type="button"
                class="sync-danger-outline-btn"
                :disabled="Boolean(revokingId)"
                @click="confirmRevokeId = device.id"
              >
                撤销授权
              </button>
            </div>
          </li>
        </ul>
      </div>

      <!-- 最近同步活动 -->
      <details v-if="status?.history.length" class="sync-card sync-history-card">
        <summary class="sync-history-summary">
          最近同步记录（{{ status.history.length }}）
        </summary>
        <ul class="sync-history-list">
          <li v-for="item in status.history" :key="item.id" class="sync-history-row">
            <span class="sync-history-tag" :class="{ failed: !item.ok }">
              {{ directionLabel(item.direction) }}
            </span>
            <span class="sync-history-text">{{ item.summary || '已完成同步操作' }}</span>
            <span class="sync-history-time">{{ formatSyncTime(item.at) }}</span>
          </li>
        </ul>
      </details>
    </template>
  </section>
</template>

<style scoped>
.sync-center {
  display: grid;
  gap: 14px;
}
.sync-page-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.sync-page-head > div {
  flex: 1 1 260px;
  min-width: 0;
}
.sync-page-head h2 {
  margin: 0 0 4px;
  font-size: 17px;
  font-weight: 600;
  color: var(--zh-ink);
}
.sync-subtitle,
.sync-muted {
  color: var(--zh-muted);
  font-size: var(--zh-ui);
  line-height: 1.55;
}
.sync-status-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 11px;
  border-radius: 999px;
  font-size: var(--zh-meta);
  font-weight: 600;
  white-space: nowrap;
}
.sync-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: currentColor;
}
.tone-neutral {
  background: var(--zh-sidebar);
  color: var(--zh-muted);
}
.tone-active {
  background: var(--zh-selected);
  color: var(--zh-accent);
}
.tone-warn {
  background: #f6ebe1;
  color: #8c5220;
}
.tone-danger {
  background: #f8e7e4;
  color: var(--zh-danger);
}
.sync-card {
  background: var(--zh-panel);
  border: 1px solid var(--zh-border);
  border-radius: var(--zh-radius-md);
  padding: 16px;
  display: grid;
  gap: 14px;
}
.sync-overview-card {
  background: linear-gradient(180deg, #f8faf8 0%, var(--zh-panel) 100%);
}
.sync-overview-summary {
  display: grid;
  gap: 4px;
}
.sync-state-text {
  color: var(--zh-ink);
  font-size: 14px;
  line-height: 1.6;
}
.sync-transfer-text {
  color: var(--zh-accent);
  font-size: var(--zh-ui);
}
.sync-metrics {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
  margin: 0;
}
.sync-metric-box {
  padding: 10px 12px;
  border-radius: var(--zh-radius-sm);
  background: var(--zh-field);
  border: 1px solid var(--zh-border);
  min-width: 0;
}
.sync-metric-box dt {
  font-size: var(--zh-meta);
  color: var(--zh-muted);
  margin-bottom: 4px;
}
.sync-metric-box dd {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--zh-ink);
  font-variant-numeric: tabular-nums;
  word-break: break-word;
}
.sync-action-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.sync-primary-btn,
.sync-secondary-btn,
.sync-ghost-btn,
.sync-danger-btn,
.sync-danger-outline-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: var(--zh-control-height);
  padding: 0 12px;
  border-radius: var(--zh-radius-sm);
  font-size: var(--zh-ui);
  white-space: nowrap;
  flex-shrink: 0;
  cursor: pointer;
}
.sync-primary-btn {
  border: 1px solid var(--zh-accent);
  background: var(--zh-accent);
  color: #fff;
  font-weight: 500;
}
.sync-primary-btn:hover:not(:disabled) {
  background: var(--zh-accent-hover);
  border-color: var(--zh-accent-hover);
}
.sync-secondary-btn {
  border: 1px solid var(--zh-border);
  background: var(--zh-panel);
  color: var(--zh-ink);
}
.sync-secondary-btn:hover:not(:disabled) {
  background: var(--zh-hover);
  border-color: #c5cec9;
}
.sync-secondary-btn.has-conflicts {
  border-color: #d4b28e;
  background: #fbf2e9;
  color: #7b481b;
}
.sync-inline-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 18px;
  height: 18px;
  padding: 0 5px;
  border-radius: 999px;
  background: #8c5220;
  color: #fff;
  font-size: 11px;
  font-weight: 600;
}
.sync-ghost-btn {
  border: 1px solid transparent;
  background: transparent;
  color: var(--zh-muted);
}
.sync-ghost-btn:hover:not(:disabled) {
  background: var(--zh-hover);
  color: var(--zh-ink);
}
.sync-danger-outline-btn {
  border: 1px solid #dec6c1;
  background: var(--zh-panel);
  color: var(--zh-danger);
}
.sync-danger-outline-btn:hover:not(:disabled) {
  background: #fbf1ef;
  border-color: var(--zh-danger);
}
.sync-danger-btn {
  border: 1px solid var(--zh-danger);
  background: var(--zh-danger);
  color: #fff;
  font-weight: 500;
}
.sync-danger-btn:hover:not(:disabled) {
  background: #7f3b2e;
  border-color: #7f3b2e;
}
button:disabled {
  opacity: 0.55;
}
.sync-section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.sync-section-head h3 {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--zh-ink);
}
.sync-endpoint-chip {
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--zh-field);
  border: 1px solid var(--zh-border);
  color: var(--zh-muted);
  font-size: var(--zh-meta);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
.sync-toggle-list {
  display: grid;
}
.sync-toggle-row,
.sync-select-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  padding: 11px 0;
  border-top: 1px solid #ebeeeb;
}
.sync-toggle-row:first-child {
  border-top: 0;
  padding-top: 2px;
}
.sync-toggle-row:last-child,
.sync-select-row:last-child {
  padding-bottom: 2px;
}
.sync-toggle-copy {
  display: grid;
  gap: 2px;
  min-width: 0;
}
.sync-toggle-copy strong {
  font-size: var(--zh-ui);
  font-weight: 600;
  color: var(--zh-ink);
}
.sync-toggle-copy small {
  font-size: var(--zh-meta);
  color: var(--zh-muted);
  line-height: 1.45;
}
.sync-toggle-row input[type="checkbox"] {
  flex-shrink: 0;
  width: 18px;
  height: 18px;
  accent-color: var(--zh-accent);
  cursor: pointer;
}
.sync-select {
  min-height: var(--zh-control-height);
  padding: 0 10px;
  border: 1px solid var(--zh-border);
  border-radius: var(--zh-radius-sm);
  background: var(--zh-field);
  color: var(--zh-ink);
  font-size: var(--zh-ui);
  max-width: 220px;
}
.sync-empty-box {
  padding: 16px;
  border-radius: var(--zh-radius-sm);
  background: var(--zh-field);
  border: 1px dashed var(--zh-border);
  color: var(--zh-muted);
  font-size: var(--zh-ui);
  text-align: center;
}
.sync-device-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 10px;
}
.sync-device-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 12px;
  border: 1px solid var(--zh-border);
  border-radius: var(--zh-radius-sm);
  background: var(--zh-field);
}
.sync-device-info {
  display: grid;
  gap: 4px;
  min-width: 0;
}
.sync-device-name-line {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
  color: var(--zh-ink);
  font-size: 14px;
}
.sync-device-state {
  padding: 1px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
}
.sync-device-state.online {
  background: var(--zh-selected);
  color: var(--zh-accent);
}
.sync-device-state.offline {
  background: var(--zh-sidebar);
  color: var(--zh-muted);
}
.sync-device-meta {
  margin: 0;
  color: var(--zh-muted);
  font-size: var(--zh-meta);
  font-variant-numeric: tabular-nums;
}
.sync-device-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.sync-revoke-prompt {
  font-size: var(--zh-meta);
  color: var(--zh-danger);
  font-weight: 500;
}
.sync-history-summary {
  cursor: pointer;
  font-size: var(--zh-ui);
  font-weight: 600;
  color: var(--zh-ink);
}
.sync-history-list {
  list-style: none;
  margin: 10px 0 0;
  padding: 0;
  display: grid;
  gap: 6px;
}
.sync-history-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding-top: 6px;
  border-top: 1px solid #ebeeeb;
  font-size: var(--zh-meta);
}
.sync-history-tag {
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--zh-selected);
  color: var(--zh-accent);
  font-weight: 600;
}
.sync-history-tag.failed {
  background: #f8e7e4;
  color: var(--zh-danger);
}
.sync-history-text {
  color: var(--zh-ink);
  flex: 1 1 auto;
  min-width: 140px;
}
.sync-history-time {
  color: var(--zh-muted);
  font-variant-numeric: tabular-nums;
}
.sync-notice-text {
  color: var(--zh-accent);
  font-size: var(--zh-ui);
}
.sync-error-text {
  color: var(--zh-danger);
  font-size: var(--zh-ui);
}
@media (max-width: 640px) {
  .sync-metrics {
    grid-template-columns: minmax(0, 1fr);
  }
  .sync-select-row {
    flex-direction: column;
    align-items: stretch;
  }
  .sync-select {
    max-width: none;
    width: 100%;
  }
}
</style>
