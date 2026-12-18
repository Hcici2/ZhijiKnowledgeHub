import test from 'node:test'
import assert from 'node:assert/strict'
import { DatabaseSync } from 'node:sqlite'
import 'fake-indexeddb/auto'
import { openLibrary, listNotes, saveNote } from '../library.js'
import { validate, importNew, selectNotes } from '../store.js'

const old={id:'21d858ef-21eb-4ce2-baca-2e7658fc5199',title:'春日',body:'花园札记',category:'学习',tags:'植物，观察',updated:1470000000000}
test('旧记录经 SQLite 写入、回读及 JSON 恢复保留原字段',async()=>{
  const legacy=await openLibrary()
  await saveNote(legacy,old)
  const source=await listNotes(legacy)
  const incoming=validate(source,true)
  const db=new DatabaseSync(':memory:')
  db.exec('CREATE TABLE notes(id TEXT PRIMARY KEY NOT NULL, document TEXT NOT NULL)')
  const put=db.prepare('INSERT INTO notes VALUES(?,?)')
  const read=()=>db.prepare('SELECT document FROM notes').all().map(n=>JSON.parse(n.document))
  db.exec('BEGIN')
  for(const n of incoming)put.run(n.id,JSON.stringify(n))
  db.exec('COMMIT')
  assert.deepEqual(read(),incoming)
  for(const key of Object.keys(source[0]))assert.equal(read()[0][key],source[0][key])
  const backup=JSON.stringify({schema:1,notes:read()})
  assert.deepEqual(importNew(read(),JSON.parse(backup).notes),[])
  assert.throws(()=>importNew(read(),[{...incoming[0],title:'冲突'}]))
  db.exec('DELETE FROM notes')
  for(const n of importNew(read(),JSON.parse(backup).notes))put.run(n.id,JSON.stringify(n))
  assert.deepEqual(read(),incoming)
  assert.deepEqual(await listNotes(legacy),source)
  assert.throws(()=>validate([...incoming,...incoming]))
  legacy.close();db.close()
})
test('组合检索支持标题、正文、分类、标签、全半角与大小写',()=>{
  const [n]=validate([{...old,title:'ＡＢＣ春日'}],true)
  for(const q of ['abc','花园','学习','观察','abc　花园'])assert.equal(selectNotes([n],q,'学习','植物','最近修改').length,1)
  assert.equal(selectNotes([n],'不存在','','','标题').length,0)
  assert.equal(selectNotes([n],'','生活','','标题').length,0)
  assert.equal(selectNotes([{...n,deleted:1}],'','','','标题').length,0)
})

test('S17 重导已有附件的旧 JSON 比较内容，拒绝改动、丢失和未知的引用',()=>{
  const [n]=validate([old],true)
  n.files=[{id:'x',name:'阅读.pdf',hash:'f'.repeat(64)}]
  const copy=JSON.parse(JSON.stringify(n))
  assert.deepEqual(importNew([n],[copy]),[])
  assert.deepEqual(importNew([n],[{...n,files:[{hash:n.files[0].hash,name:'阅读.pdf',id:'x'}]}]),[])
  const legacy={...n,files:[{id:'x',name:'demo'}]}
  assert.deepEqual(importNew([legacy],[structuredClone(legacy)]),[])
  for(const files of [[],null,[{...n.files[0],hash:'0'.repeat(64)}],[{...n.files[0],unknown:1}]])
    assert.throws(()=>importNew([n],[{...copy,files}]),/不同版本/)
  assert.throws(()=>importNew([],[legacy]),/附件/)
  assert.throws(()=>importNew([],[copy]),/附件/)
})

test('S17 常用搜索兼容电脑 keyword 和旧 query，保留手机排序并拒绝不支持的范围',async()=>{
  const { sharedFilter }=await import('../store.js')
  assert.deepEqual(sharedFilter({view:'library',keyword:'ＡＢＣ 花园',category:'学习',tag:'观察',date_from:null}),
    {query:'ＡＢＣ 花园',category:'学习',tag:'观察'})
  assert.deepEqual(sharedFilter({query:'旧搜索',category:'全部'}),{query:'旧搜索',category:'',tag:''})
  assert.deepEqual(sharedFilter({keyword:'',query:'不能残留',tag:'植物'}),{query:'',category:'',tag:'植物'})
  for(const bad of [{view:'pinned'},{view:'recent'},{view:'inbox'},{view:'web'},{date_from:'2026-11-01'},{date_to:'2026-11-01'},{tag:[]},{tag:'植物 观察'},{order:'oldest'}])
    assert.throws(()=>sharedFilter(bad),/未更改/)
  const a={...old,title:'ＡＢＣ春日',id:'a',created:1,updated:9}
  const b={...a,id:'b',created:2,updated:10}
  const {query,category,tag}=sharedFilter({keyword:'abc 花园',category:'学习',tag:'观察'})
  assert.deepEqual(selectNotes([a,b],query,category,tag,'最近修改'),[b,a])
  assert.deepEqual(selectNotes([a,b],query,category,tag,'最早创建'),[a,b])
})
