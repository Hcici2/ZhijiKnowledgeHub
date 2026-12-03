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

import {timerDisplay} from '../src/timer.ts'
const run = {id:'a',task_id:1,title:'写作',state:'running',start:100,end:null,work:120,pause:0,seconds:300,policy:'stop',intervals:[]}
test('倒计时三处展示采用整数有效秒；提前完成保留实际差异',()=>{
  assert.deepEqual(timerDisplay(run,150,1000),{work:150,remaining:150,overtime:0,percent:50,eta:1150})
  assert.equal(timerDisplay({...run,state:'ended'},120,1000).percent,40)
  assert.equal(timerDisplay({...run,state:'paused'},120,1000).eta,null)
})
test('到期钳位与超时分开；无目标不生成百分比',()=>{
  assert.deepEqual(timerDisplay(run,302,1000),{work:300,remaining:0,overtime:0,percent:100,eta:null})
  assert.deepEqual(timerDisplay({...run,policy:'continue'},312,1000),{work:312,remaining:0,overtime:12,percent:100,eta:null})
  assert.deepEqual(timerDisplay({...run,seconds:null},128,1000),{work:128,remaining:null,overtime:0,percent:null,eta:null})
  assert.equal(timerDisplay(run,NaN,1000).work,120)
})
