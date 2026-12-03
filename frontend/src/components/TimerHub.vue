<script setup lang="ts">
import {computed,onMounted,onBeforeUnmount,ref} from 'vue'
import {duration,localInput,timerRequest,notificationFeedback,correctionText,type TimerNotice,type Run,type Interval,type Requester} from '../timer'
const p=defineProps<{request:Requester}>()
const emit=defineEmits<{change:[];closed:[]}>()
const active=ref<Run|null>(null),dialog=ref<HTMLDialogElement>(),selected=ref(0),title=ref('')
const runs=ref<Run[]>([]),history=ref<{kind:string;detail:string;effective:number;written:number}[]>([]),busy=ref(false),error=ref(''),notice=ref('')
const completed=ref(false)
const mode=ref('up'),mins=ref(25),policy=ref('stop'),start=ref(''),end=ref(''),remind=ref('')
const edit=ref<{run:string;id:number;from:string;to:string;reason:string}|null>(null)
const serverTime=ref(0),tick=ref(0)
let sample=performance.now(),handle=0,polling=false,lastActive:string|undefined,disposed=false
const elapsed=computed(()=>active.value?active.value.work+(active.value.state==='running'?tick.value:0):0)
const seen=new Set<number>()
let seeded=false, sound:AudioContext|undefined
function enableSound(){try{sound??=new AudioContext();void sound.resume().catch(()=>{})}catch{}}
function ring(){if(sound?.state!=='running')return;const tone=sound.createOscillator(),gain=sound.createGain();gain.gain.value=.09;tone.connect(gain);gain.connect(sound.destination);tone.start();tone.stop(sound.currentTime+.3)}
async function refresh(){
 if(polling)return;polling=true
 try{const d=await timerRequest<{active:Run|null;now:number;native_sound?:boolean;notices?:TimerNotice[]}>(p.request,'')
 if(disposed)return
 active.value=d.active;serverTime.value=d.now;sample=performance.now();tick.value=0
 const state=d.active?.id+':'+d.active?.state
 if(lastActive!==undefined&&lastActive!==state)emit('change')
 lastActive=state
 for(const n of [...(d.notices||[])].reverse()){if(!seen.has(n.id)){const f=notificationFeedback(n,d.now,!seeded);if(seeded || d.now-n.written<30){notice.value=f.text;if(f.sound&&!d.native_sound)ring();emit('change')}}seen.add(n.id)}
 seeded=true
 }catch(e){if(!disposed)error.value=String(e)}finally{polling=false}
}
async function details(){
 const id=selected.value
 const d=await timerRequest<{runs:Run[];events:{kind:string;detail:string;effective:number;written:number}[];plan:{start:number|null;end:number|null;remind:number|null}|null}>(p.request,'/tasks/'+id)
 if(id!==selected.value)return
 runs.value=d.runs;history.value=d.events;start.value=localInput(d.plan?.start??null);end.value=localInput(d.plan?.end??null);remind.value=localInput(d.plan?.remind??null)
}
async function open(id:number,name:string,isCompleted=false){
 completed.value=isCompleted
 selected.value=id;title.value=name;error.value='';runs.value=[];history.value=[];edit.value=null;mode.value='up';mins.value=25;policy.value='stop';start.value=end.value=remind.value=''
 if(!dialog.value?.open)dialog.value?.showModal()
 try{await details()}catch(e){error.value=String(e)}
}
async function write(fn:()=>Promise<unknown>){
 if(busy.value)return;busy.value=true;error.value=''
 try{await fn();await refresh();if(dialog.value?.open)await details();emit('change')}
 catch(e){error.value=String(e)}finally{busy.value=false}
}
function action(id:number,verb:string,configured=false){
 enableSound()
 if(verb==='start'&&active.value){notice.value='当前计时任务：'+active.value.title+'。请先结束当前计时。';return}
 return write(()=>timerRequest(p.request,'/tasks/'+id+'/action','POST',{action:verb,op_id:crypto.randomUUID(),run_id:verb==='start'?undefined:active.value?.id,seconds:configured&&mode.value==='down'?Math.round(mins.value*60):undefined,policy:configured?policy.value:'stop'}))
}
function savePlan(){const epoch=(s:string)=>s?new Date(s).getTime()/1000:null
 if(Boolean(start.value)!==Boolean(end.value)||(start.value&&end.value<=start.value)){error.value='请填写完整的计划区间，结束须晚于开始。';return}
 return write(()=>timerRequest(p.request,'/tasks/'+selected.value+'/plan','PUT',{start:epoch(start.value),end:epoch(end.value),remind:epoch(remind.value)})).then(()=>{if(!error.value)notice.value='计划已保存。'})}
function correct(run:Run,i:Interval){edit.value={run:run.id,id:i.id,from:localInput(i.start),to:localInput(i.end),reason:''}}
function saveCorrection(){const e=edit.value;if(!e)return
 return write(()=>timerRequest(p.request,'/runs/'+e.run+'/correct','POST',{op_id:crypto.randomUUID(),interval_id:e.id,start:new Date(e.from).getTime()/1000,end:new Date(e.to).getTime()/1000,reason:e.reason})).then(()=>{if(!error.value)edit.value=null})}
onMounted(()=>{void refresh();let count=0;handle=window.setInterval(()=>{tick.value=Math.max(0,(performance.now()-sample)/1000);if(++count%3===0)void refresh()},1000)})
onBeforeUnmount(()=>{disposed=true;clearInterval(handle);void sound?.close()})
defineExpose({active,action,open,busy,dialog})
</script>
<template>
<div v-if="active" class="focus-strip"><button @click="open(active.task_id,active.title)" :title="active.title">{{active.title}}</button><b>{{active.seconds&&active.policy==='continue'&&elapsed>active.seconds?'+':''}}{{duration(active.seconds?Math.abs(active.seconds-elapsed):elapsed)}}</b><button :disabled="busy" @click="action(active.task_id,active.state==='paused'?'resume':'pause')">{{active.state==='paused'?'继续':'暂停'}}</button><button :disabled="busy" @click="action(active.task_id,'stop')">结束</button></div>
<div v-if="notice||error" class="timer-notice" role="status">{{error||notice}} <button @click="notice=error=''">关闭</button></div>
<dialog ref="dialog" @close="emit('closed')" @keydown.esc.stop.prevent="dialog?.close()" class="timer-sheet" aria-labelledby="timer-name" @click.self="dialog?.close()"><header><div><small>任务时间</small><h2 id="timer-name">{{title}}</h2></div><button @click="dialog?.close()">关闭</button></header>
<section v-if="active?.task_id===selected"><b>{{duration(elapsed)}}</b> · {{active.state==='paused'?'已暂停':'计时中'}} <div class="commands"><button :disabled="busy" @click="action(selected,active.state==='paused'?'resume':'pause')">{{active.state==='paused'?'继续':'暂停'}}</button><button :disabled="busy" @click="action(selected,'stop')">结束计时</button><button :disabled="busy" @click="action(selected,'complete')">结束并完成待办</button></div></section>
<form v-else-if="!completed" @submit.prevent="action(selected,'start',true)"><label>计时方式<select v-model="mode"><option value="up">正向计时</option><option value="down">倒计时</option></select></label><template v-if="mode==='down'"><div class="timer-presets" aria-label="常用倒计时"><button v-for="v in [5,10,15,25,60]" :key="v" type="button" :aria-pressed="mins===v" @click="mins=v">{{v}} 分</button></div><label>自定义分钟<input v-model.number="mins" list="timer-presets" type="number" min="1" required><datalist id="timer-presets"><option v-for="v in [5,10,15,25,60]" :key="v" :value="v"/></datalist></label><label>到时行为<select v-model="policy"><option value="stop">提醒并结束计时</option><option value="complete">提醒并完成待办</option><option value="continue">提醒并继续计时</option></select></label></template><button class="primary" :disabled="busy">开始计时</button></form>
<details><summary>计划与提醒</summary><form @submit.prevent="savePlan"><label>计划开始<input v-model="start" type="datetime-local" step="1"></label><label>计划结束<input v-model="end" type="datetime-local" step="1"></label><label>提醒时间<input v-model="remind" type="datetime-local" step="1"></label><small>到点提醒，实际开始时间由你点击开始时记录。</small><button :disabled="busy">保存计划</button></form></details>
<p v-if="start&&end&&runs.length">计划 {{duration((new Date(end).getTime()-new Date(start).getTime())/1000)}} · 实际有效 {{duration(runs.reduce((a,r)=>a+r.work,0))}}</p><details open><summary>执行历史 · 累计 {{duration(runs.reduce((a,r)=>a+r.work,0))}}</summary><p v-if="!runs.length">还没有执行记录。</p><details v-for="r in runs" :key="r.id"><summary>{{new Date(r.start*1000).toLocaleString()}} · {{duration(r.work)}}</summary><p>有效 {{duration(r.work)}} · 暂停 {{duration(r.pause)}} · 总跨度 {{duration((r.end??serverTime)-r.start)}}</p><p v-for="i in r.intervals" :key="i.id">{{i.kind==='work'?'工作':'暂停'}} · {{localInput(i.start).replace('T',' ')}} — {{i.end?localInput(i.end).replace('T',' '):'进行中'}} <button v-if="i.end&&r.end" @click="correct(r,i)">纠正</button></p></details></details>
<form v-if="edit" @submit.prevent="saveCorrection"><label>更正开始<input v-model="edit.from" required type="datetime-local" step="1"></label><label>更正结束<input v-model="edit.to" required type="datetime-local" step="1"></label><label>更正原因<input v-model.trim="edit.reason" required></label><button :disabled="busy">保存纠正</button><button type="button" @click="edit=null">取消</button></form>
<p v-for="(ev,k) in history.filter(e=>e.kind==='correct'||e.kind==='due'||e.kind==='reminder')" :key="k">{{ev.kind==='correct'?'更正 · '+correctionText(ev.detail):'提醒 · 应到 '+localInput(ev.effective)+' / 记录 '+localInput(ev.written)}}</p><p v-if="error||notice" role="status">{{error||notice}}</p>
</dialog>
</template>
<style scoped>
.timer-presets{display:flex;gap:6px;flex-wrap:wrap}.timer-sheet button[aria-pressed=true]{background:var(--zh-selected);border-color:var(--zh-accent)}.focus-strip,.timer-notice{display:flex;align-items:center;gap:9px;background:var(--zh-selected);padding:4px 12px;font-size:13px}.focus-strip b{font-variant-numeric:tabular-nums}.focus-strip button:first-child{white-space:nowrap;text-overflow:ellipsis;overflow:hidden;max-width:52%;margin-right:auto}.focus-strip button,.timer-notice button,.timer-sheet button{color:var(--zh-accent);cursor:pointer}.timer-sheet{width:min(470px,94vw);max-height:86dvh;box-sizing:border-box;padding:20px;color:var(--zh-ink);border:1px solid var(--zh-border);border-radius:12px;background:var(--zh-panel)}.timer-sheet header,.commands{display:flex;align-items:center;justify-content:space-between;gap:8px}.timer-sheet header h2{font-size:20px;margin:4px 0 12px;overflow-wrap:anywhere}.timer-sheet form{display:grid;gap:10px;padding-block:12px}.timer-sheet label{display:grid;grid-template-columns:7em minmax(0,1fr);align-items:center;font-size:14px}.timer-sheet :is(input,select,button){min-height:34px;border:1px solid var(--zh-border);border-radius:6px;padding:3px 8px;background:var(--zh-panel);font:inherit}.timer-sheet button.primary{background:var(--zh-accent);color:white}.timer-sheet details{border-top:1px solid var(--zh-border);padding:12px 0}.timer-sheet summary{cursor:pointer;font-size:14px;font-weight:600}.timer-sheet p{font-size:13px;overflow-wrap:anywhere}.timer-sheet::backdrop{background:#20292255}
</style>
