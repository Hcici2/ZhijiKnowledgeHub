<script setup>
import {onMounted,ref,computed,watch} from 'vue'
import {openLibrary,listNotes,saveNote} from './library.js'
let db
const notes=ref([]),draft=ref(null),query=ref(''),error=ref(''),busy=ref(false),ready=ref(false)
const shown=computed(()=>notes.value.filter(n=>[n.title,n.body,n.category,n.tags].join(' ').includes(query.value.trim())).sort((a,b)=>b.updated-a.updated))
const draftKey = 'zhiji-mobile:draft:v1'

onMounted(async () => {
  try {
    db = await openLibrary()
    notes.value = await listNotes(db)
    ready.value = true
    const stored = localStorage.getItem(draftKey)
    if (stored) draft.value = JSON.parse(stored)
  } catch {
    error.value = '本机资料读取失败，请重新打开应用。'
  }
})

function edit(note) {
  draft.value = note ? { ...note } : {
    id: crypto.randomUUID(), title: '', body: '', category: '', tags: ''
  }
}

function rememberDraft() {
  try {
    localStorage.setItem(draftKey, JSON.stringify(draft.value))
  } catch {
    error.value = '草稿暂存失败，请先保存笔记再退出。'
  }
}

watch(draft, (value, previous) => {
  if (value && previous === value) rememberDraft()
}, { deep: true, flush: 'sync' })

function closeEditor() {
  localStorage.removeItem(draftKey)
  draft.value = null
}

function cancel() {
  if (!localStorage.getItem(draftKey) || window.confirm('放弃未保存的修改？')) closeEditor()
}

async function save() {
  if (busy.value) return
  busy.value = true
  try {
    await saveNote(db, { ...draft.value })
    notes.value = await listNotes(db)
    closeEditor()
    error.value = ''
  } catch {
    error.value = '保存失败，正文仍在编辑区。'
  } finally {
    busy.value = false
  }
}
</script>
<template><main><header><h1>{{draft?'编辑笔记':'我的知识库'}}</h1><button v-if="!draft" :disabled="!ready" @click="edit()">新建笔记</button></header><p v-if="error" role="alert">{{error}}</p>
<form v-if="draft" @submit.prevent="save"><label>标题<input v-model="draft.title"></label><label>分类<input v-model="draft.category"></label><label>标签<input v-model="draft.tags"></label><label>正文<textarea v-model="draft.body" rows="10"/></label><button type="submit" :disabled="busy||!draft.body.trim()">保存笔记</button> <button type="button" :disabled="busy" @click="cancel">取消</button></form>
<template v-else><input type="search" aria-label="搜索笔记" placeholder="搜索标题、正文、分类或标签" v-model="query"><button class="row" v-for="n in shown" :key="n.id" @click="edit(n)"><strong>{{n.title||n.body.split('\n')[0]}}</strong><span>{{n.body}}</span><small>{{n.category}} {{n.tags}}</small></button><p v-if="ready&&!shown.length">{{query?'没有匹配的笔记':'还没有笔记，可以写下第一条。'}}</p></template></main></template>
<style>
*{box-sizing:border-box}body{margin:0;background:#f6f7f5;color:#26352f;font:16px/1.65 system-ui,sans-serif}main{max-width:48rem;margin:auto;padding:max(1rem,env(safe-area-inset-top)) 1rem 2rem}header{display:flex;align-items:center;justify-content:space-between}h1{font-size:1.55rem}button,input,textarea{font:inherit}button{min-height:44px;border:0;border-radius:8px;background:#38594c;color:white;padding:.45rem .9rem}button:disabled{opacity:.55}input,textarea{display:block;width:100%;padding:.65rem;border:1px solid #aab8b0;border-radius:6px;background:white;color:inherit}label{display:block;margin-bottom:.9rem}.row{display:grid;width:100%;text-align:left;color:inherit;background:transparent;border-radius:0;border-bottom:1px solid #cfd7d1;padding:1rem 0}.row span,.row strong{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.row small{color:#526057}
</style>
