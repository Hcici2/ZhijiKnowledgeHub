<script setup lang="ts">
import {ref,watch} from 'vue'
import {duration,timerRequest,type Stats,type Requester} from '../timer'
const p=defineProps<{day:string;request:Requester;review?:boolean;revision?:number}>()
defineEmits<{open:[number]}>()
const stats=ref<Stats>(),error=ref('')
watch(()=>[p.day,p.revision],async(_,__,cleanup)=>{
 let valid=true;cleanup(()=>{valid=false});error.value=''
 try{const data=await timerRequest<Stats>(p.request,'/stats?day='+encodeURIComponent(p.day));if(valid)stats.value=data}
 catch(e){if(valid){stats.value=undefined;error.value=String(e)}}
},{immediate:true})
</script>
<template><section class="time-summary" aria-label="任务用时"><small v-if="error">{{error}}</small><template v-if="stats"><div><span>{{review?'当日':'今日'}}有效用时 <b>{{duration(stats.day)}}</b></span><span v-if="!review">本周 <b>{{duration(stats.week)}}</b></span><span v-if="!review">本月 <b>{{duration(stats.month)}}</b></span></div><template v-if="review"><button v-for="item in stats.items" :key="item.task_id" @click="$emit('open',item.record_id)">{{item.title}} · {{duration(item.seconds)}} ↗</button></template><details v-else><summary>按日查看</summary><p v-for="(sec,date) in stats.days" :key="date">{{date}} · {{duration(sec)}}</p></details></template></section></template>
<style scoped>.time-summary{font-size:13px;padding:8px 0;color:var(--zh-text);font-variant-numeric:tabular-nums}.time-summary div{display:flex;flex-wrap:wrap;gap:6px 18px}.time-summary b{font-weight:600}.time-summary summary,.time-summary button{cursor:pointer}.time-summary details{margin-top:5px}</style>
