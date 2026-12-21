import test from 'node:test'
import assert from 'node:assert/strict'
import {blank,receive} from '../frontend/src/accountBook.ts'

test('two offline edits rebase only onto their own acknowledgement',()=>{
  const book=blank()
  const doc={id:'a',body:'first'}
  book.queue=[{doc,op:'op1',base:0},{doc:{...doc,body:'second'},op:'op2',base:0}]
  receive(book,{receipt:{op:'op1',seq:1,conflict:false},changes:[{seq:1,doc},{seq:2,doc:{...doc,body:'remote'}}]})
  assert.equal(book.queue[0].base,1)
  assert.equal(book.receipts.op1,1)
  receive(book,{receipt:{op:'op2',seq:2,conflict:true},changes:[]})
  assert.equal(book.conflicts[0].doc.body,'second')
  assert.equal(book.notes.a.doc.body,'remote')
  assert.equal(book.cp,2)
})
test('conflict keeps later offline edits without blocking unrelated notes',()=>{
  const book=blank()
  book.queue=['a','b','a'].map((id,i)=>({op:String(i),doc:{id},base:0}))
  receive(book,{receipt:{op:'0',seq:8,conflict:true},changes:[]})
  assert.deepEqual(book.conflicts.map(c=>c.op),['0','2'])
  assert.deepEqual(book.queue.map(c=>c.op),['1'])
})
