import test from 'node:test'
import assert from 'node:assert/strict'
import { ref } from 'vue'
import { draftKey, useNoteDraft } from '../noteDraft.js'
import { openStore, writeNotes } from '../store.js'
import 'fake-indexeddb/auto'
import { openLibrary, saveNote, listNotes } from '../library.js'

function memory() {
  const data = new Map()
  return {
    getItem: k => data.get(k) ?? null,
    setItem: (k,v) => data.set(k,v),
    removeItem: k => data.delete(k)
  }
}
const note = {
  id: crypto.randomUUID(), title:'标题', body:'原文', category:'分类', tags:'', deleted:0, created:100, updated:101
}
test('S02 恢复草稿仍保留原始基线，另端已修改时可以拒绝或另存副本', async t => {
  const cache=memory(), message=ref('')
  const editor=()=>useNoteDraft({ message, storage:()=>cache })
  const first=editor()
  first.begin(note)
  first.draft.value.body='本机修改'
  const next=editor(), remote={...note,body:'同步到的另一版'}
  assert.ok(next.recover(cache.getItem(draftKey),[remote]))
  assert.equal(next.dirty.value,true)
  assert.equal(next.begin(remote),false)
  t.after(()=>delete globalThis.confirm)
  globalThis.confirm=()=>false
  assert.equal(await next.commit(()=>assert.fail('拒绝时不可写入'),[remote]),null)
  assert.equal(next.draft.value.body,'本机修改')
  globalThis.confirm=()=>true
  const saved=await next.commit(async ([row],base)=>{
    assert.equal(base,null)
    assert.notEqual(row.id,note.id)
    assert.equal(row.body,'本机修改')
    assert.ok(!('_draftBase' in row))
  },[remote])
  assert.equal(saved.cleaned,true)
  assert.equal(cache.getItem(draftKey),null)
})

test('S02 同步发生在编辑器读取后，写入校验失败，保留新输入且可另存', async t => {
  const store=memory()
  const e=useNoteDraft({message:ref(''), storage:()=>store})
  e.begin(note)
  e.draft.value.title='本机标题'
  await assert.rejects(e.commit(async ([row],base)=>{
    assert.deepEqual(base,note)
    throw new Error('笔记已更新')
  },[note]),/已更新/)
  e.draft.value.title='保留新标题'
  let asked=0
  globalThis.confirm=()=>{asked++;return true}
  t.after(()=>delete globalThis.confirm)
  await e.commit(async ([row],base)=>{
    assert.equal(row.title,'保留新标题')
    assert.equal(base,null)
  },[note])
  assert.equal(asked,1)
})

test('S02 正式写入时到达的迟到输入不被清理，不删除其他编辑器的草稿', async t => {
  const cache=memory()
  const e=useNoteDraft({message:ref(''),storage:()=>cache})
  e.begin()
  e.draft.value.body='稍后写入'
  assert.equal(await e.commit(async () => {e.draft.value.body='后到输入'}, []),null)
  assert.equal(e.dirty.value,true)
  assert.equal(JSON.parse(cache.getItem(draftKey)).body,'后到输入')
  cache.setItem(draftKey,'另一份草稿')
  e.draft.value.title='变更'
  assert.equal(e.draftState.value,'暂存失败')
  globalThis.confirm=()=>true
  t.after(()=>delete globalThis.confirm)
  assert.equal(e.discard(),false)
  assert.equal(cache.getItem(draftKey),'另一份草稿')
})

test('S02 旧 IndexedDB → 预览库，批量变更有过期基线时不覆盖不部分写入',async t=>{
  globalThis.localStorage=memory()
  t.after(()=>delete globalThis.localStorage)
  const db=await openLibrary()
  try {
    await saveNote(db,note)
    const legacy=await listNotes(db)
    const initial=await openStore()
    assert.equal(initial.notes[0].body,note.body)
    const [old]=initial.notes
    const other={...note,id:crypto.randomUUID()}
    const newer={...old,body:'同步后的内容'}
    await writeNotes([newer],old)
    await assert.rejects(writeNotes([other,note],[null,old]),/已更新/)
    assert.deepEqual((await openStore()).notes,[newer])
    await writeNotes([other,note],[null,newer])
    assert.equal((await openStore()).notes.length,2)
    assert.deepEqual(await listNotes(db),legacy)
  } finally {db.close()}
})
