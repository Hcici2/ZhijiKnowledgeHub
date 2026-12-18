<script setup>
import { ref, onMounted, onUnmounted, computed } from 'vue'
import { vault } from './store.js'
import { validateInvite, classifySyncError, describeUnpairResult, parsePendingCount } from './syncState.js'

function describe(item) {
  if (!item) return '暂无对应记录'
  const d=item.document || item.doc || item
  const lines=[]
  for(const [k,label] of Object.entries({title:'标题',body:'正文',category:'分类',tags:'标签',day:'日期',priority:'优先级',state:'状态',owner:'执行设备'})){
    if(d[k]!=null)lines.push(label+' · '+d[k])
  }
  for(const [k,label] of Object.entries({due:'截止',completed:'完成',deleted:'移入回收站',ended:'结束'})){
    if(d[k])lines.push(label+' · '+new Date(d[k]).toLocaleString())
  }
  for(const span of d.intervals||[])lines.push((span.work?'工作':'暂停')+' · '+new Date(span.start).toLocaleString()+' 至 '+(span.end?new Date(span.end).toLocaleString():'进行中'))
  if(d.files)lines.push('附件 · '+(d.files.map(f=>f.name).join('、')||'无'))
  return lines.join('\n') || d.value?.name || '暂无可比较的文字'
}
defineExpose({back(){if(selected.value){selected.value=null;return true}return false}})
const hosts = ref([])
const { coordinator } = defineProps({ coordinator: { type: Object, required: true } })
const snapshot = ref(coordinator.getSnapshot())
const info = computed(() => snapshot.value.raw || {})
const preferences = [
  ['auto','自动同步','保存后发送，回到前台时接收修改'],
  ['autoReconnect','自动重新连接','电脑地址变化时重新发现已配对设备'],
  ['wifiOnlyAttachments','仅 Wi-Fi 同步附件','其他网络下暂停传输原件']
]
const clock = ref(Date.now())
const retry = computed(() => Math.max(0, Math.ceil((snapshot.value.nextRetryAt-clock.value)/1000)))
const unsubscribe = coordinator.subscribe(value => { clock.value = Date.now(); snapshot.value = value })
const ticker = setInterval(() => { if(snapshot.value.retryPending) clock.value = Date.now() }, 1000)
onUnmounted(() => { unsubscribe(); clearInterval(ticker) })
const invite = ref(''), running = ref(false), msg = ref('')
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
    if (op === 'exchange') {
      const done = await coordinator.trigger({manual:true,reason:'manual'})
      if (done?.peer) {
        const count = parsePendingCount(done)
        msg.value = count === null ? '暂时无法确认本机待发送数量' : count ? '仍有本机修改待发送' : '本轮同步完成'
      }
      return
    }
    const result = await vault.lan({ op, ...extra })
    coordinator.applyStatus(result, {clearError:op==='pair'})
    if ((op==='pair'||op==='settings') && result.auto) coordinator.notifyNetworkAvailable()
    if (op === 'pair') {
      invite.value = ''
      suggestLocalUnpair.value = false
      msg.value = result.auto ? '配对成功，正在尝试首次同步。' : '配对成功，可点击“立即同步”。'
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
      await coordinator.trigger({manual:true,reason:"manual"})
      msg.value = '已应用所选方案'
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

async function scan(event) {
  const input=event.target
  const file=input.files?.[0]
  input.value=''
  if(!file || running.value)return
  let bitmap
  running.value=true
  invite.value=''
  try {
    if(file.size>20*1024*1024) throw Error('图片超过 20 MiB，请截取二维码区域')
    bitmap=await createImageBitmap(file)
    const scale=Math.min(1,1600/Math.max(bitmap.width,bitmap.height))
    const canvas=document.createElement('canvas')
    canvas.width=Math.round(bitmap.width*scale)
    canvas.height=Math.round(bitmap.height*scale)
    const ctx=canvas.getContext('2d')
    ctx.drawImage(bitmap,0,0,canvas.width,canvas.height)
    const {default: decode}=await import('jsqr')
    const result=decode(ctx.getImageData(0,0,canvas.width,canvas.height).data,canvas.width,canvas.height)
    if(!result || validateInvite(result.data)) {
      msg.value='未识别到知己配对码，请重新拍摄或粘贴配对串'
      return
    }
    invite.value=result.data.trim()
    msg.value='已识别，请核对电脑地址后确认配对'
  }catch{msg.value='无法读取图片，请检查相机权限，或从相册选取二维码'}
  finally{bitmap?.close();running.value=false}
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
    <div class="overview" aria-live="polite">
      <strong>{{ snapshot.statusLoaded ? (snapshot.phase==='connected' && !snapshot.peerOnline ? '已配对' : snapshot.label) : '正在读取同步状态' }}</strong>
      <p>{{ snapshot.retryPending ? retry+' 秒后重试' : snapshot.detail }}</p>
      <small v-if="snapshot.paired">上次同步成功 · {{ snapshot.lastSuccessText }}</small>
      <small v-if="info.lastReachable">最近连接 · {{ new Date(info.lastReachable).toLocaleString("zh-CN") }}</small>
      <progress v-if="snapshot.inFlight && snapshot.transfer" :value="snapshot.transferPercent ?? undefined" max="100" aria-label="附件传输" />
    </div>
    <fieldset :disabled="running" style="border:0;padding:0">
      <template v-if="!snapshot.statusLoaded"><p>{{msg || "读取设备信息中…"}}</p></template><template v-else-if="!info.peer">
        <div class="scan">
          <label class="file">拍照扫码<input type="file" accept="image/*" capture="environment" @change="scan" @cancel="msg='已取消拍摄，可从相册选择'"></label>
          <label class="file">从相册识别<input type="file" accept="image/*" @change="scan" @cancel="msg='已取消选择'"></label>
        </div>
        <small>在电脑设置中显示配对码。图片只在手机上识别。</small>
        <button @click="discover">查找局域网电脑</button>
        <p v-for="h in hosts" :key="h">{{ h }}</p>
        <label>电脑配对串<textarea v-model.trim="invite" rows="3" autocapitalize="off" autocomplete="off" placeholder="粘贴 ZH1 开头的完整配对串" /></label>
        <button class="primary" :disabled="!invite" @click="pair">确认配对</button>
      </template>
      <template v-else>
        <div class="setting"><strong>{{info.peer}}</strong><small>{{snapshot.peerOnline ? '近期连接过' : '连接待确认'}}</small></div>
        <div class="counts"><span>本机待发送 <b>{{snapshot.pendingCount ?? '—'}}</b></span><span>待处理冲突 <b>{{snapshot.conflictCount ?? '—'}}</b></span></div>
        <button class="primary" :disabled="snapshot.queued" @click="action('exchange')">{{snapshot.queued?'已排队':snapshot.inFlight?'同步中…':'立即同步'}}</button>
        <h3>同步偏好</h3>
        <label v-for="[key,name,hint] in preferences" :key="key" class="setting">
          <span>{{name}}<small>{{hint}}</small></span>
          <input type="checkbox" role="switch" :checked="snapshot[key]" :disabled="snapshot.inFlight" @change="action('settings',{[key]:$event.target.checked})">
        </label>
        <h3>冲突与设备</h3>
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
          <details open><summary>电脑当前版本</summary><pre>{{ describe(selected.current) }}</pre></details>
          <details open><summary>本机提交版本</summary><pre>{{ describe(selected.incoming) }}</pre></details>
          <template v-if="!['active', 'run', 'handoff'].includes(selected.kind)">
            <button v-if="selected.current" @click="conflicts(selected.id, 'current')">保留电脑版本</button>
            <button @click="conflicts(selected.id, 'incoming')">保留本机版本</button>
            <template v-if="selected.current && ['note', 'review', 'task'].includes(selected.kind)">
              <label>手动合并<textarea v-model="merged" /></label>
              <button @click="conflicts(selected.id, 'merge')">确认合并</button>
            </template>
          </template>
          <template v-else-if="['active', 'run'].includes(selected.kind)">
            <details v-if="selected.overlappingRuns?.length" open><summary>关联冲突执行记录（{{ selected.overlappingRuns.length }} 条）</summary><pre>{{ selected.overlappingRuns.map(describe).join('\n\n') }}</pre></details>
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

<style scoped>
.scan{display:flex;gap:10px}.scan label{flex:1;place-items:center;border:1px solid var(--edge);border-radius:10px;min-height:48px}
.sync-center{overflow-wrap:anywhere;padding-block:16px}
fieldset{margin:0;min-inline-size:0}
.overview{background:var(--wash);border-radius:14px;padding:18px}
.overview strong{font-size:21px;color:var(--accent)}
.overview p{margin:4px 0;font-size:14px}
.counts{display:flex;justify-content:space-between;padding-block:14px;font-size:14px;color:var(--muted)}
.counts b{font-size:18px;color:var(--ink);font-variant-numeric:tabular-nums}
.setting{margin:0;color:var(--ink);font-size:16px}
.setting small{display:block;margin-top:3px}
input[role=switch]{appearance:none;flex:0 0 46px;width:46px;min-height:28px;height:28px;border-radius:20px;background:var(--edge);padding:3px}
input[role=switch]::before{content:"";display:block;background:var(--paper);width:20px;height:20px;border-radius:50%}
input:checked{background:var(--accent)}
input:checked::before{transform:translateX(18px)}
button,progress{width:100%;margin-block:5px;accent-color:var(--accent)}
summary{padding:12px 0;color:var(--accent)}
pre{white-space:pre-wrap;overflow-wrap:anywhere;max-height:30dvh;overflow:auto}</style>
