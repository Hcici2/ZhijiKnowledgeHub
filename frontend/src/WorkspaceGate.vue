<script setup lang="ts">
import {onMounted,onUnmounted,ref,reactive,watch,nextTick} from 'vue'
const props=defineProps<{bridge?:(data:any)=>Promise<any>}>()
const ctx=reactive({uid:'',name:'',device:'',ticket:'',status:'本地模式',open:show,wake:()=>schedule(),busy:()=>false,refresh:async()=>{}})
const active=ref(false),modal=ref(false),working=ref(false),err=ref(''),name=ref(''),password=ref('')
const devices=ref<any[]>([]),conflicts=ref<string[]>([]),detail=ref<any>(null),merge=ref('')
const pending=ref<number|null>(null), lastConfirmed=ref('')
const cover=ref<HTMLElement>()
watch(modal,async visible=>{
  if(props.bridge)return
  const app=document.getElementById('app')
  if(app)app.inert=visible
  if(!visible){password.value='';return}
  await nextTick()
  cover.value?.focus({preventScroll:true})
})
let timer=0,wait=false,busy=false,again=false,backoff=900,stopped=false,dirty=false
const raw=window.fetch.bind(window)
async function api(op:string,payload:any={}){
  const request={op,payload,uid:ctx.uid,ticket:ctx.ticket}
  const r=props.bridge?await props.bridge(request):await (await raw('/api/workspace',{method:'POST',headers:{'Content-Type':'application/json','X-Zhiji-Workspace':'1'},body:JSON.stringify(request)})).json()
  if(r.error||r.detail)throw Error(r.error||'unavailable')
  return r
}
function show(){
  if(ctx.busy()){alert('请先保存当前修改。');return}
  modal.value=true;err.value=''
  if(ctx.uid)void api('devices').then(r=>devices.value=r.items).catch(()=>err.value='暂时无法获取设备，请稍后重试。')
}
async function change(op:string){
  if(working.value||ctx.busy())return
  working.value=true;err.value=''
  try{
    if(op==='local'){localStorage.setItem('profile-choice','local');location.reload();return}
    stopped=true
    await api(op,op==='login'?{name:name.value.trim(),password:password.value}:{})
    location.reload()
  }catch(e:any){
    stopped=false;working.value=false;password.value=''
    err.value=e.message==='auth'?'账号或密码不正确':'未能切换账号，请检查服务后重试。'
    schedule()
  }
}
async function act(op:string,payload:any){
  if(working.value)return
  working.value=true
  try{
    const r=await api(op,payload)
    if(op==='revoke')devices.value=r.items
    else if(payload.choice){detail.value=null;schedule()}
    else {detail.value=r;merge.value=r.incoming.body||r.incoming.title||''}
  }catch{err.value='操作未完成，请重新检查版本或网络。'}
  finally{working.value=false}
}
function schedule(ms=100){
  if(!ctx.uid||stopped||document.hidden)return
  if(busy){again=true;return}
  clearTimeout(timer);timer=window.setTimeout(exchange,ms)
}
function retry(e:any){
  if(e.message==='auth'){ctx.status='授权失效 · 请退出重登';return}
  ctx.status=navigator.onLine?'同步失败 · 将重试':'离线待同步'
  schedule(backoff);backoff=Math.min(30000,backoff*2)
}
async function listen(){
  if(wait||document.hidden||stopped)return
  wait=true
  try{
    const r=await api('wait')
    wait=false
    if(r.changed||ctx.status.includes('失败')||ctx.status.includes('离线'))schedule(0)
    else void listen()
  }catch(e){wait=false;if(!busy)retry(e)}
}
async function exchange(){
  if(stopped||document.hidden||busy)return
  if(ctx.busy()){ctx.status='编辑中 · 暂缓刷新';schedule(900);return}
  busy=true;again=false;ctx.status='正在同步'
  try{
    const r=await api('sync')
    if(!props.bridge && (!Number.isSafeInteger(r.pending)||r.pending<0||!Array.isArray(r.conflicts)))throw Error('invalid sync response')
    pending.value=r.pending
    conflicts.value=r.conflicts
    dirty=dirty||!!r.applied
    if(dirty&&!ctx.busy()){await ctx.refresh();dirty=false}
    ctx.status=conflicts.value.length?'存在冲突 '+conflicts.value.length:r.pending||again?'本地已保存 · 待同步':dirty?'等待刷新':'已同步'
    if(ctx.status==='已同步')lastConfirmed.value=new Date().toLocaleString('zh-CN')
    backoff=900;busy=false
    if(r.pending||again||dirty)schedule(dirty?900:80)
    else void listen()
  }catch(e){busy=false;dirty=true;retry(e)}
}
function namespaced(uid:string){
  const prefix='profile:'+uid+':'
  for(const key of ['localStorage','sessionStorage']){
    const store=(window as any)[key] as Storage
    const keys=()=>Object.keys(store).filter(k=>k.startsWith(prefix))
    const view={getItem:(k:string)=>store.getItem(prefix+k),setItem:(k:string,v:string)=>store.setItem(prefix+k,v),
      removeItem:(k:string)=>store.removeItem(prefix+k),key:(n:number)=>keys()[n]?.slice(prefix.length)??null,
      get length(){return keys().length},clear:()=>keys().forEach(k=>store.removeItem(k))}
    Object.defineProperty(window,key,{value:view,configurable:true})
  }
}
function wake(){if(!document.hidden)schedule(0)}
onMounted(async()=>{
  // The desktop exit guard is installed by App only after a space is open.
  if(!props.bridge && !active.value)
    (window as any).zhijiDesktopDirty=()=>working.value || !!password.value
  try{
    const state=await api('load')
    if(state.uid){
      localStorage.removeItem('profile-choice')
      Object.assign(ctx,state,{status:'正在连接'})
      namespaced(state.uid)
      if(!props.bridge)window.fetch=async(input,init)=>{
        const url=new URL(input instanceof Request?input.url:String(input),location.href)
        if(url.origin!==location.origin||!url.pathname.startsWith('/api/'))return raw(input,init)
        const headers=new Headers(init?.headers||(input instanceof Request?input.headers:undefined))
        headers.set('X-Zhiji-Ticket',ctx.ticket)
        const result=await raw(input,{...init,headers})
        if(result.ok&&init?.method&&!['GET','HEAD'].includes(init.method.toUpperCase())){
          ctx.status='本地已保存';pending.value=null;schedule()
        }
        return result
      }
    }
    ;(window as any).zhWorkspace=ctx
    active.value=!!ctx.uid||localStorage.getItem('profile-choice')==='local'
    modal.value=!active.value
    window.addEventListener('online',wake)
    document.addEventListener('visibilitychange',wake)
    schedule(350)
  }catch{err.value='本机资料库未打开，请关闭后重试。';modal.value=true}
})
onUnmounted(()=>{if(!props.bridge)document.getElementById('app')?.removeAttribute('inert');stopped=true;clearTimeout(timer);window.removeEventListener('online',wake);document.removeEventListener('visibilitychange',wake)})
</script>
<template>
<slot v-if="active"/>
<Teleport to="body">
<div v-if="modal" ref="cover" tabindex="-1" class="hub-cover" @keydown.esc.stop="active&&(modal=false)">
<section role="dialog" aria-label="账号与同步" aria-modal="true" class="hub-panel">
<div class="top"><strong>知己 · {{ctx.uid?'账号与同步':'登录'}}</strong><button v-if="active" @click="modal=false">返回</button></div>
<p v-if="err" role="alert">{{err}}</p>
<form v-if="!ctx.uid" @submit.prevent="change('login')">
<h2>在设备间继续记录</h2>
<p>登录后自动同步账号资料。本机已有内容不会上传。</p>
<label>账号<input v-model="name" autocomplete="off" required/></label>
<label>密码<input v-model="password" type="password" autocomplete="off" required/></label>
<button class="primary" :disabled="working">登录并打开知识库</button>
<button v-if="!active" type="button" :disabled="working" @click="change('local')">仅在本机使用</button>
</form>
<template v-else>
<h2>{{ctx.name}}</h2><p role="status">{{ctx.status}}</p>
<p v-if="!bridge">本次打开后最近同步成功 · {{lastConfirmed||'尚未确认'}}<br>最近核对待发送 · {{pending??'未知'}}</p>
<div v-if="conflicts.length"><strong>待处理冲突</strong>
<button v-for="(id,i) in conflicts" :key="id" @click="act('conflicts',{id})">比较版本 {{i+1}}</button>
<div v-if="detail"><p>当前版本 · {{detail.current?.title||detail.current?.day||'记录'}} {{detail.current?.body}}</p>
<p>传入版本 · {{detail.incoming.title||detail.incoming.day||'记录'}} {{detail.incoming.body}}</p>
<template v-if="['note','review','task'].includes(detail.kind)">
<textarea v-model="merge" aria-label="合并内容"/>
<button v-for="(label,key) in {current:'保留当前',incoming:'使用传入',merge:'采用合并内容'}" :key="key" :disabled="working" @click="act('conflicts',{id:detail.id,version:detail.version,choice:key,text:merge})">{{label}}</button>
</template><p v-else>此类冲突已保留，暂不支持在这里裁决。</p></div></div>
<strong>已授权设备</strong>
<div class="device" v-for="d in devices" :key="d.device"><span>{{d.label}} · {{new Date(d.created*1000).toLocaleString()}}</span>
<button v-if="d.device!==ctx.device" @click="act('revoke',{device:d.device})">撤销授权</button><small v-else>本机</small></div>
<p>退出会保留本机数据和未发送的更改。请重新登录同一个账号继续同步。</p>
<button @click="schedule(0)">立即同步</button><button :disabled="working" @click="change('logout')">退出账号</button>
</template>
</section></div>
</Teleport>
</template>
<style scoped>
.hub-cover{position:fixed;inset:0;z-index:50000;background:#edf2ef;display:grid;place-items:center;padding:20px;overflow:auto;color:#213c32;font:15px/1.65 system-ui,sans-serif}
.hub-panel{width:min(100%,420px);padding:24px;box-sizing:border-box;border-radius:16px;background:#fff;max-height:88dvh;overflow:auto;overflow-wrap:anywhere}
.top,.device{display:flex;justify-content:space-between;align-items:center;gap:8px;border-bottom:1px solid #dce4de;padding:10px 0}
.hub-panel h2{font-size:23px;margin:20px 0 8px}
.hub-panel p{color:#536860;font-size:14px;white-space:pre-wrap}
.hub-panel input,.hub-panel button,.hub-panel textarea{font:inherit;min-height:44px;box-sizing:border-box;color:inherit;background:white;border:1px solid #c6d4cc;border-radius:9px;padding:8px 12px;margin:5px 4px 10px 0;width:auto;cursor:pointer}
.hub-panel form button,.hub-panel input,.hub-panel textarea{display:block;width:100%}
.hub-panel button.primary{background:#31624f;color:white}
.hub-panel [role=alert]{color:#993d21}
</style>