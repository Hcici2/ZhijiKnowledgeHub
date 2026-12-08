<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import AppIcon from './AppIcon.vue'
import type { Requester } from '../timer'
import {
  extractConflictCustomInterval,
  extractConflictMergeDefault,
  formatSyncTime,
  isTextMergeableConflict,
  isTimerConflict,
  syncRequest,
  type SyncConflict,
  type SyncConflictResolution,
  type SyncResolveResponse,
  type SyncStatus,
  type SyncTimerInterval
} from '../sync'

const props = defineProps<{
  request: Requester
  open: boolean
  conflictCount: number
}>()

const emit = defineEmits<{
  resolved: [status: SyncStatus]
  close: []
}>()

const loading = ref(false)
const resolving = ref(false)
const error = ref('')
const notice = ref('')
const items = ref<SyncConflict[]>([])
const selectedId = ref('')
const mergedText = ref('')
const customStart = ref('')
const customEnd = ref('')
const pendingChoice = ref<{ choice: string; label: string } | null>(null)

const selected = computed(() => items.value.find(item => item.id === selectedId.value) ?? null)

function selectConflict(item: SyncConflict) {
  selectedId.value = item.id
  pendingChoice.value = null
  error.value = ''
  mergedText.value = extractConflictMergeDefault(item)
  const interval = extractConflictCustomInterval(item)
  customStart.value = interval.start
  customEnd.value = interval.end
}

async function loadConflicts() {
  loading.value = true
  error.value = ''
  try {
    const res = await syncRequest<{ items: SyncConflict[] }>(props.request, '/conflicts')
    items.value = res.items ?? []
    if (!items.value.length) {
      selectedId.value = ''
      pendingChoice.value = null
    } else if (!items.value.some(item => item.id === selectedId.value)) {
      selectConflict(items.value[0]!)
    } else {
      const current = items.value.find(item => item.id === selectedId.value)
      if (current) selectConflict(current)
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : '读取冲突列表失败，请重试。'
  } finally {
    loading.value = false
  }
}

function requestChoice(choice: string, label: string) {
  error.value = ''
  if (choice === 'custom_intervals') {
    const startMs = new Date(customStart.value).getTime()
    const endMs = new Date(customEnd.value).getTime()
    if (!Number.isFinite(startMs) || !Number.isFinite(endMs) || endMs < startMs) {
      error.value = '请填写有效的起止时间，结束时间不能早于开始时间。'
      return
    }
  }
  pendingChoice.value = { choice, label }
}

async function confirmResolution() {
  if (!selected.value || !pendingChoice.value || resolving.value) return
  resolving.value = true
  error.value = ''
  notice.value = ''
  try {
    const payload: SyncConflictResolution = {
      choice: pendingChoice.value.choice,
      version: selected.value.version
    }
    if (pendingChoice.value.choice === 'merge') {
      payload.text = mergedText.value
    }
    if (pendingChoice.value.choice === 'custom_intervals') {
      const startMs = new Date(customStart.value).getTime()
      const endMs = new Date(customEnd.value).getTime()
      payload.intervals = [{ start: startMs, end: endMs, work: true, device: 'manual' }]
    }
    const res = await syncRequest<SyncResolveResponse>(
      props.request,
      `/conflicts/${encodeURIComponent(selected.value.id)}/resolve`,
      'POST',
      payload
    )
    notice.value = `已按「${pendingChoice.value.label}」处理冲突。`
    pendingChoice.value = null
    emit('resolved', res.status)
    await loadConflicts()
  } catch (err) {
    error.value = err instanceof Error ? err.message : '冲突处理失败，请刷新后重试。'
  } finally {
    resolving.value = false
  }
}

function summaryText(doc: Record<string, unknown> | null): string {
  if (!doc) return '（无内容）'
  if (typeof doc.body === 'string' && doc.body.trim()) return doc.body
  if (typeof doc.title === 'string' && doc.title.trim()) {
    const extra: string[] = [doc.title]
    if (typeof doc.due === 'string' && doc.due) extra.push(`截止：${doc.due}`)
    if (doc.done || doc.completed_at) extra.push('状态：已完成')
    return extra.join('\n')
  }
  if (Array.isArray(doc.intervals)) {
    const spans = (doc.intervals as SyncTimerInterval[]).map(span => {
      const start = formatSyncTime(span.start)
      const end = span.end ? formatSyncTime(span.end) : '进行中'
      return `${span.work === false ? '暂停' : '有效'}：${start} → ${end}`
    })
    return spans.length ? spans.join('\n') : '（无计时区间）'
  }
  return JSON.stringify(doc, null, 2)
}

watch(
  () => props.open,
  isOpen => {
    if (isOpen) void loadConflicts()
  },
  { immediate: true }
)

watch(
  () => props.conflictCount,
  (nextCount, prevCount) => {
    if (props.open && nextCount !== prevCount) {
      void loadConflicts()
    }
  }
)

defineExpose({ loadConflicts })
</script>

<template>
  <section v-if="open" class="sync-card sync-conflict-panel" aria-labelledby="sync-conflicts-heading">
    <div class="sync-card-header">
      <div>
        <h3 id="sync-conflicts-heading">
          冲突记录
          <span v-if="items.length" class="sync-count-pill">{{ items.length }}</span>
        </h3>
        <p class="sync-muted">
          当电脑与手机同时编辑了同一条资料时，系统会保留双端副本供你安全裁决，不会静默覆盖。
        </p>
      </div>
      <div class="sync-header-actions">
        <button type="button" class="sync-secondary-btn" :disabled="loading" @click="loadConflicts">
          <AppIcon name="sync" :size="15" />
          {{ loading ? '刷新中…' : '刷新列表' }}
        </button>
        <button type="button" class="sync-ghost-btn" @click="emit('close')">
          <AppIcon name="close" :size="15" />
          收起
        </button>
      </div>
    </div>

    <p v-if="notice" class="sync-notice-text" role="status">{{ notice }}</p>
    <p v-if="error" class="sync-error-text" role="alert">{{ error }}</p>

    <p v-if="loading && !items.length" class="sync-muted" role="status">正在读取冲突记录…</p>
    <div v-else-if="!items.length" class="sync-empty-box">
      当前没有待处理的同步冲突。
    </div>

    <div v-else class="sync-conflict-layout">
      <ul class="sync-conflict-list" aria-label="待处理冲突列表">
        <li v-for="item in items" :key="item.id">
          <button
            type="button"
            class="sync-conflict-item"
            :class="{ active: item.id === selectedId }"
            @click="selectConflict(item)"
          >
            <span class="sync-kind-tag">{{ item.kind_label }}</span>
            <span class="sync-conflict-title">{{ item.title }}</span>
          </button>
        </li>
      </ul>

      <div v-if="selected" class="sync-conflict-detail">
        <div class="sync-conflict-detail-head">
          <span class="sync-kind-tag">{{ selected.kind_label }}</span>
          <strong>{{ selected.title }}</strong>
        </div>

        <div v-if="selected.diff.length" class="sync-diff-box" aria-label="正文差异对比">
          <div class="sync-diff-legend">
            <span><i class="swatch pc" />电脑端独有</span>
            <span><i class="swatch mobile" />手机端独有</span>
          </div>
          <div class="sync-diff-lines">
            <div
              v-for="(line, idx) in selected.diff"
              :key="idx"
              class="sync-diff-line"
              :class="'diff-' + line.type"
            >
              <span class="diff-prefix">{{ line.type === 'pc_only' ? '电' : line.type === 'mobile_only' ? '手' : ' ' }}</span>
              <span class="diff-text">{{ line.text || ' ' }}</span>
            </div>
          </div>
        </div>

        <div class="sync-compare-grid">
          <div class="sync-compare-col">
            <h4>电脑当前版本</h4>
            <pre>{{ summaryText(selected.current) }}</pre>
          </div>
          <div class="sync-compare-col">
            <h4>手机传入版本</h4>
            <pre>{{ summaryText(selected.incoming) }}</pre>
          </div>
        </div>

        <div v-if="selected.overlapping_runs.length" class="sync-overlap-note">
          存在 {{ selected.overlapping_runs.length }} 条重叠计时记录，可保留现有、采用手机记录、双方保留或手工划定有效区间。
        </div>

        <div v-if="isTextMergeableConflict(selected.kind) && selected.current" class="sync-merge-area">
          <label>
            <span>手动合并内容</span>
            <textarea v-model="mergedText" rows="5" :disabled="resolving" />
          </label>
        </div>

        <div v-if="isTimerConflict(selected.kind)" class="sync-timer-inputs">
          <label>
            <span>自定义开始时间</span>
            <input v-model="customStart" type="datetime-local" :disabled="resolving" />
          </label>
          <label>
            <span>自定义结束时间</span>
            <input v-model="customEnd" type="datetime-local" :disabled="resolving" />
          </label>
        </div>

        <div class="sync-resolve-actions">
          <template v-if="isTimerConflict(selected.kind)">
            <button type="button" class="sync-secondary-btn" :disabled="resolving" @click="requestChoice('keep_current', '保留电脑已有')">
              保留电脑已有
            </button>
            <button type="button" class="sync-secondary-btn" :disabled="resolving" @click="requestChoice('accept_incoming', '采用手机传入')">
              采用手机传入
            </button>
            <button type="button" class="sync-secondary-btn" :disabled="resolving" @click="requestChoice('keep_both', '双方分别保留')">
              双方分别保留
            </button>
            <button type="button" class="sync-primary-btn" :disabled="resolving" @click="requestChoice('custom_intervals', '应用自定义区间')">
              应用自定义区间
            </button>
          </template>
          <template v-else-if="selected.kind === 'handoff'">
            <button type="button" class="sync-primary-btn" :disabled="resolving" @click="requestChoice('keep_current', '保留当前状态')">
              保留当前状态
            </button>
          </template>
          <template v-else>
            <button
              v-if="selected.current"
              type="button"
              class="sync-secondary-btn"
              :disabled="resolving"
              @click="requestChoice('current', '保留电脑版本')"
            >
              保留电脑版本
            </button>
            <button
              type="button"
              class="sync-secondary-btn"
              :disabled="resolving"
              @click="requestChoice('incoming', '采用手机版本')"
            >
              采用手机版本
            </button>
            <button
              v-if="selected.current && isTextMergeableConflict(selected.kind)"
              type="button"
              class="sync-primary-btn"
              :disabled="resolving"
              @click="requestChoice('merge', '保存手动合并')"
            >
              保存手动合并
            </button>
          </template>
        </div>

        <div v-if="pendingChoice" class="sync-confirm-bar" role="alert">
          <span>确认按「{{ pendingChoice.label }}」裁决此冲突吗？</span>
          <div class="sync-confirm-btns">
            <button type="button" class="sync-primary-btn" :disabled="resolving" @click="confirmResolution">
              {{ resolving ? '正在提交…' : '确认裁决' }}
            </button>
            <button type="button" class="sync-secondary-btn" :disabled="resolving" @click="pendingChoice = null">
              取消
            </button>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.sync-card {
  background: var(--zh-panel);
  border: 1px solid var(--zh-border);
  border-radius: var(--zh-radius-md);
  padding: 16px;
  display: grid;
  gap: 14px;
}
.sync-card-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.sync-card-header h3 {
  margin: 0 0 4px;
  font-size: 15px;
  font-weight: 600;
  color: var(--zh-ink);
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.sync-count-pill {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 20px;
  padding: 0 7px;
  height: 20px;
  border-radius: 999px;
  background: #f6ebe1;
  color: #8c5220;
  font-size: var(--zh-meta);
  font-weight: 600;
}
.sync-header-actions {
  display: flex;
  align-items: center;
  gap: 6px;
}
.sync-muted {
  color: var(--zh-muted);
  font-size: var(--zh-ui);
  line-height: 1.55;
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
.sync-conflict-layout {
  display: grid;
  gap: 14px;
}
.sync-conflict-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 6px;
}
.sync-conflict-item {
  width: 100%;
  text-align: left;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 9px 11px;
  border: 1px solid var(--zh-border);
  border-radius: var(--zh-radius-sm);
  background: var(--zh-field);
  color: var(--zh-ink);
  cursor: pointer;
}
.sync-conflict-item:hover {
  background: var(--zh-hover);
}
.sync-conflict-item.active {
  background: var(--zh-selected);
  border-color: var(--zh-accent);
}
.sync-kind-tag {
  flex-shrink: 0;
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--zh-panel);
  border: 1px solid var(--zh-border);
  color: var(--zh-accent);
  font-size: var(--zh-meta);
  font-weight: 600;
}
.sync-conflict-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: var(--zh-ui);
  font-weight: 500;
}
.sync-conflict-detail {
  display: grid;
  gap: 12px;
  padding-top: 12px;
  border-top: 1px solid var(--zh-border);
}
.sync-conflict-detail-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.sync-diff-box {
  border: 1px solid var(--zh-border);
  border-radius: var(--zh-radius-sm);
  overflow: hidden;
}
.sync-diff-legend {
  display: flex;
  gap: 14px;
  padding: 6px 10px;
  background: var(--zh-sidebar);
  border-bottom: 1px solid var(--zh-border);
  font-size: var(--zh-meta);
  color: var(--zh-muted);
}
.sync-diff-legend span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.swatch {
  display: inline-block;
  width: 10px;
  height: 10px;
  border-radius: 2px;
}
.swatch.pc {
  background: #d8e8e1;
  border: 1px solid #9dbbb0;
}
.swatch.mobile {
  background: #f5e6d7;
  border: 1px solid #d4b28e;
}
.sync-diff-lines {
  max-height: 220px;
  overflow: auto;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  line-height: 1.55;
}
.sync-diff-line {
  display: grid;
  grid-template-columns: 24px minmax(0, 1fr);
  padding: 2px 8px;
  white-space: pre-wrap;
  word-break: break-word;
}
.diff-pc_only {
  background: #ebf4f0;
}
.diff-mobile_only {
  background: #fbf2e9;
}
.diff-prefix {
  color: var(--zh-muted);
  user-select: none;
}
.sync-compare-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}
.sync-compare-col {
  border: 1px solid var(--zh-border);
  border-radius: var(--zh-radius-sm);
  background: var(--zh-field);
  padding: 10px;
  min-width: 0;
}
.sync-compare-col h4 {
  margin: 0 0 6px;
  font-size: var(--zh-meta);
  color: var(--zh-muted);
  font-weight: 600;
}
.sync-compare-col pre {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: inherit;
  font-size: var(--zh-ui);
  line-height: 1.55;
  max-height: 180px;
  overflow: auto;
}
.sync-overlap-note {
  padding: 9px 12px;
  border-radius: var(--zh-radius-sm);
  background: #fbf2e9;
  color: #7b481b;
  font-size: var(--zh-ui);
}
.sync-merge-area label,
.sync-timer-inputs label {
  display: grid;
  gap: 6px;
  font-size: var(--zh-ui);
  color: var(--zh-ink);
  font-weight: 500;
}
.sync-merge-area textarea,
.sync-timer-inputs input {
  width: 100%;
  padding: 8px 10px;
  border: 1px solid var(--zh-border);
  border-radius: var(--zh-radius-sm);
  background: var(--zh-panel);
  color: var(--zh-ink);
  font-size: var(--zh-ui);
}
.sync-timer-inputs {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}
.sync-resolve-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.sync-confirm-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  padding: 10px 12px;
  border: 1px solid #c9d8d2;
  border-radius: var(--zh-radius-sm);
  background: var(--zh-selected);
  font-size: var(--zh-ui);
}
.sync-confirm-btns {
  display: flex;
  gap: 8px;
}
.sync-primary-btn,
.sync-secondary-btn,
.sync-ghost-btn {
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
}
.sync-ghost-btn {
  border: 1px solid transparent;
  background: transparent;
  color: var(--zh-muted);
  padding: 0 8px;
}
.sync-ghost-btn:hover:not(:disabled) {
  background: var(--zh-hover);
  color: var(--zh-ink);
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
  .sync-compare-grid,
  .sync-timer-inputs {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
