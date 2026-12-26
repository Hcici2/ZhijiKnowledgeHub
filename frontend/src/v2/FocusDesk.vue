<script setup lang="ts">
import {ref,watch} from 'vue'
import {duration,type TimerDisplay,type Run,type Requester} from '../timer'
import ZhIcon from './components/ZhIcon.vue'
const props=defineProps<{request:Requester,active?:Run|null,display?:TimerDisplay|null}>()
const emit=defineEmits<{saved:[],details:[id:number,title:string],busy:[value:boolean]}>()
const title=ref(''),due=ref(''),time=ref(''),keyword=ref(''),error=ref('')
const sources=ref<{id:number,title:string,content:string}[]>([])
const source=ref<number>(),open=ref(false),saving=ref(false)
watch(open,value=>emit('busy',value),{flush:'sync'})
let ticket=0
async function search(){
 const id=++ticket
 try{
   const r=await props.request('/api/records/search?page_size=20&q='+encodeURIComponent(keyword.value))
   if(!r.ok)throw Error()
   const data=await r.json()
   if(id!==ticket)return
   sources.value=data.records
   source.value=undefined
   error.value=''
 }catch{if(id===ticket)error.value='未读取到来源笔记，请重试。'}
}
function close(){
 ++ticket
 title.value=due.value=time.value=keyword.value=error.value=''
 sources.value=[];source.value=undefined;open.value=false
}
async function create(){
 if(saving.value||!source.value||!title.value.trim())return
 saving.value=true
 try{
   const r=await props.request('/api/tasks',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({record_id:source.value,title:title.value.trim(),due_date:due.value||null,due_time:due.value&&time.value||null})})
   if(!r.ok)throw Error()
   close();emit('saved')
 }catch{error.value='未能确认保存，请检查来源笔记和任务清单。'}
 finally{saving.value=false}
}
</script>
<template>
<div class="desk">
 <div class="start">
   <button class="zh-btn-primary" v-if="!open" @click="open=true;search()"><ZhIcon name="plus" :size="16"/>新建待办</button>
   <span v-if="!open">从任务行开始，或在时间详情中设倒计时与提醒。</span>
   <form v-else @submit.prevent="create">
    <fieldset :disabled="saving">
     <input v-model="title" required class="zh-input" maxlength="200" placeholder="待办名称" aria-label="待办名称"/>
     <div class="choose"><input v-model="keyword" class="zh-input" placeholder="查找来源笔记" @keydown.enter.prevent="search"/><button type="button" class="zh-btn-soft" @click="search">查找</button></div>
     <select required v-model="source" class="zh-input" aria-label="来源笔记"><option disabled :value="undefined">{{sources.length?'选择来源笔记':'请先创建笔记或更换关键词'}}</option><option v-for="r in sources" :key="r.id" :value="r.id">{{(r.title||r.content||'未命名').slice(0,48)}}</option></select>
     <div class="choose"><input type="date" v-model="due" aria-label="截止日期" class="zh-input"/><input type="time" v-model="time" :disabled="!due" aria-label="截止时间" class="zh-input"/></div>
     <p v-if="error" role="alert">{{error}}</p>
     <div class="choose"><button class="zh-btn-primary">保存待办</button><button class="zh-btn-soft" type="button" @click="close">取消</button></div>
    </fieldset>
   </form>
 </div>
 <button v-if="active && display" class="meter" @click="emit('details',active.task_id,active.title)">
  <svg viewBox="0 0 192 192" aria-hidden="true">
   <line v-for="t in 60" :key="t" x1="96" y1="5" x2="96" :y2="t%5?11:16" :transform="'rotate('+((t-1)*6)+' 96 96)'" stroke-width="2" :stroke="t<=((display.percent??0)*.6)?'var(--zh-accent)':'var(--zh-border-strong)'"/>
   <circle cx="96" cy="96" r="66" fill="none" stroke="var(--zh-field)" stroke-width="8"/>
   <circle v-if="display.percent!==null" cx="96" cy="96" r="66" fill="none" stroke="var(--zh-accent)" stroke-width="7" :stroke-dasharray="display.percent+' 100'" pathLength="100" transform="rotate(-90 96 96)"/>
  </svg>
  <b>{{display.overtime?'+':''}}{{duration(display.overtime || (display.remaining ?? display.work))}}</b>
  <span>{{active.state==='paused'?'暂停中':display.overtime?'已超时':active.seconds?'倒计时':'正计时'}} · 详情</span>
 </button>
</div>
</template>
<style scoped>
.desk,.choose{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.desk{justify-content:space-between;padding:14px 0}
.start{flex:1;min-width:0;display:grid;gap:8px;justify-items:start;color:var(--zh-muted);font-size:13px}
form,fieldset{display:grid;gap:10px;min-width:0;max-width:100%;padding:0;border:0}
.choose input{flex:1;min-width:125px;width:auto}
.meter{width:160px;height:160px;display:grid;place-items:center;position:relative;color:var(--zh-ink);border:0;background:none}
.meter svg,.meter span{position:absolute}
.meter svg{inset:0;width:100%;height:100%}
.meter b{font:700 18px var(--zh-font-mono)}
.meter span{top:61%;font-size:11px}
</style>
