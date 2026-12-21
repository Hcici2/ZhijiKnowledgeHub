<script setup>
const workspace=window.zhWorkspace

import { watch, computed, onMounted, onUnmounted, ref } from 'vue'
import { accountPages,openStore,writeNotes,exportNotes,importNew,tagList,selectNotes,sharedFilter,native } from './store.js'
import { changedLines } from './deskTime.js'
import { draftKey, useNoteDraft } from './noteDraft.js'
import { createSyncCoordinator } from './syncCoordinator.js'
import SyncCenter from "./SyncCenter.vue"
import TimeDesk from './TimeDesk.vue'
import Writer from './Writer.vue'
import MatchText from './MatchText.vue'
import { vault } from './store.js'
import './mobile.css'

const notes=ref([]), shared=ref([]), page=ref('知识库'), current=ref('')
const query=ref(''), category=ref(''), tag=ref(''), order=ref('最近修改'), filters=ref(false)
const version=ref(''), ready=ref(false), busy=ref(false), message=ref(''), searchInput=ref(null)
const term=ref(''), replacement=ref(''), kind=ref('分类')
const writer=ref(null), revisions=ref([]), revision=ref(null), locked=ref(false)
async function documents(op,extra={}){
  await run(async()=>{
    const raw=['backup','restore'].includes(op) ? localStorage.getItem(draftKey)||'' : ''
    const state=await vault.choose({op,uid:workspace?.uid,id:current.value,draft:raw,...extra})
    notes.value=workspace?.uid?await accountPages(workspace.uid,-1,current.value):state.notes
    shared.value=state.shared||[]
    if(op==='loose'){message.value='附件已保存在本机';workspace.wake();return}
    if(state.draft && op==='restore')await restoreDraft(state.draft)
    if(op==='attach'||op==='restore')notifyDataChanged('attachment')
    if(!state.draft || op!=='restore')message.value=op==='restore'?'资料已合并恢复':op==='backup'?'完整备份已导出':op==='attach'?'已添加附件':'附件已导出'
  })
}
function historyView(){run(async()=>{
  revisions.value=(await vault.history({id:current.value})).rows
  revision.value=null;go('历史版本')
})}
function applyVersion(r){
  if(confirm('恢复此版本？当前内容将保留为历史版本。'))run(async()=>{
    await persist([{...r.document,updated:Date.now()}]);go('阅读')
  })
}
function toggleLock(){run(async()=>{locked.value=(await vault.lockSetting({enabled:!locked.value})).enabled})}
function collectUnused(){
 if(confirm('仅清理当前笔记、回收站和全部历史版本均未引用的附件原件？'))run(async()=>{
     const r=await vault.collectUnused();message.value='已清理 '+r.count+' 个无引用附件'
 })
}
const taskNote=ref('')
function relatedTasks(){go('任务');taskNote.value=current.value}
let checkpoint=-1
function mergeNotes(changes){
  const incoming=new Map(changes.map(n=>[n.id,n]))
  const next=notes.value.map(n=>{
    const changed=incoming.get(n.id)
    incoming.delete(n.id)
    return changed||n
  })
  notes.value=[...next,...incoming.values()]
}
async function reloadNotes(){
  const state=await vault.read()
  if(workspace?.uid){
    mergeNotes(await accountPages(workspace.uid,checkpoint,current.value))
    checkpoint=state.checkpoint
  }else notes.value=state.notes
  shared.value=state.shared||[]
  if(deskPage.value && !deskPage.value.isEditing?.())deskPage.value.refresh?.()
}
const syncStatus=ref(null)
const syncCoordinator=createSyncCoordinator({
  readStatus:()=>vault.lan({op:'status'}),
  runExchange:reason=>vault.lan({op:'exchange',reason}),
  hasActiveDraft:()=>Boolean(draft.value || deskPage.value?.isEditing?.()),
  isHidden:()=>typeof document!=='undefined'&&document.hidden,
  onStatus:st=>{syncStatus.value=st},
  onSynced:async()=>{await reloadNotes()},
  onError:(info,reason,manual)=>{
    if(!manual && (info.revoked || info.message.includes('Wi-Fi'))){
      message.value=info.message
    }
  }
})
function notifyDataChanged(kind){if(workspace?.uid){workspace.status='本地已保存';workspace.wake();return}if(native)syncCoordinator.notifyLocalChange(kind)}
function handleOnline(){if(!workspace?.uid&&native&&ready.value)syncCoordinator.notifyNetworkAvailable()}
function handleVisibility(){if(!workspace?.uid&&native&&ready.value&&!document.hidden)syncCoordinator.notifyForeground()}
let lanListenerHandle=null
onMounted(()=>{
  window.addEventListener('online',handleOnline)
  document.addEventListener('visibilitychange',handleVisibility)
  if(!workspace?.uid&&native && typeof vault.addListener==='function'){
    Promise.resolve(vault.addListener('lanTrigger',ev=>{
      if(!ready.value)return
      if(ev?.reason==='progress')return syncCoordinator.progress(ev)
      if(ev?.reason==='foreground')syncCoordinator.notifyForeground()
      else syncCoordinator.notifyNetworkAvailable()
    })).then(h=>{lanListenerHandle=h}).catch(()=>{})
  }
})
onUnmounted(()=>{
  syncCoordinator.destroy()
  window.removeEventListener('online',handleOnline)
  document.removeEventListener('visibilitychange',handleVisibility)
  lanListenerHandle?.remove?.()
})
const deskPage=ref(null), password=ref('')
async function secureArchive(op){
 const secret=password.value;password.value=''
 await documents(op,{password:secret})
}
const { draft, draftState, begin, recover, discard, commit } = useNoteDraft({ message })
const note=computed(()=>notes.value.find(n=>n.id===current.value))
const active=computed(()=>notes.value.filter(n=>!n.deleted))
const trash=computed(()=>notes.value.filter(n=>n.deleted).sort((a,b)=>b.deleted-a.deleted))
const standalone=computed(()=>shared.value.filter(d=>d.kind==='file'&&!d.deleted&&!d.linked).map(d=>d.document.files[0]))
const sharedCategories=computed(()=>shared.value.filter(s=>s.kind==='category'&&!s.deleted&&s.value?.name).map(s=>String(s.value.name).trim()).filter(Boolean))
const sharedTemplates=computed(()=>shared.value.filter(s=>s.kind==='template'&&!s.deleted&&s.value?.name).map(s=>({
  id:s.id,name:String(s.value.name),content:String(s.value.content||''),category:String(s.value.category||''),
  tags:Array.isArray(s.value.tags)?s.value.tags.join('，'):String(s.value.tags||'')
})))
const sharedSearches=computed(()=>shared.value.filter(s=>s.kind==='setting'&&!s.deleted&&s.value?.name))
function useSharedSearch(event) {
  const select=event.target
  const saved=sharedSearches.value.find(s=>String(s.id)===select.value)
  select.value=''
  if (!saved) return
  try {
    const next=sharedFilter(saved.value)
    query.value=next.query
    category.value=next.category
    tag.value=next.tag
    message.value='已按手机搜索规则应用，保留当前排序。'
  } catch (e) {message.value=e.message}
}
const categories=computed(()=>[...new Set([...active.value.map(n=>n.category).filter(Boolean),...sharedCategories.value])].sort())
const tags=computed(()=>[...new Set(active.value.flatMap(n=>tagList(n.tags)))].sort())
const matches=ref(null),limit=ref(48)
watch([query,notes,tag,category,order],([term],_,invalidate)=>{
  limit.value=48
  matches.value=null
  if(!workspace?.uid||!term.trim()||!notes.value.some(n=>n._brief))return
  let valid=true
  const delay=setTimeout(async()=>{
    try{
      const ids=await accountPages(workspace.uid,-1,'',term,()=>valid)
      if(valid)matches.value=new Set(ids)
    }catch{if(valid)message.value='全文检索失败，请重试'}
  },160)
  invalidate(()=>{valid=false;clearTimeout(delay)})
})
const results=computed(()=>{
  const rows=selectNotes(matches.value?notes.value.filter(n=>matches.value.has(n.id)):notes.value,matches.value?'':query.value,category.value,tag.value,order.value)
  return workspace?.uid?rows.sort((a,b)=>Number(!!b.pinned)-Number(!!a.pinned)):rows
})
const heading=computed(()=>page.value==='知识库'?'我的知识库':page.value)
const date=t=>new Date(t).toLocaleDateString('zh-CN',{month:'short',day:'numeric'})
const fullDate=t=>new Date(t).toLocaleString('zh-CN')
function go(to) {
  if (page.value !== to) {
    if (deskPage.value && !deskPage.value.leave()) return false
    if (draft.value && (busy.value || !discard())) return false
  }
  taskNote.value=''
  page.value=to
  message.value=''
  return true
}
function clear(){query.value='';tag.value='';category.value=''}
async function full(n){
  if(!n?._brief)return n
  const result=await vault.page({uid:workspace.uid,single:n.id})
  if(result.note.id!==n.id)throw Error('请重新打开笔记')
  return result.note
}
function read(n){
  if(n._brief)return run(async()=>{const item=await full(n);mergeNotes([item]);if(go('阅读'))current.value=n.id})
  if(go('阅读'))current.value=n.id
}
function recoverTrash(n){
  return run(async()=>{
    const item=await full(n)
    if(!item.deleted)throw Error('此笔记已恢复')
    await persist([{...item,deleted:0,updated:Date.now()}],[item])
  })
}
function edit(n) {
  if (!ready.value || busy.value || draft.value || !go(n?'编辑笔记':'新建笔记')) return
  begin(n)
}
async function restoreDraft(incoming) {
  try {
    let raw = localStorage.getItem(draftKey)
    if (incoming && (!raw || raw === incoming)) {
      localStorage.setItem(draftKey, incoming)
      raw = incoming
      await vault.draftReceived({draft:incoming})
    }
    if(raw&&workspace?.uid){
      const id=JSON.parse(raw).id
      const cached=notes.value.find(n=>n.id===id)
      if(cached?._brief)mergeNotes([await full(cached)])
    }
    if (recover(raw, notes.value)) {
      const old = notes.value.find(n => n.id === draft.value.id)
      current.value = old?.id || ''
      page.value = old ? '编辑笔记' : '新建笔记'
    }
    if (incoming && raw !== incoming) message.value='已保留两份草稿。请先处理本机草稿，再重开应用恢复备份草稿。'
  } catch {
    message.value='草稿读取失败，原暂存内容未清除。请检查存储空间并重开应用。'
  }
}
function cancel() {
  if (go(note.value?'阅读':'知识库') && native&&!workspace?.uid) void syncCoordinator.notifyDraftClosed()
}
const syncPage=ref(null)
if(workspace){
  workspace.busy=()=>!ready.value||busy.value||!!draft.value||!!deskPage.value?.isEditing?.()
  workspace.refresh=reloadNotes
}
function back(){
  if(document.querySelector('.hub-cover')){
    document.querySelector('.hub-cover .top button')?.click()
    return true
  }
  if(syncPage.value?.back())return true
  if(busy.value)return true
  if(writer.value?.close())return true
  if(page.value==='历史版本'){if(revision.value)revision.value=null;else go('阅读');return true}
  if(draft.value)cancel()
  else if(page.value==='知识库'){if(filters.value)filters.value=false;else return false}
  else if(['回收站','分类与标签','设备与同步'].includes(page.value))go('设置')
  else go('知识库')
  return true
}
onMounted(async()=>{
  window.zhijiBack=back
  try{
    const state=await openStore()
    if(workspace?.uid){
      notes.value=await accountPages(workspace.uid)
      checkpoint=state.checkpoint
    }else notes.value=state.notes
    shared.value=state.shared||[];version.value=state.build ? state.version+' · '+state.build : state.version
    if(native){
      try{const timerState=await vault.desk({op:"read"});if(timerState.due)message.value="有任务或计时已到提醒时间，请在任务页查看。"}catch{message.value="任务提醒暂未刷新，可到任务页重试。"}
      locked.value=(await vault.lockSetting({})).enabled
    }
    await restoreDraft(state.draft)
    ready.value=true
    if(!workspace?.uid&&native)void syncCoordinator.trigger({reason:'startup',manual:false})
  }catch(e){message.value='初始化失败，旧笔记已保留。'+e.message}
})
onUnmounted(()=>{delete window.zhijiBack})
async function run(fn){
  if(busy.value||!ready.value)return
  busy.value=true;message.value=''
  try{await fn()}catch(e){message.value=e.message||'操作失败，请重试'}finally{busy.value=false}
}
async function persist(rows, expectedNote) {
  if (!rows.length) return
  if (expectedNote === undefined) {
    const previous = new Map(notes.value.map(note => [note.id, note]))
    expectedNote = rows.map(row => previous.get(row.id) ?? null)
  }
  const state = await writeNotes(rows,expectedNote)
  if(state.changed)mergeNotes(state.changed)
  else notes.value = state.notes
  if (state.shared) shared.value = state.shared
  notifyDataChanged('note')
}
function save(){run(async()=>{
  const result=await commit(persist,notes.value)
  if(!result)return
  read(result.note)
  if(!result.cleaned)message.value='笔记已保存，但旧草稿未能清理。请检查存储空间。'
  if(workspace?.uid)workspace.wake();else if(native)void syncCoordinator.notifyDraftClosed()
})}
function confirmDetach(file){
  if(confirm('从笔记移除此附件？原件仍随历史版本保留。'))run(()=>persist([{...note.value,files:note.value.files.filter(f=>f.id!==file.id),updated:Date.now()}]))
}
function remove(){
  if(!confirm('将这条笔记移入回收站？可在设置中恢复。'))return
  run(async()=>{await persist([{...note.value,deleted:Date.now(),updated:Date.now()}]);go('知识库')})
}
function rename(){
  const from=term.value,to=replacement.value.trim()
  if(!from || from===to || !confirm(to?'确认批量重命名？':'确认从所有笔记中移除此项？'))return
  run(async()=>{
    const rows=[]
    const original=[]
    for(const brief of notes.value){
      if(kind.value==='分类'?brief.category!==from:!tagList(brief.tags).includes(from))continue
      const n=await full(brief)
      if(kind.value==='分类'?n.category!==from:!tagList(n.tags).includes(from))continue
      original.push(n)
      if(kind.value==='分类' && n.category===from)rows.push({...n,category:to,updated:Date.now()})
      if(kind.value==='标签' && tagList(n.tags).includes(from))
        rows.push({...n,tags:[...new Set(tagList(n.tags).map(t=>t===from?to:t).filter(Boolean))].join('，'),updated:Date.now()})
    }
    await persist(rows,original);clear();term.value='';replacement.value='';message.value='已更新 '+rows.length+' 条笔记'
  })
}
function restoreFile(event){
  const file=event.target.files[0];event.target.value=''
  if(!file)return
  run(async()=>{
    const data=JSON.parse(await file.text())
    if(data.format!=='zhiji-mobile'||data.schema!==1)throw Error('不支持的备份格式或版本')
    const add=importNew(notes.value,data.notes)
    if(!add.length){message.value='此备份中的笔记均已存在';return}
    if(confirm('从备份添加 '+add.length+' 条笔记？')){await persist(add);message.value='已恢复 '+add.length+' 条笔记'}
  })
}
function submitSearch(){query.value=searchInput.value.value;searchInput.value.blur()}
</script>
<template>
<main>
<header><div class="bar"><button v-if="!['知识库','任务','每日回顾','设置'].includes(page)" class="back" :disabled="busy" :aria-label="draft?'取消':'返回'" @click="back">{{draft?'取消':'‹ 返回'}}</button><div class="head-title"><h1>{{heading}}</h1><small v-if="draft && draftState">{{draftState}}</small></div><button v-if="draft" class="primary" :disabled="busy||!draft.body.trim()" @click="save">保存笔记</button>
<button v-if="page==='知识库'" class="primary" :disabled="!ready" @click="current='';edit()">新建笔记</button>
<button v-if="page==='阅读'" @click="edit(note)">编辑</button></div>
<template v-if="page==='知识库'">
<form role="search" @submit.prevent="submitSearch"><input ref="searchInput" type="search" enterkeyhint="search" placeholder="搜索笔记、分类或标签" aria-label="搜索笔记" :value="query" @input="query=$event.target.value" @compositionend="query=$event.target.value" @search="query=$event.target.value">
<button v-if="query" type="button" aria-label="清除关键词" @click="query='';searchInput.focus()">清除</button><button>搜索</button></form>
<div class="summary"><span aria-live="polite">{{results.length}} 条笔记</span><button v-if="workspace" @click="workspace.open()">{{workspace.uid?workspace.status:'登录账号'}}</button><button :aria-expanded="filters" @click="filters=!filters">筛选与排序{{category||tag?' · 已筛选':''}}</button></div>
<div v-if="filters" class="fields" :class="{paired:sharedSearches.length}">
  <label>分类<select aria-label="分类" v-model="category"><option value="">全部分类</option>
    <option v-if="category&&!categories.includes(category)" :value="category">{{category}}</option>
    <option v-for="c in categories" :key="c">{{c}}</option>
  </select></label>
  <label>标签<select aria-label="标签" v-model="tag"><option value="">全部标签</option>
    <option v-if="tag&&!tags.includes(tag)" :value="tag">{{tag}}</option>
    <option v-for="t in tags" :key="t">{{t}}</option>
  </select></label>
  <label>排序<select aria-label="排序" v-model="order"><option>最近修改</option><option>最早创建</option><option>标题</option></select></label>
  <label v-if="sharedSearches.length">已同步筛选<select @change="useSharedSearch">
    <option value="">选择筛选</option>
    <option v-for="s in sharedSearches" :key="s.id" :value="s.id">{{s.value.name}}</option>
  </select></label>
</div>
</template></header>
<div v-if="message" class="message" role="status">{{message}}</div>
<section class="scroll" :key="page" :class="{writing:!!draft}">
<template v-if="page==='知识库'"><button class="entry" v-for="n in results.slice(0,limit)" :key="n.id" @click="read(n)"><strong><span v-if="n.pinned">置顶 · </span><MatchText :text="n.title||n.body.split('\n',1)[0]" :query="query" excerpt/></strong><span><MatchText :text="n.body" :query="query" excerpt/></span><small><MatchText :text="[n.category,n.tags,date(n.updated)].filter(Boolean).join(' · ')" :query="query"/></small></button>
<button v-if="results.length>limit" @click="limit+=48">加载更多笔记</button><p v-if="ready&&!results.length">{{active.length?'没有匹配的笔记':'还没有笔记'}}</p><button v-if="!results.length&&(query||category||tag)" @click="clear">清除搜索与筛选</button></template>
<article v-if="page==='阅读' && note"><button v-if="workspace?.uid" :disabled="busy" @click="run(()=>persist([{...note,pinned:note.pinned?0:1,updated:Date.now()}]))">{{note.pinned?'取消置顶':'置顶'}}</button><h2>{{note.title||note.body.split('\n')[0]}}</h2><small>{{[note.category,note.tags].filter(Boolean).join(' · ')}}</small><div class="body">{{note.body}}</div><small>创建{{note.createdEstimated?'（估算）':''}} {{fullDate(note.created)}}<br>修改 {{fullDate(note.updated)}}</small><template v-if="native"><h3>附件</h3><div v-for="f in note.files" :key="f.id" class="attachment"><button class="filename" @click="run(()=>vault.openAttachment({hash:f.hash,name:f.name}))">{{f.name}}</button><button @click="documents('saveFile',f)">导出</button><button @click="confirmDetach(f)">移除</button></div>
<button @click="documents('attach')">添加附件</button> <button @click="historyView">历史版本</button> <button @click="relatedTasks">关联任务</button></template><p><button class="danger" @click="remove">移入回收站</button></p></article>
<TimeDesk ref="deskPage" v-if="['任务','每日回顾'].includes(page)" :mode="page" :notes="active" :note-filter="taskNote" @clear-filter="taskNote=''" @read="read" @changed="notifyDataChanged('desk')"/>
<Writer v-if="draft" ref="writer" :draft="draft" :categories="categories" :tags="tags" :templates="sharedTemplates" :disabled="busy"/>

<SyncCenter ref="syncPage" v-if="native&&page==='设备与同步'" :coordinator="syncCoordinator" @changed="reloadNotes"/><template v-if="page==='设置'"><button v-if="workspace" class="setting" @click="workspace.open()">账号与同步 · {{workspace.status}}</button><button v-if="native&&!workspace?.uid" class="setting" @click="go('设备与同步')">设备与同步 ›</button><details v-if="workspace?.uid"><summary>独立附件 · {{standalone.length}}</summary>
<p>保存在账号中，未关联笔记。</p><button :disabled="busy" @click="documents('loose')">添加独立附件</button>
<div v-for="f in standalone" :key="f.id" class="attachment">
<button class="filename" @click="run(()=>vault.openAttachment({hash:f.hash,name:f.name}))">{{f.name}}</button>
<button @click="documents('saveFile',f)">导出</button></div></details><h3>资料管理</h3><button class="setting" @click="go('分类与标签')">分类与标签 <b>›</b></button><button class="setting" @click="go('回收站')">回收站 <small>{{trash.length}} 条 ›</small></button><template v-if="native"><h3>本机访问保护</h3><button class="setting" :disabled="busy||!ready" @click="toggleLock">系统凭据应用锁 <small>{{locked?'已开启':'已关闭'}}</small></button><small>应用锁保护访问。SQLite 数据库本身未加密。</small></template><h3>备份与恢复</h3>
<template v-if="native"><small>完整备份含笔记、回收站、历史、附件、任务、计时、每日回顾和草稿。ZIP 未加密，请保存至可信位置。</small>
<button class="setting" :disabled="busy||!ready" @click="collectUnused">清理无引用附件</button><button class="setting" :disabled="busy||!ready" @click="documents('backup')">导出完整备份</button>
<button class="setting" :disabled="busy||!ready" @click="documents('restore')">合并恢复完整备份</button><details><summary>加密备份与恢复</summary><label>备份口令<input type="password" autocomplete="off" v-model="password"></label><small>至少 10 位。无法找回口令。分段加密，解压资料上限 4 GiB。</small><button :disabled="busy||password.length&lt;10" @click="secureArchive('backup')">导出加密备份</button><button :disabled="busy||!password" @click="secureArchive('restore')">恢复加密备份</button></details></template><button v-if="!native" class="setting" :disabled="!ready||busy" @click="run(async()=>{await exportNotes(notes);message='备份已导出'})">导出笔记备份 <b>›</b></button><label class="setting file">{{native?'导入旧版 JSON 笔记':'从备份恢复'}}<input type="file" accept="application/json,.json" @change="restoreFile"></label><h3>关于知己</h3><div class="setting">当前版本 <small>{{version}}</small></div><div class="setting">资料存储 <small>{{native?'本机 SQLite':'浏览器预览'}}</small></div></template>
<template v-if="page==='分类与标签'"><label>管理项目<select v-model="kind" @change="term=''"><option>分类</option><option>标签</option></select></label><label>选择原名称<select v-model="term"><option value="">请选择</option><option v-for="s in (kind==='分类'?categories:tags)">{{s}}</option></select></label><label>新名称<input v-model="replacement" placeholder="留空将移除该项"></label><button :disabled="!term||busy" @click="rename">应用修改</button><p><small>写笔记时可直接添加新的分类和标签。</small></p></template>
<template v-if="page==='历史版本'"><template v-if="revision"><h2>{{revision.document.title||'未命名笔记'}}</h2><div class="body">{{revision.document.body}}</div><details><summary>与当前版本对照</summary><strong>当前标题</strong><p>{{note.title}}</p><div v-for="change in changedLines(revision.document.body,note.body)" :key="change.label"><strong>{{change.label}}</strong><pre class="body">{{change.text}}</pre></div></details><button @click="applyVersion(revision)">恢复此版本</button></template><template v-else><p v-if="!revisions.length">修改笔记后，可在这里查看之前的版本。</p><button class="entry" v-for="r in revisions" :key="r.id" @click="revision=r"><strong>{{r.document.title||'未命名笔记'}}</strong><span>{{r.document.body}}</span><small>{{fullDate(r.at)}}</small></button></template></template>
<template v-if="page==='回收站'"><p v-if="!trash.length">回收站为空</p><div class="setting" v-for="n in trash" :key="n.id"><strong>{{n.title||n.body.split('\n')[0]}}</strong><button :disabled="busy" @click="recoverTrash(n)">恢复</button></div></template>
</section>
<nav v-if="['知识库','任务','每日回顾','设置'].includes(page)" aria-label="主导航"><button v-for="s in ['知识库','任务','每日回顾','设置']" :aria-current="page===s?'page':undefined" @click="go(s)">{{s}}</button></nav>
</main></template>
