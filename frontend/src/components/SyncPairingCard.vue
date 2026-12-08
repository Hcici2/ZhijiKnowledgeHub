<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import AppIcon from './AppIcon.vue'
import { buildSafeQrDataUrl, formatCountdown, type SyncPairInfo } from '../sync'

const props = defineProps<{
  pairInfo: SyncPairInfo
  busy: boolean
}>()

const emit = defineEmits<{
  refresh: []
  close: []
}>()

const nowMs = ref(Date.now())
const copied = ref(false)
const copyError = ref('')
let tickTimer: ReturnType<typeof setInterval> | undefined
let copiedResetTimer: ReturnType<typeof setTimeout> | undefined

const qrDataUrl = computed(() => buildSafeQrDataUrl(props.pairInfo.qr_svg))
const countdown = computed(() => formatCountdown(props.pairInfo.expires_at, nowMs.value))

watch(
  () => props.pairInfo.invite,
  () => {
    nowMs.value = Date.now()
    copied.value = false
    copyError.value = ''
  }
)

async function copyInvite() {
  copyError.value = ''
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(props.pairInfo.invite)
    } else {
      const helper = document.createElement('textarea')
      helper.value = props.pairInfo.invite
      helper.setAttribute('readonly', '')
      helper.style.position = 'fixed'
      helper.style.opacity = '0'
      document.body.appendChild(helper)
      helper.select()
      const ok = document.execCommand('copy')
      document.body.removeChild(helper)
      if (!ok) throw new Error('copy-failed')
    }
    copied.value = true
    if (copiedResetTimer) clearTimeout(copiedResetTimer)
    copiedResetTimer = setTimeout(() => {
      copied.value = false
    }, 2500)
  } catch {
    copyError.value = '自动复制失败，请手动选中下方配对串复制。'
  }
}

onMounted(() => {
  tickTimer = setInterval(() => {
    nowMs.value = Date.now()
  }, 1000)
})

onBeforeUnmount(() => {
  if (tickTimer) clearInterval(tickTimer)
  if (copiedResetTimer) clearTimeout(copiedResetTimer)
})
</script>

<template>
  <section class="sync-card sync-pairing-card" aria-labelledby="sync-pairing-heading">
    <div class="sync-card-header">
      <div>
        <h3 id="sync-pairing-heading">设备配对二维码与手动配对串</h3>
        <p class="sync-muted">
          将手机与当前电脑连入同一 Wi-Fi，在手机端知己扫码或粘贴配对串。配对码 3 分钟内有效且一次性使用。
        </p>
      </div>
      <button type="button" class="sync-ghost-btn" @click="emit('close')">
        <AppIcon name="close" :size="15" />
        收起
      </button>
    </div>

    <div class="sync-pairing-body">
      <div class="sync-qr-frame" :class="{ expired: !countdown.active }">
        <img
          v-if="qrDataUrl"
          :src="qrDataUrl"
          alt="设备配对二维码"
          class="sync-qr-image"
        />
        <p v-else class="sync-muted">二维码暂不可用，请使用右侧手动配对串。</p>
      </div>

      <div class="sync-pairing-details">
        <div class="sync-pairing-meta">
          <span class="sync-pill" :class="countdown.active ? 'tone-active' : 'tone-warn'">
            {{ countdown.label }}
          </span>
          <span class="sync-meta-text">
            监听地址：{{ pairInfo.address }}:{{ pairInfo.port }}
          </span>
        </div>

        <label class="sync-invite-label">
          <span>手动配对串</span>
          <textarea
            class="sync-invite-box"
            :value="pairInfo.invite"
            readonly
            rows="3"
            aria-label="手动配对串"
            @focus="($event.target as HTMLTextAreaElement).select()"
          />
        </label>

        <div class="sync-pairing-actions">
          <button
            type="button"
            class="sync-primary-btn"
            :disabled="!countdown.active"
            @click="copyInvite"
          >
            <AppIcon name="copy" :size="15" />
            {{ copied ? '已复制配对串' : '复制配对串' }}
          </button>
          <button
            type="button"
            class="sync-secondary-btn"
            :disabled="busy"
            @click="emit('refresh')"
          >
            <AppIcon name="sync" :size="15" />
            {{ busy ? '正在生成…' : '重新生成配对码' }}
          </button>
        </div>

        <p v-if="copyError" class="sync-error-text" role="alert">{{ copyError }}</p>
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
.sync-pairing-card {
  background: linear-gradient(180deg, #fafcfa 0%, var(--zh-panel) 100%);
  border-color: #c9d8d2;
}
.sync-card-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}
.sync-card-header h3 {
  margin: 0 0 4px;
  font-size: 15px;
  font-weight: 600;
  color: var(--zh-ink);
}
.sync-muted {
  color: var(--zh-muted);
  font-size: var(--zh-ui);
  line-height: 1.55;
}
.sync-pairing-body {
  display: grid;
  grid-template-columns: 184px minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}
.sync-qr-frame {
  width: 184px;
  min-height: 184px;
  padding: 10px;
  background: #fff;
  border: 1px solid var(--zh-border);
  border-radius: var(--zh-radius-md);
  display: flex;
  align-items: center;
  justify-content: center;
}
.sync-qr-frame.expired {
  opacity: 0.45;
  filter: grayscale(0.4);
}
.sync-qr-image {
  display: block;
  width: 162px;
  height: 162px;
  image-rendering: pixelated;
}
.sync-pairing-details {
  display: grid;
  gap: 10px;
  min-width: 0;
}
.sync-pairing-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
}
.sync-pill {
  display: inline-flex;
  align-items: center;
  padding: 2px 9px;
  border-radius: 999px;
  font-size: var(--zh-meta);
  font-weight: 600;
}
.tone-active {
  background: var(--zh-selected);
  color: var(--zh-accent);
}
.tone-warn {
  background: #f6ebe1;
  color: #8c5220;
}
.sync-meta-text {
  color: var(--zh-muted);
  font-size: var(--zh-meta);
  font-variant-numeric: tabular-nums;
}
.sync-invite-label {
  display: grid;
  gap: 6px;
  font-size: var(--zh-ui);
  color: var(--zh-ink);
  font-weight: 500;
}
.sync-invite-box {
  width: 100%;
  resize: none;
  padding: 9px 10px;
  border: 1px solid var(--zh-border);
  border-radius: var(--zh-radius-sm);
  background: var(--zh-field);
  color: var(--zh-ink);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  line-height: 1.5;
  word-break: break-all;
}
.sync-pairing-actions {
  display: flex;
  flex-wrap: wrap;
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
  border-color: #c5cec9;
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
.sync-primary-btn:disabled,
.sync-secondary-btn:disabled {
  opacity: 0.55;
}
.sync-error-text {
  color: var(--zh-danger);
  font-size: var(--zh-ui);
}
@media (max-width: 640px) {
  .sync-pairing-body {
    grid-template-columns: minmax(0, 1fr);
  }
  .sync-qr-frame {
    margin: 0 auto;
  }
}
</style>
