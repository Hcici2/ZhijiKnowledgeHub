<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { openStore,writeNotes,exportNotes,importNew,tagList,selectNotes,native } from './store.js'
import './mobile.css'

const notes=ref([]), page=ref('知识库'), current=ref(''), draft=ref(null)
const query=ref(''), category=ref(''), tag=ref(''), order=ref('最近修改'), filters=ref(false)
const version=ref(''), ready=ref(false), busy=ref(false), message=ref(''), searchInput=ref(null)
const term=ref(''), replacement=ref(''), kind=ref('分类')
const draftKey='zhiji-mobile:draft:v1'
const note=computed(()=>notes.value.find(n=>n.id===current.value))
const active=computed(()=>notes.value.filter(n=>!n.deleted))
const trash=computed(()=>notes.value.filter(n=>n.deleted).sort((a,b)=>b.deleted-a.deleted))
const categories=computed(()=>[...new Set(active.value.map(n=>n.category).filter(Boolean))].sort())
const tags=computed(()=>[...new Set(active.value.flatMap(n=>tagList(n.tags)))].sort())
const results=computed(()=>selectNotes(notes.value,query.value,category.value,tag.value,order.value))
const heading=computed(()=>page.value==='知识库'?'我的知识库':page.value)
const date=t=>new Date(t).toLocaleDateString('zh-CN',{month:'short',day:'numeric'})
const fullDate=t=>new Date(t).toLocaleString('zh-CN')
function go(to){page.value=to;message.value=''}
function clear(){query.value='';tag.value='';category.value=''}
function read(n){current.value=n.id;go('阅读')}
function edit(n){
  const now=Date.now()
  draft.value=n?{...n}:{id:crypto.randomUUID(),created:now,updated:now,deleted:0,title:'',body:'',category:'',tags:''}
  go(n?'编辑笔记':'新建笔记')
}
watch(draft,(v,old)=>{
  if(v && v===old) try{localStorage.setItem(draftKey,JSON.stringify(v))}catch{message.value='草稿暂存失败，请保存后退出'}
},{deep:true,flush:'sync'})
function cancel(){
  if(localStorage.getItem(draftKey) && !confirm('放弃未保存的修改？'))return
  localStorage.removeItem(draftKey);draft.value=null;go(note.value?'阅读':'知识库')
}
function back(){
  if(busy.value)return true
  if(draft.value)cancel()
  else if(page.value==='知识库'){if(filters.value)filters.value=false;else return false}
  else if(['回收站','分类与标签'].includes(page.value))go('设置')
  else go('知识库')
  return true
}
onMounted(async()=>{
  window.zhijiBack=back
  try{
    const state=await openStore()
    notes.value=state.notes;version.value=state.build ? state.version+' · '+state.build : state.version
    const cached=JSON.parse(localStorage.getItem(draftKey)||'null')
    if(cached){
      const existing=notes.value.find(n=>n.id===cached.id)
      edit(existing);Object.assign(draft.value,cached,{id:cached.id||draft.value.id})
      message.value='已恢复上次草稿'
    }
    ready.value=true
  }catch(e){message.value='初始化失败，旧笔记已保留。'+e.message}
})
onUnmounted(()=>{delete window.zhijiBack})
async function run(fn){
  if(busy.value||!ready.value)return
  busy.value=true;message.value=''
  try{await fn()}catch(e){message.value=e.message||'操作失败，请重试'}finally{busy.value=false}
}
async function persist(rows){notes.value=(await writeNotes(rows)).notes}
function save(){run(async()=>{
  const n={...draft.value,updated:Date.now()}
  await persist([n]);localStorage.removeItem(draftKey);draft.value=null;read(n)
})}
function remove(){
  if(!confirm('将这条笔记移入回收站？可在设置中恢复。'))return
  run(async()=>{await persist([{...note.value,deleted:Date.now(),updated:Date.now()}]);go('知识库')})
}
function rename(){
  const from=term.value,to=replacement.value.trim()
  if(!from || from===to || !confirm(to?'确认批量重命名？':'确认从所有笔记中移除此项？'))return
  run(async()=>{
    const rows=[]
    for(const n of notes.value){
      if(kind.value==='分类' && n.category===from)rows.push({...n,category:to,updated:Date.now()})
      if(kind.value==='标签' && tagList(n.tags).includes(from))
        rows.push({...n,tags:[...new Set(tagList(n.tags).map(t=>t===from?to:t).filter(Boolean))].join('，'),updated:Date.now()})
    }
    await persist(rows);clear();term.value='';replacement.value='';message.value='已更新 '+rows.length+' 条笔记'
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
<header><div class="bar"><button v-if="!['知识库','设置'].includes(page)" class="back" aria-label="返回" @click="back">‹ 返回</button><h1>{{heading}}</h1>
<button v-if="page==='知识库'" class="primary" :disabled="!ready" @click="current='';edit()">新建笔记</button>
<button v-if="page==='阅读'" @click="edit(note)">编辑</button></div>
<template v-if="page==='知识库'">
<form role="search" @submit.prevent="submitSearch"><input ref="searchInput" type="search" enterkeyhint="search" placeholder="搜索笔记、分类或标签" aria-label="搜索笔记" :value="query" @input="query=$event.target.value" @compositionend="query=$event.target.value" @search="query=$event.target.value">
<button v-if="query" type="button" aria-label="清除关键词" @click="query='';searchInput.focus()">清除</button><button>搜索</button></form>
<div class="summary"><span aria-live="polite">{{results.length}} 条笔记</span><button :aria-expanded="filters" @click="filters=!filters">筛选与排序{{category||tag?' · 已筛选':''}}</button></div>
<div v-if="filters" class="fields"><label>分类<select v-model="category"><option value="">全部分类</option><option v-for="c in categories">{{c}}</option></select></label><label>标签<select v-model="tag"><option value="">全部标签</option><option v-for="t in tags">{{t}}</option></select></label><label>排序<select v-model="order"><option>最近修改</option><option>最早创建</option><option>标题</option></select></label></div>
</template></header>
<div v-if="message" class="message" role="status">{{message}}</div>
<section class="scroll" :key="page">
<template v-if="page==='知识库'"><button class="entry" v-for="n in results" :key="n.id" @click="read(n)"><strong>{{n.title||n.body.split('\n')[0]}}</strong><span>{{n.body}}</span><small>{{[n.category,n.tags,date(n.updated)].filter(Boolean).join(' · ')}}</small></button>
<p v-if="ready&&!results.length">{{active.length?'没有匹配的笔记':'还没有笔记'}}</p><button v-if="!results.length&&(query||category||tag)" @click="clear">清除搜索与筛选</button></template>
<article v-if="page==='阅读' && note"><h2>{{note.title||note.body.split('\n')[0]}}</h2><small>{{[note.category,note.tags].filter(Boolean).join(' · ')}}</small><div class="body">{{note.body}}</div><small>创建{{note.createdEstimated?'（估算）':''}} {{fullDate(note.created)}}<br>修改 {{fullDate(note.updated)}}</small><p><button class="danger" @click="remove">移入回收站</button></p></article>
<form v-if="draft" class="editor" @submit.prevent="save"><label>标题<input v-model="draft.title" placeholder="笔记标题（选填）"></label><label>正文<textarea v-model="draft.body" placeholder="写下你的想法…" rows="8"/></label><div class="fields"><label>分类<input v-model="draft.category" aria-label="分类" list="categories"><datalist id="categories"><option v-for="c in categories">{{c}}</option></datalist></label><label>标签<input v-model="draft.tags" aria-label="标签" placeholder="多个标签用逗号分隔"></label></div><footer><button type="button" :disabled="busy" @click="cancel">取消</button><button class="primary" :disabled="!draft.body.trim()||busy">保存笔记</button></footer></form>
<template v-if="page==='设置'"><h3>资料管理</h3><button class="setting" @click="go('分类与标签')">分类与标签 <b>›</b></button><button class="setting" @click="go('回收站')">回收站 <small>{{trash.length}} 条 ›</small></button><h3>备份与恢复</h3><button class="setting" :disabled="!ready||busy" @click="run(async()=>{await exportNotes(notes);message='备份已导出'})">导出笔记备份 <b>›</b></button><label class="setting file">从备份恢复<input type="file" accept="application/json,.json" @change="restoreFile"></label><h3>关于知己</h3><div class="setting">当前版本 <small>{{version}}</small></div><div class="setting">资料存储 <small>{{native?'本机 SQLite':'浏览器预览'}}</small></div></template>
<template v-if="page==='分类与标签'"><label>管理项目<select v-model="kind" @change="term=''"><option>分类</option><option>标签</option></select></label><label>选择原名称<select v-model="term"><option value="">请选择</option><option v-for="s in (kind==='分类'?categories:tags)">{{s}}</option></select></label><label>新名称<input v-model="replacement" placeholder="留空将移除该项"></label><button :disabled="!term||busy" @click="rename">应用修改</button><p><small>写笔记时可直接添加新的分类和标签。</small></p></template>
<template v-if="page==='回收站'"><p v-if="!trash.length">回收站为空</p><div class="setting" v-for="n in trash" :key="n.id"><strong>{{n.title||n.body.split('\n')[0]}}</strong><button :disabled="busy" @click="run(()=>persist([{...n,deleted:0,updated:Date.now()}]))">恢复</button></div></template>
</section>
<nav v-if="['设置','知识库'].includes(page)" aria-label="主导航"><button v-for="s in ['知识库','设置']" :aria-current="page===s?'page':undefined" @click="go(s)">{{s}}</button></nav>
</main></template>
