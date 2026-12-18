<script setup lang="ts">
import {computed, onMounted, onBeforeUnmount, ref} from 'vue'
import FocusControls from './FocusControls.vue'
import {duration, localInput, timerRequest, timerDisplay, notificationFeedback, correctionText, type TimerNotice, type Run, type Interval, type Requester} from '../timer'

const p = defineProps<{request:Requester}>()
const emit = defineEmits<{change:[]; closed:[]}>()
const active = ref<Run|null>(null), dialog = ref<HTMLDialogElement>(), selected = ref(0), title = ref('')
type Event = {run_id:string|null;kind:string;detail:string;effective:number;written:number}
const runs = ref<Run[]>([]), history = ref<Event[]>([]), busy = ref(false), error = ref(''), notice = ref('')
const completed = ref(false), completedAt = ref<string|null>(null)
const mode = ref('up'), mins = ref(25), policy = ref('stop'), start = ref(''), end = ref(''), remind = ref('')
const edit = ref<{run:string;id:number;from:string;to:string;reason:string}|null>(null)
const work = ref(0), serverTime = ref(0)
let sampleAt = performance.now(), sampleWork = 0, sampleEpoch = 0
let clock = 0, poll = 0, snapshotGeneration = 0, historyGeneration = 0, disposed = false
let historySample = 0
const display = computed(() => active.value ? timerDisplay(active.value, work.value, serverTime.value) : null)
const executionHistory = computed(() => runs.value.map(run => run.id === active.value?.id && display.value
  ? {...active.value, work:display.value.work, pause:active.value.pause + (active.value.state === 'paused' ? Math.max(0,serverTime.value-sampleEpoch) : 0)}
  : run))
const savedTotal = ref<number|null>(null)
const taskTotal = computed(() => {
  if(savedTotal.value === null) return executionHistory.value.reduce((sum,r)=>sum+r.work,0)
  const sample = runs.value.find(r=>r.id === active.value?.id)
  return savedTotal.value + (sample && display.value ? Math.max(0,display.value.work-sample.work) : 0)
})
const seen = new Set<number>()
let seeded = false, sound:AudioContext|undefined

function enableSound() {
  try { sound ??= new AudioContext(); void sound.resume().catch(()=>{}) } catch { /* Audio is optional. */ }
}
function ring() {
  if (sound?.state !== 'running') return
  const tone = sound.createOscillator(), gain = sound.createGain()
  gain.gain.value = .09
  tone.connect(gain); gain.connect(sound.destination); tone.start(); tone.stop(sound.currentTime + .3)
}
function tick() {
  const delta = Math.max(0, Math.floor((performance.now()-sampleAt)/1000))
  serverTime.value = sampleEpoch + delta
  if (active.value?.state === 'running') work.value = sampleWork + delta
}
async function refresh() {
  const generation = ++snapshotGeneration
  try {
    const d = await timerRequest<{active:Run|null;now:number;native_sound?:boolean;notices?:TimerNotice[]}>(p.request,'')
    if (generation !== snapshotGeneration || disposed) return
    const prev = active.value
    const sameInterval = prev && d.active && prev.id === d.active.id && prev.state === 'running'
      && d.active.state === 'running' && prev.intervals.at(-1)?.id === d.active.intervals.at(-1)?.id
    const changed = prev?.id !== d.active?.id || prev?.state !== d.active?.state
    sampleWork = sameInterval ? Math.max(d.active!.work, work.value) : d.active?.work ?? 0
    active.value = d.active
    sampleAt = performance.now(); sampleEpoch = d.now; serverTime.value = d.now; work.value = sampleWork
    let shouldReload = changed
    for (const n of [...(d.notices ?? [])].reverse()) {
      if (seen.has(n.id)) continue
      const feedback = notificationFeedback(n,d.now,!seeded)
      if (seeded || d.now-n.written < 30) {
        notice.value = feedback.text
        if (feedback.sound && !d.native_sound) ring()
        shouldReload = true
      }
      seen.add(n.id)
    }
    seeded = true
    if (shouldReload) emit('change')
    if (dialog.value?.open && (shouldReload || performance.now()-historySample>3000)) await details(false)
  } catch (e) { if (!disposed && generation===snapshotGeneration) error.value=String(e) }
}
async function details(loadPlan:boolean) {
  const id=selected.value, generation=++historyGeneration
  const d=await timerRequest<{runs:Run[];total_seconds?:number;events:Event[];completed_at:string|null;plan:{start:number|null;end:number|null;remind:number|null}|null}>(p.request,'/tasks/'+id)
  if (disposed || generation!==historyGeneration || id!==selected.value) return
  historySample=performance.now()
  savedTotal.value=d.total_seconds ?? null; runs.value=d.runs; history.value=d.events; completed.value=Boolean(d.completed_at); completedAt.value=d.completed_at
  if (loadPlan) {
    start.value=localInput(d.plan?.start??null); end.value=localInput(d.plan?.end??null); remind.value=localInput(d.plan?.remind??null)
  }
}
async function open(id:number,name:string,isCompleted=false) {
  selected.value=id;title.value=name;completed.value=isCompleted;completedAt.value=null
  error.value='';savedTotal.value=null;runs.value=[];history.value=[];edit.value=null
  mode.value='up';mins.value=25;policy.value='stop';start.value=end.value=remind.value=''
  if(!dialog.value?.open) dialog.value?.showModal()
  try { await details(true) } catch(e) { error.value=String(e) }
}
async function write(fn:()=>Promise<unknown>) {
  if(busy.value) return
  busy.value=true;error.value='';++snapshotGeneration
  try {
    await fn()
    await refresh()
    if(dialog.value?.open) await details(false)
    emit('change')
  } catch(e) {
    error.value=String(e)
    await refresh()
  } finally { busy.value=false }
}
function action(id:number,verb:string,configured=false) {
  enableSound()
  if(verb==='start' && active.value) {
    notice.value='当前计时任务：'+active.value.title+'。请先结束当前计时。'
    return
  }
  return write(()=>timerRequest(p.request,'/tasks/'+id+'/action','POST',{
    action:verb,op_id:crypto.randomUUID(),run_id:verb==='start'?undefined:active.value?.id,
    seconds:configured&&mode.value==='down'?Math.round(mins.value*60):undefined,policy:configured?policy.value:'stop'
  }))
}
function activeAction(verb:string) { if(active.value) void action(active.value.task_id,verb) }
function activeDetails() { if(active.value) void open(active.value.task_id,active.value.title) }
function when(t:number|null) { return t===null?'进行中':new Date(t*1000).toLocaleString('zh-CN',{hour12:false}) }
function finishedAt(run:Run) {
  const evt=history.value.find(e=>e.run_id===run.id && (e.kind==='complete' || (e.kind==='due' && run.policy==='complete')))
  if(evt) return when(evt.effective)
  if(completedAt.value && run.end!==null && Math.floor(Date.parse(completedAt.value)/1000)===run.end) return when(run.end)
  return null
}
function savePlan(){const epoch=(s:string)=>s?new Date(s).getTime()/1000:null
 if(Boolean(start.value)!==Boolean(end.value)||(start.value&&end.value<=start.value)){error.value='请填写完整的计划区间，结束须晚于开始。';return}
 return write(()=>timerRequest(p.request,'/tasks/'+selected.value+'/plan','PUT',{start:epoch(start.value),end:epoch(end.value),remind:epoch(remind.value)})).then(()=>{if(!error.value)notice.value='计划已保存。'})}
function correct(run:Run,i:Interval){edit.value={run:run.id,id:i.id,from:localInput(i.start),to:localInput(i.end),reason:''}}
function saveCorrection(){const e=edit.value;if(!e)return
 return write(()=>timerRequest(p.request,'/runs/'+e.run+'/correct','POST',{op_id:crypto.randomUUID(),interval_id:e.id,start:new Date(e.from).getTime()/1000,end:new Date(e.to).getTime()/1000,reason:e.reason})).then(()=>{if(!error.value)edit.value=null})}
onMounted(()=>{
  void refresh()
  clock=window.setInterval(tick,200)
  let pending=false
  poll=window.setInterval(async()=>{
    if(busy.value || pending) return
    pending=true
    try { await refresh() } finally { pending=false }
  },1000)
})
onBeforeUnmount(()=>{disposed=true;clearInterval(clock);clearInterval(poll);void sound?.close()})
defineExpose({active,display,action,open,busy,dialog,refresh})
</script>
<template>
<FocusControls v-if="active && display" variant="strip" :run="active" :display="display" :busy="busy" @action="activeAction" @details="activeDetails" />
<Teleport to="body"><div v-if="notice||error" class="timer-notice" role="status">{{error||notice}} <button @click="notice=error=''">关闭</button></div></Teleport>
<dialog ref="dialog" @close="emit('closed')" @keydown.esc.stop.prevent="dialog?.close()" class="timer-sheet" aria-labelledby="timer-name" @click.self="dialog?.close()"><header><div><small>任务时间</small><h2 id="timer-name">{{title}}</h2></div><button @click="dialog?.close()">关闭</button></header>
<FocusControls v-if="active && active.task_id===selected && display" variant="detail" :run="active" :display="display" :busy="busy" @action="activeAction" />
<form v-else-if="!completed" @submit.prevent="action(selected,'start',true)"><label>计时方式<select v-model="mode"><option value="up">正向计时</option><option value="down">倒计时</option></select></label><template v-if="mode==='down'"><div class="timer-presets" aria-label="常用倒计时"><button v-for="v in [5,10,15,25,60]" :key="v" type="button" :aria-pressed="mins===v" @click="mins=v">{{v}} 分</button></div><label>自定义分钟<input v-model.number="mins" list="timer-presets" type="number" min="1" required><datalist id="timer-presets"><option v-for="v in [5,10,15,25,60]" :key="v" :value="v"/></datalist></label><label>到时行为<select v-model="policy"><option value="stop">提醒并结束计时</option><option value="complete">提醒并完成待办</option><option value="continue">提醒并继续计时</option></select></label></template><button class="primary" :disabled="busy">开始计时</button></form>
<details><summary>计划与提醒</summary><form @submit.prevent="savePlan"><label>计划开始<input v-model="start" type="datetime-local" step="1"></label><label>计划结束<input v-model="end" type="datetime-local" step="1"></label><label>提醒时间<input v-model="remind" type="datetime-local" step="1"></label><small>到点提醒，实际开始时间由你点击开始时记录。</small><button :disabled="busy">保存计划</button></form></details>
<p v-if="start && end && (runs.length || taskTotal)" class="plan-total">
  计划 {{duration((new Date(end).getTime()-new Date(start).getTime())/1000)}} · 实际有效 {{duration(taskTotal)}}
</p>
<details open class="execution-history">
  <summary>执行历史 · 累计 {{duration(taskTotal)}}</summary>
  <p v-if="!runs.length && !taskTotal">还没有执行记录。</p>
  <p v-else-if="taskTotal!==executionHistory.reduce((sum,r)=>sum+r.work,0)">累计已按同步结果去重。下方仅显示本机执行记录。</p>
  <details v-for="r in executionHistory" :key="r.id" class="history-entry">
    <summary>{{when(r.start)}} · {{duration(r.work)}} · {{finishedAt(r)?'已完成':r.end!==null?'已结束':r.state==='paused'?'已暂停':'进行中'}}</summary>
    <dl class="history-facts">
      <div><dt>开始</dt><dd>{{when(r.start)}}</dd></div>
      <div><dt>结束</dt><dd>{{r.end===null?'尚未结束':when(r.end)}}</dd></div>
      <div><dt>有效用时</dt><dd>{{duration(r.work)}}</dd></div>
      <div><dt>暂停用时</dt><dd>{{duration(r.pause)}}</dd></div>
      <div><dt>总跨度</dt><dd>{{duration((r.end??serverTime)-r.start)}}</dd></div>
      <div v-if="finishedAt(r)"><dt>完成任务</dt><dd>{{finishedAt(r)}}</dd></div>
      <div v-if="r.seconds"><dt>倒计时目标</dt><dd>{{duration(r.seconds)}} · {{timerDisplay(r,r.work,serverTime).percent}}%</dd></div>
    </dl>
    <p v-for="i in r.intervals" :key="i.id" class="history-interval">
      {{i.kind==='work'?'工作':'暂停'}} · {{when(i.start)}} — {{when(i.end)}}
      <button v-if="i.end!==null && r.end!==null" @click="correct(r,i)">纠正</button>
    </p>
    <p v-for="(ev,k) in history.filter(e=>e.run_id===r.id && e.kind==='correct')" :key="k">
      更正 · {{correctionText(ev.detail)}}
    </p>
  </details>
</details>
<form v-if="edit" @submit.prevent="saveCorrection"><label>更正开始<input v-model="edit.from" required type="datetime-local" step="1"></label><label>更正结束<input v-model="edit.to" required type="datetime-local" step="1"></label><label>更正原因<input v-model.trim="edit.reason" required></label><button :disabled="busy">保存纠正</button><button type="button" @click="edit=null">取消</button></form>
<p v-for="(ev,k) in history.filter(e=>e.kind==='due'||e.kind==='reminder')" :key="k">{{'提醒 · 应到 '+localInput(ev.effective)+' / 记录 '+localInput(ev.written)}}</p><p v-if="error||notice" role="status">{{error||notice}}</p>
</dialog>
</template>
<style scoped>
.timer-presets{display:flex;gap:6px;flex-wrap:wrap}.timer-sheet button[aria-pressed=true]{background:var(--zh-selected);border-color:var(--zh-accent)}.timer-notice{position:fixed;bottom:1rem;right:1rem;z-index:20;max-width:calc(100vw - 2rem);box-sizing:border-box;border:1px solid var(--zh-border);border-radius:var(--zh-radius-sm);display:flex;align-items:center;gap:8px;padding:4px 12px;background:var(--zh-selected);font-size:13px}.timer-notice button{color:var(--zh-accent);cursor:pointer}.timer-sheet{width:min(470px,94vw);max-height:86dvh;box-sizing:border-box;padding:20px;color:var(--zh-ink);border:1px solid var(--zh-border);border-radius:12px;background:var(--zh-panel)}.timer-sheet header,.commands{display:flex;align-items:center;justify-content:space-between;gap:8px}.timer-sheet header h2{font-size:20px;margin:4px 0 12px;overflow-wrap:anywhere}.timer-sheet form{display:grid;gap:10px;padding-block:12px}.timer-sheet label{display:grid;grid-template-columns:7em minmax(0,1fr);align-items:center;font-size:14px}.timer-sheet :is(input,select,button){min-height:34px;border:1px solid var(--zh-border);border-radius:6px;padding:3px 8px;background:var(--zh-panel);font:inherit}.timer-sheet button.primary{background:var(--zh-accent);color:white}.timer-sheet details{border-top:1px solid var(--zh-border);padding:12px 0}.timer-sheet summary{cursor:pointer;font-size:14px;font-weight:600}.timer-sheet p{font-size:13px;overflow-wrap:anywhere}.timer-sheet::backdrop{background:#20292255}
.history-facts { display:grid; grid-template-columns:repeat(auto-fit,minmax(145px,1fr)); gap:10px 16px; margin:12px 0; }
.history-facts dt { color:var(--zh-muted); font-size:12px; }
.history-facts dd { margin:3px 0 0; font-size:14px; font-variant-numeric:tabular-nums; }
.history-interval,.history-entry summary { font-variant-numeric:tabular-nums; }
.timer-sheet .history-entry { padding:10px 0; }
@media(max-width:1179px){.timer-notice{bottom:auto;top:max(8px,env(safe-area-inset-top));right:8px}}
</style>
