<script setup>
import {ref,onMounted,onUnmounted} from 'vue'
import {vault} from './store.js'
const hosts=ref([])
async function discover(){running.value=true;try{hosts.value=(await vault.lan({op:'discover'})).hosts;msg.value=hosts.value.length?'已发现电脑，请从目标电脑取得配对串。':'未发现电脑，仍可使用配对串手动连接。'}catch(e){msg.value=e.message}finally{running.value=false}}
const emit=defineEmits(['changed'])
const info=ref({pending:0}),invite=ref(''),running=ref(false),msg=ref('')
async function action(op,extra={}){
 if(running.value)return
 running.value=true;msg.value=''
 try{info.value=await vault.lan({op,...extra});if(op==='pair')invite.value=''
 if(op==='exchange'){emit('changed');msg.value=info.value.pending?'仍有待发送内容，可继续同步':'已完成本轮同步'}
 }catch(e){msg.value=e.message||'连接失败，请检查同一 Wi-Fi 和电脑同步窗口，再重试。'}finally{running.value=false}
}
const conflictIds=ref([]),selected=ref(null),merged=ref('')
async function conflicts(id,choice){
 if(running.value)return
 running.value=true
 try{
   if(choice){
     if(!confirm('将所选版本作为同步结果？'))return
     await vault.lan({op:'conflicts',id,choice,version:selected.value.version,text:merged.value})
     selected.value=null
     msg.value='已处理，点击立即同步接收结果'
   }
   if(id&&!choice){
     const r=await vault.lan({op:'conflicts',id});selected.value=r;merged.value=r.current?.body??r.current?.title??''
   }else{
     conflictIds.value=(await vault.lan({op:'conflicts'})).items
     if(!conflictIds.value.length)msg.value='没有待处理的冲突'
   }
 }catch(e){msg.value=e.message}finally{running.value=false}
}
function pair(){if(confirm('仅将合成测试资料与此电脑配对？首次同步会交换测试库中的所有笔记正文。'))action('pair',{invite:invite.value})}
onMounted(()=>action('status'))
</script>
<template><section><p>将电脑和手机连到同一 Wi-Fi，在电脑测试版中允许配对。</p><fieldset :disabled="running" style="border:0;padding:0"><template v-if="!info.peer"><button @click="discover">查找局域网电脑</button><p v-for="h in hosts">{{h}}</p><label>电脑配对串<textarea v-model.trim="invite" rows="3" autocapitalize="off" autocomplete="off" placeholder="粘贴 ZH1 开头的完整配对串"/></label><button class="primary" :disabled="!invite" @click="pair">确认配对</button></template>
<template v-else><h3>{{info.peer}}</h3><p>待发送 {{info.pending}} 条 · {{Number(info.last)?new Date(Number(info.last)).toLocaleString():'尚未完成首次同步'}}</p><button class="primary" @click="action('exchange')">立即同步</button><label><input type="checkbox" style="width:22px" :checked="info.auto" @change="action('auto',{value:$event.target.checked})">前台闲置时自动同步</label><button @click="action('forget')">解除两端配对</button><button @click="conflicts()">查看本机冲突</button>
<div v-for="(id,i) in conflictIds" :key="id"><button @click="conflicts(id)">比较修改 {{i+1}}</button></div>
<section v-if="selected"><details open><summary>电脑当前版本</summary><pre>{{JSON.stringify(selected.current,null,2)}}</pre></details><details open><summary>本机提交版本</summary><pre>{{JSON.stringify(selected.incoming,null,2)}}</pre></details>
<template v-if="!['active','run','handoff'].includes(selected.kind)"><button v-if="selected.current" @click="conflicts(selected.id,'current')">保留电脑版本</button><button @click="conflicts(selected.id,'incoming')">保留本机版本</button><template v-if="selected.current && ['note','review','task'].includes(selected.kind)"><label>手动合并<textarea v-model="merged"/></label><button @click="conflicts(selected.id,'merge')">确认合并</button></template></template><p v-else>执行区间已分别保留，请核对两台设备的执行记录。</p></section>
<p>{{info.transfer}} {{info.notice}}</p></template></fieldset><p role="status">{{running?'正在处理…':msg}}</p><details v-if="info.history?.length"><summary>最近同步记录</summary><p v-for="h in info.history" :key="h.at">{{new Date(h.at).toLocaleString()}} · {{h.ok?'成功':'未完成，可重试'}}</p></details><small>同步范围：笔记、附件、历史版本、任务、执行区间和每日回顾。可以在此查看本机提交的冲突。</small></section></template>

<style scoped>pre{white-space:pre-wrap;overflow-wrap:anywhere;max-height:30dvh;overflow:auto}</style>
