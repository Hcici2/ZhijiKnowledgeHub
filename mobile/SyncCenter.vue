<script setup>
import { ref, onMounted } from 'vue'
import { vault } from './store.js'
import { validateInvite, classifySyncError, describeUnpairResult } from './syncState.js'

const hosts = ref([])
const emit = defineEmits(['changed'])
const info = ref({ pending: 0 }), invite = ref(''), running = ref(false), msg = ref('')
const suggestLocalUnpair = ref(false)

async function discover() {
  running.value = true
  try {
    hosts.value = (await vault.lan({ op: 'discover' })).hosts
    msg.value = hosts.value.length ? '已发现电脑，请从目标电脑取得配对串。' : '未发现电脑，仍可使用配对串手动连接。'
  } catch (e) {
    msg.value = e.message || '局域网发现未完成，可直接粘贴配对串手动配对。'
  } finally {
    running.value = false
  }
}

async function action(op, extra = {}) {
  if (running.value) return
  running.value = true
  msg.value = ''
  try {
    info.value = await vault.lan({ op, ...extra })
    if (op === 'pair') {
      invite.value = ''
      suggestLocalUnpair.value = false
      msg.value = '配对成功，可点击“立即同步”开始交换测试资料。'
    } else if (op === 'exchange') {
      suggestLocalUnpair.value = false
      emit('changed')
      msg.value = info.value.pending ? '仍有待发送内容，可继续同步' : '已完成本轮同步'
    } else if (op === 'forget' || op === 'forgetLocal') {
      suggestLocalUnpair.value = false
      conflictIds.value = []
      selected.value = null
      msg.value = describeUnpairResult(info.value)
    }
  } catch (e) {
    const detail = classifySyncError(e)
    msg.value = detail.message
    if (op === 'forget' || detail.revoked) suggestLocalUnpair.value = true
  } finally {
    running.value = false
  }
}

const conflictIds = ref([]), selected = ref(null), merged = ref(''), customStart = ref(''), customEnd = ref('')
function toLocalInput(ms) {
  if (!ms) return ''
  const d = new Date(ms)
  const pad = n => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}
async function conflicts(id, choice) {
  if (running.value) return
  running.value = true
  try {
    if (choice) {
      if (!confirm('将所选方案作为同步裁决结果？')) return
      const payload = { op: 'conflicts', id, choice, version: selected.value.version, text: merged.value }
      if (choice === 'custom_intervals') {
        const s = new Date(customStart.value).getTime(), e = new Date(customEnd.value).getTime()
        if (!Number.isFinite(s) || !Number.isFinite(e) || e < s) throw new Error('请选择有效的起止时间')
        payload.intervals = [{ start: s, end: e, work: true, device: 'manual' }]
      }
      await vault.lan(payload)
      selected.value = null
      msg.value = '已处理，点击立即同步接收结果'
    }
    if (id && !choice) {
      const r = await vault.lan({ op: 'conflicts', id })
      selected.value = r
      merged.value = r.current?.body ?? r.current?.title ?? ''
      const first = (r.incoming?.intervals || []).find(i => i.work) || r.incoming?.intervals?.[0]
      customStart.value = toLocalInput(first?.start)
      customEnd.value = toLocalInput(first?.end || r.incoming?.ended || r.incoming?.updated)
    } else {
      conflictIds.value = (await vault.lan({ op: 'conflicts' })).items
      if (!conflictIds.value.length) msg.value = '没有待处理的冲突'
    }
  } catch (e) {
    const detail = classifySyncError(e)
    msg.value = detail.message
    if (detail.revoked) suggestLocalUnpair.value = true
  } finally {
    running.value = false
  }
}

function pair() {
  const err = validateInvite(invite.value)
  if (err) { msg.value = err; return }
  if (confirm('仅将合成测试资料与此电脑配对？首次同步会交换测试库中的所有笔记正文。')) {
    action('pair', { invite: invite.value })
  }
}

function unpairBoth() {
  if (confirm('通知电脑撤销此设备授权，并清除本机配对凭据？（本地资料将完整保留）')) {
    action('forget')
  }
}

function unpairLocalOnly() {
  if (confirm('电脑离线或已撤销授权时使用：仅清除本机配对凭据，本地笔记、附件与计时均保留。若电脑端仍列有此设备，请稍后在电脑同步中心撤销授权。确认继续？')) {
    action('forgetLocal')
  }
}

onMounted(() => action('status'))
</script>
<template>
  <section class="sync-center">
    <p>将电脑和手机连到同一 Wi-Fi，在电脑测试版中允许配对。</p>
    <fieldset :disabled="running" style="border:0;padding:0">
      <template v-if="!info.peer">
        <button @click="discover">查找局域网电脑</button>
        <p v-for="h in hosts" :key="h">{{ h }}</p>
        <label>电脑配对串<textarea v-model.trim="invite" rows="3" autocapitalize="off" autocomplete="off" placeholder="粘贴 ZH1 开头的完整配对串" /></label>
        <button class="primary" :disabled="!invite" @click="pair">确认配对</button>
      </template>
      <template v-else>
        <h3>{{ info.peer }}</h3>
        <p>待发送 {{ info.pending }} 条 · {{ Number(info.last) ? new Date(Number(info.last)).toLocaleString() : '尚未完成首次同步' }}</p>
        <button class="primary" @click="action('exchange')">立即同步</button>
        <label><input type="checkbox" style="width:22px" :checked="info.auto" @change="action('auto', { value: $event.target.checked })">前台闲置时自动同步</label>
        <button @click="conflicts()">查看本机冲突</button>
        <button @click="unpairBoth">撤销两端配对</button>
        <button v-if="suggestLocalUnpair" class="danger" @click="unpairLocalOnly">电脑离线/已撤销：仅解除本机配对</button>
        <details v-else>
          <summary>电脑离线或已撤销授权？</summary>
          <small>仅清除本机保存的配对凭据，不影响本机资料；若电脑端仍保留授权，请稍后在电脑同步中心撤销。</small>
          <button class="danger" @click="unpairLocalOnly">仅解除本机配对</button>
        </details>
        <div v-for="(id, i) in conflictIds" :key="id"><button @click="conflicts(id)">比较修改 {{ i + 1 }}</button></div>
        <section v-if="selected">
          <details open><summary>电脑当前版本</summary><pre>{{ JSON.stringify(selected.current, null, 2) }}</pre></details>
          <details open><summary>本机提交版本</summary><pre>{{ JSON.stringify(selected.incoming, null, 2) }}</pre></details>
          <template v-if="!['active', 'run', 'handoff'].includes(selected.kind)">
            <button v-if="selected.current" @click="conflicts(selected.id, 'current')">保留电脑版本</button>
            <button @click="conflicts(selected.id, 'incoming')">保留本机版本</button>
            <template v-if="selected.current && ['note', 'review', 'task'].includes(selected.kind)">
              <label>手动合并<textarea v-model="merged" /></label>
              <button @click="conflicts(selected.id, 'merge')">确认合并</button>
            </template>
          </template>
          <template v-else-if="['active', 'run'].includes(selected.kind)">
            <details v-if="selected.overlappingRuns?.length" open><summary>关联冲突执行记录（{{ selected.overlappingRuns.length }} 条）</summary><pre>{{ JSON.stringify(selected.overlappingRuns, null, 2) }}</pre></details>
            <p>检测到双端计时冲突，双方原始区间均已保留，请选择裁决方式：</p>
            <button @click="conflicts(selected.id, 'keep_current')">保留电脑执行记录</button>
            <button @click="conflicts(selected.id, 'accept_incoming')">采用本机执行区间</button>
            <button @click="conflicts(selected.id, 'keep_both')">双方区间分别保留</button>
            <details>
              <summary>手动裁决有效工作区间</summary>
              <label>开始时间<input type="datetime-local" v-model="customStart"></label>
              <label>结束时间<input type="datetime-local" v-model="customEnd"></label>
              <button @click="conflicts(selected.id, 'custom_intervals')">确认自定义区间</button>
            </details>
          </template>
          <template v-else>
            <p>交接状态冲突，请确认设备执行状态或保留当前记录。</p>
            <button @click="conflicts(selected.id, 'keep_current')">保留当前状态</button>
          </template>
        </section>
        <p>{{ info.transfer }} {{ info.notice }}</p>
      </template>
    </fieldset>
    <p role="status">{{ running ? '正在处理…' : msg }}</p>
    <details v-if="info.history?.length">
      <summary>最近同步记录</summary>
      <p v-for="h in info.history" :key="h.at">{{ new Date(h.at).toLocaleString() }} · {{ h.ok ? '成功' : '未完成，可重试' }}</p>
    </details>
    <small>同步范围：笔记、附件、历史版本、任务、执行区间和每日回顾。可以在此查看本机提交的冲突。</small>
  </section>
</template>

<style scoped>pre{white-space:pre-wrap;overflow-wrap:anywhere;max-height:30dvh;overflow:auto}</style>
