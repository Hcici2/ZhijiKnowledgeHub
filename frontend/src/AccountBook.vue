<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { blank, receive, type Book, type Note, type Edit } from './accountBook'
const props=defineProps<{bridge?:(request:any)=>Promise<any>}>()
const visible=ref(false), busy=ref(false), online=ref(false)
const uid=ref(''),name=ref(''),password=ref(''),status=ref(''),error=ref('')
const book=ref<Book>(blank()),draft=ref<Edit|null>(null)
const list=computed(()=>{
  const notes={...book.value.notes}
  for(const p of book.value.queue)notes[p.doc.id]={seq:p.base,doc:p.doc}
  return Object.values(notes).sort((a,b)=>b.doc.updated-a.doc.updated)
})
let generation=0,rev=0,running=false,waiting=false,delay=1000,timer=0,dead=false
let writes=Promise.resolve()
async function request(op:string,extra:any={}){
  const data={op,uid:uid.value,...extra}
  const r=props.bridge?await props.bridge(data):await (await fetch('/api/account',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})).json()
  if(r.error||r.detail)throw Error(r.error||'session')
  return r
}
function change(fn:(next:Book)=>void){
  const epoch=generation
  const write=writes.then(async()=>{
    if(epoch!==generation)throw Error('stale')
    const next:Book=JSON.parse(JSON.stringify(book.value))
    fn(next)
    const saved=await request('store',{rev,book:next})
    if(epoch!==generation)throw Error('stale')
    book.value=next;rev=saved.rev
  })
  writes=write.catch(()=>{})
  return write
}
function schedule(ms=0){
  clearTimeout(timer)
  if(!dead&&uid.value&&!document.hidden)timer=window.setTimeout(sync,ms)
}
function retry(e:any){
  online.value=false
  status.value=e.message==='auth'?'登录已过期，请退出后重新登录':e.message==='stale'?'本机状态已变，请重新打开':e.message==='invalid'?'同步失败，请检查内容':book.value.queue.length?'离线待同步':'同步失败 · 等待重连'
  if(!['auth','stale','invalid'].includes(e.message)){
    schedule(delay);delay=Math.min(30000,delay*2)
  }
}
async function listen(){
  if(dead||!uid.value||waiting||document.hidden)return
  const epoch=generation
  waiting=true
  try{
    const r=await request('wait',{payload:{checkpoint:book.value.cp}})
    if(epoch!==generation)return
    waiting=false
    if(r.changed||!online.value)schedule()
    else void listen()
  }catch(e){
    if(epoch===generation){waiting=false;if(!running)retry(e)}
  }
}
async function sync(){
  if(!uid.value||running||dead||document.hidden)return
  const epoch=generation
  running=true;status.value='正在同步'
  try{
    do{
      const {queue,cp}=book.value
      const r=await request('exchange',{payload:{checkpoint:cp,push:queue[0]}})
      if(epoch!==generation)return
      if(r.receipt||r.changes.length||!book.value.last)await change(next=>receive(next,r))
      if(!r.more&&!book.value.queue.length)break
    }while(epoch===generation&&!dead)
    if(epoch!==generation)return
    delay=1000;online.value=true;status.value='已同步'
    void listen()
  }catch(e){if(epoch===generation)retry(e)}
  finally{if(epoch===generation)running=false}
}
function reset(){
  generation++;waiting=false;running=false;clearTimeout(timer)
  draft.value=null;book.value=blank();name.value='';uid.value='';rev=0
  status.value='';error.value='';online.value=false;password.value=''
}
async function session(op:'login'|'logout'|'load'){
  if(busy.value||draft.value)return
  busy.value=true;error.value=''
  try{
    if(op==='logout'){
      generation++;clearTimeout(timer);await writes
      await request('logout');reset();return
    }
    const r=await request(op,op==='login'?{payload:{name:name.value.trim(),password:password.value}}:{})
    if(!r.uid||dead)return
    reset();uid.value=r.uid;name.value=r.name;rev=r.rev
    book.value={...blank(),...r.book}
    try{draft.value=JSON.parse(localStorage.getItem(key())||'null')}catch{error.value='无法恢复本机草稿'}
    visible.value=op==='login'||localStorage.getItem('account-open')==='1'
    schedule()
  }catch(e:any){
    error.value=e.message==='auth'?'账号或密码不正确':e.message==='disabled'?'此构建未配置测试服务':'无法访问账号服务或本机空间，请重试'
    if(op==='logout'){running=false;waiting=false;schedule()}
  }finally{busy.value=false;password.value=''}
}
function key(){return 'account-draft/'+uid.value}
function cache(){
  try{localStorage.setItem(key(),JSON.stringify(draft.value));error.value=''}
  catch{error.value='草稿暂存失败，请勿关闭'}
}
function edit(doc?:Note,seq=0,conflict?:string){
  const now=Date.now()
  const next=doc?{...doc}:{id:crypto.randomUUID(),created:now,updated:now,body:'',title:'',tags:'',category:'',deleted:0,files:[]}
  if(conflict){next.id=crypto.randomUUID();next.title=('副本 · '+next.title).slice(0,200)}
  draft.value={doc:next,base:seq,conflict,previous:book.value.queue.filter(p=>p.doc.id===next.id).slice(-1)[0]?.op}
}
function clear(){
  draft.value=null
  try{localStorage.removeItem(key())}catch{error.value='本机草稿未清除'}
}
async function save(){
  if(!draft.value||busy.value)return
  const {doc,base,conflict,previous}=draft.value
  busy.value=true;error.value=''
  try{
    await change(next=>{
      const op=crypto.randomUUID()
      const effective=previous?next.receipts[previous]??base:base
      next.queue.push({op,base:effective,doc:{...doc,updated:Date.now()}})
      if(conflict)next.conflicts=next.conflicts.filter(c=>c.op!==conflict)
    })
    clear();status.value='本地已保存';schedule()
  }catch{error.value='本地保存失败，已保留编辑内容，请重试'}
  finally{busy.value=false}
}
function back(){
  if(!visible.value)return false
  if(busy.value)return true
  if(draft.value){
    if(confirm('放弃这次编辑？'))clear()
  }else{visible.value=false;password.value='';localStorage.removeItem('account-open')}
  return true
}
function open(){visible.value=true;localStorage.setItem('account-open','1')}
function resume(){if(!document.hidden)schedule()}
onMounted(()=>{void session('load');document.addEventListener('visibilitychange',resume);window.addEventListener('online',resume)})
onUnmounted(()=>{dead=true;reset();document.removeEventListener('visibilitychange',resume);window.removeEventListener('online',resume)})
defineExpose({back,open})
</script>
<template>
<Teleport to="body">
<div v-if="visible" class="account-space" role="dialog" aria-label="账号笔记" aria-modal="true" @keydown.esc.stop.prevent="back">
<div class="sheet">
<div class="actions">
<button :disabled="busy" @click="back">{{draft?'取消':'返回'}}</button>
<strong>账号笔记</strong>
<button v-if="draft" class="solid" :disabled="busy||!draft.doc.body.trim()" @click="save">保存</button>
<button v-else-if="uid" class="solid" :disabled="busy" @click="edit()">新建笔记</button>
</div>
<p v-if="error" role="alert">{{error}}</p>
<form v-if="!uid" @submit.prevent="session('login')">
<h2>登录测试账号</h2>
<p>此空间独立保存，仅同步在这里创建的笔记。原知识库仍留在本机。</p>
<label>账号<input v-model="name" autocomplete="off" required placeholder="测试账号" /></label>
<label>密码<input v-model="password" autocomplete="off" type="password" required /></label>
<button :disabled="busy" class="solid">{{busy?'正在连接…':'登录账号'}}</button>
<button type="button" v-if="error" @click="session('load')">重读本机</button>
</form>
<template v-else>
<div class="line"><b>{{name}}</b><span role="status">{{status}} {{book.queue.length?'· 待发 '+book.queue.length:''}}</span>
<button v-if="!draft" :disabled="busy" @click="session('logout')">退出账号</button></div>
<template v-if="draft">
<input class="headline" aria-label="笔记标题" maxlength="200" v-model="draft.doc.title" :disabled="busy" @input="cache" placeholder="标题"/>
<textarea aria-label="笔记正文" :disabled="busy" maxlength="10000" v-model="draft.doc.body" @input="cache" placeholder="写下你的想法…" />
</template>
<template v-else>
<div v-for="c in book.conflicts" :key="c.op" class="conflict">
<b>存在冲突 · 你的编辑已保留</b>
<p>当前版本 · {{book.notes[c.doc.id]?.doc.title}} {{book.notes[c.doc.id]?.doc.body}}</p>
<p>你的版本 · {{c.doc.title}} {{c.doc.body}}</p>
<button @click="edit(c.doc,0,c.op)">另存为笔记</button></div>
<p v-if="!list.length">{{online?'还没有账号笔记，点击新建笔记开始。':'本机暂无账号笔记'}}</p>
<button class="item" v-for="n in list" :key="n.doc.id" @click="edit(n.doc,n.seq)">
<strong>{{n.doc.title||'未命名笔记'}}</strong><span>{{n.doc.body}}</span>
<small>{{new Date(n.doc.updated).toLocaleString('zh-CN')}}</small>
</button>
<p v-if="book.queue.length">更改保留在本机，退出后请用同一账号登录继续发送。</p>
</template>
</template>
</div></div></Teleport>
</template>
<style scoped>
.account-space{position:fixed;inset:0;z-index:10000;background:#f6f8f6;color:#233a33;overflow:auto;overscroll-behavior:contain;font:16px/1.65 system-ui,sans-serif;padding:env(safe-area-inset-top) 0 env(safe-area-inset-bottom)}
.sheet{margin:auto;max-width:720px;padding:0 18px 36px}
.actions,.line{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding:10px 0;border-bottom:1px solid #dce4e0}
.actions{position:sticky;top:0;background:#f6f8f6;z-index:1}
.line,.sheet p,small{font-size:13px;color:#496459}
.sheet button,.sheet input,.sheet textarea{font:inherit;color:inherit;border-radius:9px;min-height:44px;box-sizing:border-box;background:white;border:1px solid #cbd9d1;padding:8px 12px;width:auto}
.sheet button{font-size:14px;cursor:pointer}
.sheet button.solid{background:#306150;color:white;border:0}
.sheet button:disabled{opacity:.55}
.sheet form{max-width:390px;margin:8vh auto}
.sheet input,.sheet textarea{width:100%;display:block;margin:6px 0 18px}
.sheet textarea{height:55dvh;line-height:1.8}
.sheet .headline{font-size:22px;font-weight:600;margin-top:20px}
.sheet .item{display:grid;gap:4px;width:100%;text-align:left;background:transparent;border:0;border-bottom:1px solid #dce4e0;border-radius:0;padding:16px 4px;overflow-wrap:anywhere;white-space:normal;font-size:16px}
.sheet .item:hover{background:#ebf0ed}
.item span{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;font-size:14px}
.conflict,.sheet [role=alert]{color:#853814;background:#fff4ea;padding:14px;overflow-wrap:anywhere;white-space:pre-wrap}
</style>
