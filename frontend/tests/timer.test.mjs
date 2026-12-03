import test from 'node:test'
import assert from 'node:assert/strict'
import {duration,localInput,notificationFeedback,correctionText} from '../src/timer.ts'
test('计时跨小时，负漂移截断',()=>{
 assert.equal(duration(3661.99),'01:01:01')
 assert.equal(duration(-5),'00:00:00')
})
test('重新打开和休眠补记不冒充当场响铃',()=>{
 const event={id:2,message:'到时',at:650,written:650}
 assert.equal(notificationFeedback(event,651,true).sound,false)
 assert.equal(notificationFeedback(event,652,false).sound,true)
 const late=notificationFeedback({...event,written:850},851,false)
 assert.match(late.text,/补提醒/)
 assert.equal(late.sound,false)
})
test('更正历史包含原时段与理由，使用本机时区',()=>{
 const s=correctionText(JSON.stringify({before:{start:65,end:89},after:{start:65,end:82,reason:'漏按暂停'}}))
 assert.ok(s.includes(localInput(89))&&s.includes(localInput(82))&&s.includes('漏按暂停'))
})
