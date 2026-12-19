<script setup>
import {computed,ref,onMounted,onUnmounted,watch} from 'vue'
import {native,vault} from './store.js'
import {localDay,duration,clockText,summarizeRuns} from './deskTime.js'
const props=defineProps(['mode','notes','noteFilter']),emit=defineEmits(['read','clear-filter','changed'])
const rows=ref([]),clock=ref({wall:Date.now(),elapsed:0,boot:-1}),busy=ref(false),error=ref(''),allowed=ref(false)
const filter=ref(props.noteFilter?'关联任务':'未完成'),form=ref(null),details=ref(''),minutes=ref(25),timerMode=ref('正计时'),policy=ref('stop')
const day=ref(localDay(Date.now())),body=ref(''),loaded=ref(false),dirty=ref(false)
const tasks=computed(()=>rows.value.filter(d=>d.kind==='task')),runs=computed(()=>rows.value.filter(d=>['run','active'].includes(d.kind)))
const live=computed(()=>runs.value.find(d=>d.kind==='active')),reviews=computed(()=>rows.value.filter(d=>d.kind==='review').sort((a,b)=>b.day.localeCompare(a.day)))
const historyByTask=computed(()=>{
 const history=new Map()
 for(const r of [...runs.value].reverse()){
  if(!history.has(r.task))history.set(r.task,[])
  history.get(r.task).push(r)
 }
 return history
})
const totals=computed(()=>summarizeRuns(runs.value,live.value ? clock.value : null,day.value))
const today=computed(()=>localDay(clock.value.wall))
const visible=computed(()=>tasks.value.filter(d=>{
 if(props.noteFilter&&d.note!==props.noteFilter)return false
 if(filter.value==='关联任务')return !d.deleted
 if(filter.value==='回收站')return d.deleted
 if(d.deleted)return false
 if(filter.value==='今日')return [d.plan,d.due,d.completed].some(x=>x&&localDay(x)===today.value)
 if(filter.value==='执行历史')return historyByTask.value.has(d.id)
 return filter.value==='已完成'?d.completed:!d.completed
}).reverse())
const dailyTasks=computed(()=>tasks.value.filter(t=>(t.completed&&localDay(t.completed)===day.value)||totals.value.dayByTask.has(t.id)))
const linked=computed(()=>props.notes.filter(n=>dailyTasks.value.some(t=>t.note===n.id)||localDay(n.created)===day.value))
let anchor,at,interval,reading=false,sequence=0
const reviewBase=ref('')
const latestReview=computed(()=>reviews.value.find(d=>d.day===day.value)?.body||'')
const conflict=computed(()=>dirty.value && reviewBase.value!==latestReview.value && body.value!==latestReview.value)
function loadReview(){
  reviewBase.value=body.value=latestReview.value
  dirty.value=false
}
function mergeReview(){
  if(!conflict.value || busy.value)return
  const next=latestReview.value
  body.value=[next,body.value].filter(Boolean).join('\n\n')
  reviewBase.value=next
  error.value='已合并到草稿，请检查后保存。'
}
function acceptRemote(){
  if(!busy.value && confirm('放弃本机未保存的回顾，载入同步后的正文？')){
    loadReview()
    error.value=''
  }
}
let pendingRead=false
async function act(op='read',args={}){
 if(busy.value||(op==='read'&&reading))return false
 if(!native){error.value='此工作区使用 Android 本机资料库，请在测试 APK 中打开。';return false}
 const request=++sequence
 if(op==='read')reading=true;else busy.value=true
 try{
   const s=await vault.desk({op,...args});if(request!==sequence)return false;rows.value=s.rows;allowed.value=s.notifications
   anchor={wall:s.wall,elapsed:s.elapsed,boot:s.boot,device:s.device};at=performance.now();clock.value=anchor
   if(!dirty.value || op==='review')loadReview()
   else if(body.value===latestReview.value)reviewBase.value=latestReview.value
   loaded.value=true
   if(op!=='read'){error.value='';emit('changed',op)}
   if(s.due)error.value='任务或计时已到提醒时间'
   return true
 }catch(e){
   error.value=e.message
   if(op==='review') pendingRead=true
   return false
 }finally{
   if(op==='read')reading=false;else busy.value=false
   if(pendingRead && !reading && !busy.value){pendingRead=false;refresh()}
 }
}
function refresh(){
  if(document.hidden)return
  if(reading || busy.value)pendingRead=true
  else void act()
}
onMounted(()=>{act();document.addEventListener('visibilitychange',refresh);interval=setInterval(()=>{
 if(!anchor||document.hidden)return
 const delta=performance.now()-at;clock.value={...anchor,wall:anchor.wall+delta,elapsed:anchor.elapsed+delta}
 if(delta>=15000 || (live.value && live.value.target && !live.value.expired && duration(live.value,clock.value)>=live.value.target))act()
},400)})
onUnmounted(()=>{clearInterval(interval);document.removeEventListener('visibilitychange',refresh)})
function localInput(t){if(!t)return '';const d=new Date(t);return localDay(t)+'T'+[d.getHours(),d.getMinutes()].map(v=>String(v).padStart(2,'0')).join(':')}
function edit(t={}){form.value={id:t.id,title:t.title||'',note:t.note||props.noteFilter||'',plan:localInput(t.plan),due:localInput(t.due),reminder:localInput(t.reminder),budget:(t.budget||0)/60000}}
async function save(){const d={...form.value};for(const k of ['plan','due','reminder'])d[k]=d[k]?new Date(d[k]).getTime():0;d.budget*=60000;if(await act('task',d))form.value=null}
function toggle(t){details.value=details.value===t.id?'':t.id;timerMode.value='正计时';minutes.value=t.budget?t.budget/60000:25}
const stamp=t=>new Date(t).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'})
const start=t=>act('start',{id:t.id,target:timerMode.value==='倒计时'?Math.round(minutes.value*60000):0,policy:policy.value})
function changeDay(v){if(busy.value||!v)return;if(dirty.value&&!confirm('放弃未保存的回顾修改？'))return;day.value=v;loadReview()}
async function saveReview(){
  if(conflict.value || !dirty.value || busy.value)return
  await act('review',{day:day.value,body:body.value,expectedBody:body.value===latestReview.value ? latestReview.value : reviewBase.value})
}
function noteFor(t){return props.notes.find(n=>n.id===t.note)}
function removeTask(t){if(window.confirm('移入任务回收站？活动计时将结束。'))act('delete',{id:t.id})}
function offer(){
 if(window.confirm('结束本机的这一段执行，并将剩余计时交给电脑确认？'))act('offer',{id:live.value.task,run:live.value.id,targetDevice:'windows'})
}
function take(h){if(window.confirm('从现在起由本机继续这项任务？'))act('take',{id:h.task,offer:h.id})}
function goNote(t){const n=noteFor(t);if(n)emit('read',n)}
function leave(){if(busy.value)return false;return !(dirty.value || form.value) || confirm('放弃尚未保存的修改？')}
function isEditing(){return Boolean(dirty.value || form.value)}
defineExpose({leave,refresh,isEditing})
</script>
<template><div class="desk">
<p v-if="error" role="status">{{error}}</p>
<template v-if="mode==='任务'">
<button v-if="noteFilter" @click="emit('clear-filter');filter='未完成'">关联笔记 · {{notes.find(n=>n.id===noteFilter)?.title||'未命名'}} ×</button><div class="desk-tools"><select v-model="filter" aria-label="任务视图"><option v-if="noteFilter">关联任务</option><option v-for="s in ['今日','未完成','已完成','执行历史','回收站']">{{s}}</option></select><button class="primary" @click="edit()">新建任务</button></div>
<form v-if="form" @submit.prevent="save"><fieldset :disabled="busy"><legend>{{form.id?'编辑任务':'新建任务'}}</legend>
<label>任务名称<input required v-model.trim="form.title" autofocus></label><label>关联笔记<select v-model="form.note"><option value="">无</option><option v-for="n in notes" :value="n.id">{{n.title||n.body.slice(0,28)}}</option></select></label>
<label>计划开始<input type="datetime-local" v-model="form.plan"></label><label>截止时间<input type="datetime-local" v-model="form.due"></label><label>提醒时间<input type="datetime-local" v-model="form.reminder"></label><label>计划耗时（分钟）<input type="number" min="0" v-model.number="form.budget"></label>
<button class="primary">保存任务</button> <button type="button" @click="form=null">取消</button></fieldset></form>
<small v-if="!allowed">系统通知未开启。返回应用时会核对到期时间。<button v-if="native" @click="vault.reminders({}).then(refresh)">开启提醒</button></small>
<button v-for="h in rows.filter(d=>d.kind==='handoff'&&d.state==='offered'&&d.targetDevice!=='windows')" @click="take(h)">确认接管 · {{tasks.find(t=>t.id===h.task)?.title}}</button><p v-for="held in rows.filter(d=>d.kind==='held')" :key="held.id">{{held.clockWarning}} · 已保留原始区间。</p><p v-for="remote in rows.filter(d=>d.kind==='remote')" :key="remote.id">其他设备正在执行 · {{tasks.find(t=>t.id===remote.task)?.title||'关联任务'}}（只读）</p><section v-if="live" class="active-run"><small>{{live.expired?'已超时':live.intervals.at(-1).work?'计时中':'已暂停'}} · {{live.target?'倒计时':'正计时'}}</small>
<h2>{{tasks.find(d=>d.id===live.task)?.title}}</h2><small v-if="live.clockWarning">{{live.clockWarning}}</small><output>{{clockText(duration(live,clock))}}</output>
<template v-if="live.target"><progress :value="Math.min(duration(live,clock),live.target)" :max="live.target"/><small>{{duration(live,clock)>live.target?'超出':'剩余'}} {{clockText(Math.abs(live.target-duration(live,clock)))}} · 计划 {{live.target/60000}} 分钟</small></template>
<div class="desk-tools"><button :disabled="busy" @click="act(live.intervals.at(-1).work?'pause':'resume',{id:live.task,run:live.id})">{{live.intervals.at(-1).work?'暂停':'继续'}}</button><button :disabled="busy" @click="act('end',{id:live.task,run:live.id})">结束计时</button><button :disabled="busy" @click="act('complete',{id:live.task})">完成任务</button><button :disabled="busy" @click="offer">交给电脑</button></div></section>
<p v-if="loaded&&!visible.length">此视图暂无任务。</p>
<section v-for="t in visible" :key="t.id" class="task-row"><button class="task-title" @click="toggle(t)">{{t.title}}</button><small>{{t.completed?'已完成':t.due?'截止 '+stamp(t.due):'未设截止'}} · 累计 {{clockText(totals.byTask.get(t.id)||0)}}</small>
<button v-if="t.deleted" @click="act('restore',{id:t.id})">恢复任务</button>
<template v-else><button v-if="!live&&!t.completed&&details!==t.id" :disabled="busy" @click="act('start',{id:t.id})">开始计时</button>
<div v-if="details===t.id" class="task-detail"><button v-if="noteFor(t)" @click="goNote(t)">关联笔记 · {{noteFor(t).title||'查看'}}</button>
<small v-if="t.plan">计划开始 {{stamp(t.plan)}}</small><small v-if="t.completed">完成于 {{stamp(t.completed)}}</small>
<template v-if="!live&&!t.completed"><select v-model="timerMode"><option>正计时</option><option>倒计时</option></select><template v-if="timerMode==='倒计时'"><label>时长（分钟）<input type="number" min="1" v-model.number="minutes"></label><select v-model="policy"><option value="stop">到时结束计时</option><option value="complete">到时完成任务</option><option value="continue">到时继续计时</option></select></template><button :disabled="busy||(timerMode==='倒计时'&&!(minutes>0))" @click="start(t)">开始计时</button></template>
<div><button :disabled="busy" @click="edit(t)">编辑</button> <button @click="act(t.completed?'undo':'complete',{id:t.id})">{{t.completed?'取消完成':'完成'}}</button> <button @click="removeTask(t)">移入回收站</button></div>
<small v-for="r in historyByTask.get(t.id)" :key="r.id">{{stamp(r.created)}} — {{r.ended?stamp(r.ended):'执行中'}} · {{clockText(duration(r,clock))}}{{r.statisticsHeld || r.heldOverlap?" · 冲突记录，未计入累计":""}}</small></div></template></section></template>
<template v-else><label>回顾日期<input type="date" :disabled="busy" :value="day" @change="changeDay($event.target.value);$event.target.value=day"></label>
<div class="review-summary"><strong>{{clockText(totals.today)}}</strong><small>当天有效用时 · 完成 {{tasks.filter(t=>t.completed&&localDay(t.completed)===day).length}} 项</small></div>
<section v-if="conflict" class="review-change">
  <strong role="status">当天回顾已在其他设备更新</strong>
  <p>{{ latestReview || '同步后的正文为空' }}</p>
  <div class="desk-tools">
    <button :disabled="busy" @click="mergeReview">合并到草稿</button>
    <button :disabled="busy" @click="acceptRemote">载入同步版</button>
  </div>
</section>
<label>回顾正文<textarea v-model="body" rows="8" :disabled="busy||!loaded" @input="dirty=true" placeholder="今天有什么值得记下？"/></label>
<div class="desk-tools"><button :disabled="busy||!loaded" @click="body+=(body?'\n\n':'')+'今日进展\n\n遇到的问题\n\n明日计划\n';dirty=true">插入模板</button><button class="primary" :disabled="busy||!dirty||conflict" @click="saveReview">保存回顾</button></div>
<h3>当天任务</h3><p v-for="t in dailyTasks">{{t.title}}</p><small v-if="!dailyTasks.length">当天没有执行或完成的任务。</small>
<h3>相关笔记</h3><button v-for="n in linked" @click="emit('read',n)">{{n.title||n.body.slice(0,28)}}</button><small v-if="!linked.length">暂无相关笔记。</small>
<h3>历史回顾</h3><button :disabled="busy" v-for="r in reviews" @click="changeDay(r.day)">{{r.day}}</button></template></div></template>
<style scoped>
.review-change{padding-inline-start:12px;border-inline-start:3px solid var(--accent)}
.review-change p{white-space:pre-wrap;overflow-wrap:anywhere;max-height:12em;overflow:auto}
.desk{display:grid;gap:14px;align-content:start}.desk h2,.desk h3{margin:0}.desk-tools{display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between}.desk-tools>select{width:auto;flex:1;min-width:0}.desk fieldset{border:1px solid var(--edge);padding:12px;min-width:0}.desk label,.task-detail,.active-run,.review-summary{display:grid;gap:8px}.active-run,.review-summary{padding:16px;background:var(--wash);border-inline-start:3px solid var(--accent)}output,.review-summary strong{font-size:28px;font-variant-numeric:tabular-nums}.task-row{display:grid;gap:6px;justify-items:start;padding:10px 0;border-bottom:1px solid var(--edge)}.task-title{border:0;background:none;text-align:left;font-weight:650;padding-inline:0;overflow-wrap:anywhere}.task-detail,progress{width:100%}progress{accent-color:var(--accent)}.desk textarea{min-height:10em}
</style>
