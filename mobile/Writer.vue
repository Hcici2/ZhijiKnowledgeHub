<script setup>
import {computed,ref,nextTick} from 'vue'
import {tagList} from './store'
const props=defineProps({draft:Object,categories:Array,tags:Array,templates:Array,disabled:Boolean})
const choosing=ref(false), filter=ref(''), adding=ref(false), value=ref(''), field=ref(), trigger=ref(), tagField=ref(), addButton=ref()
function applyTemplate(event){
  const tpl=(props.templates||[]).find(t=>t.id===event.target.value)
  event.target.value=''
  if(!tpl||props.disabled)return
  if(props.draft.body.trim()&&!confirm('在当前正文末尾追加模板「'+tpl.name+'」？'))return
  props.draft.body=props.draft.body.trim()?props.draft.body+'\n\n'+tpl.content:tpl.content
  if(!props.draft.category&&tpl.category)props.draft.category=tpl.category
  if(tpl.tags)props.draft.tags=[...new Set([...tagList(props.draft.tags),...tagList(tpl.tags)])].join('，')
}
const panel=ref()
async function showPicker(){
  choosing.value=true;filter.value=''
  await nextTick()
  if(!panel.value||props.disabled)return
  panel.value.showModal()
  field.value.focus()
}
const matches=computed(()=>props.categories.filter(c=>c.includes(filter.value.trim())))
function close(){
  if(choosing.value){choosing.value=false;nextTick(()=>trigger.value?.focus());return true}
  if(adding.value){adding.value=false;value.value='';nextTick(()=>addButton.value?.focus());return true}
  return false
}
function pick(c){if(props.disabled)return;props.draft.category=c;close()}
function add(){
  if(props.disabled||!value.value.trim())return
  props.draft.tags=[...new Set([...tagList(props.draft.tags),...tagList(value.value)])].join('，')
  close()
}
defineExpose({close})
</script>
<template><fieldset class="writer" :disabled="disabled">
<input class="document-title" aria-label="标题" v-model="draft.title" :disabled="disabled" placeholder="笔记标题">
<div class="metadata"><button ref="trigger" type="button" aria-haspopup="dialog" @click="showPicker">{{draft.category||'选择分类'}} ▾</button>
<button v-for="t in tagList(draft.tags)" type="button" :aria-label="'移除标签 '+t" @click="draft.tags=tagList(draft.tags).filter(x=>x!==t).join('，')">{{t}} ×</button>
<button ref="addButton" type="button" @click="adding=true;nextTick(()=>tagField.focus())">＋ 标签</button>
<select v-if="templates?.length" aria-label="套用同步模板" @change="applyTemplate"><option value="">套用模板…</option><option v-for="t in templates" :key="t.id" :value="t.id">{{t.name}}</option></select></div>
<form v-if="adding" class="tag-form" @submit.prevent="add"><input ref="tagField" aria-label="标签" v-model="value" placeholder="输入标签" enterkeyhint="done"><button :disabled="!value.trim()">添加</button><button type="button" @click="close">取消</button></form>
<textarea class="writing-body" aria-label="正文" v-model="draft.body" :disabled="disabled" placeholder="写下你的想法…"/>
<dialog ref="panel" v-if="choosing" @cancel.prevent="close" aria-label="选择分类" @keydown.esc.prevent="close"><div class="picker"><header><strong>笔记分类</strong><button @click="close">取消</button></header>
<input ref="field" aria-label="搜索或新建分类" placeholder="搜索或新建分类" v-model="filter" @keydown.enter.prevent="!$event.isComposing && filter.trim() && pick(filter.trim())">
<div class="choices"><button v-if="!filter" @click="pick('')">无分类</button><button v-for="c in matches" @click="pick(c)">{{c}}{{c===draft.category?' ✓':''}}</button><button v-if="filter.trim()&&!categories.includes(filter.trim())" @click="pick(filter.trim())">新建「{{filter.trim()}}」</button></div></div></dialog>
</fieldset></template>
