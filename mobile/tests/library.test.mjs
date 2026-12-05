import 'fake-indexeddb/auto'
import test from 'node:test'
import assert from 'node:assert/strict'
import {openLibrary,listNotes,saveNote} from '../library.js'
test('离线创建和更新后重开资料库',async()=>{
 let db=await openLibrary()
 const id=await saveNote(db,{body:'第一次',category:'学习',tags:'阅读'})
 db.close();db=await openLibrary()
 const [note]=await listNotes(db)
 assert.equal(note.id,id)
 await saveNote(db,{...note,body:'第二次'})
 db.close();db=await openLibrary()
 const rows=await listNotes(db)
 assert.equal(rows.length,1);assert.equal(rows[0].body,'第二次');assert.equal(rows[0].category,'学习');db.close()
})
