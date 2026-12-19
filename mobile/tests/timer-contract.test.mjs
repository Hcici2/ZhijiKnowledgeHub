import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { localDay, summarizeRuns } from '../deskTime.js'

const fixture = JSON.parse(readFileSync(new URL('./timer-contract.json',import.meta.url)))
const t = new Date(fixture.startLocal).getTime()
const day = localDay(t)
const clock = {wall:t+500000,device:'phone',elapsed:500000,boot:1}
function run(id, start, end, extra={}) {
  return {kind:'run', id, task:'a', intervals:[{id:id+'-i',work:true,start:t+start,end:t+end,duration:end-start}], ...extra}
}

test('shared contract: Windows 130s plus phone 100s, no mirrored, deleted, held or pending time',()=>{
  const windows=fixture.windowsSeconds.map(([start,end],i)=>run('windows'+i,start*1000,end*1000))
  const phone={...fixture.phone, task:'a', intervals:fixture.phone.intervals.map(i=>({...i,start:t+i.start,end:t+i.end}))}
  const history=[...windows,phone,phone,run('conflict',150000,300000,{statisticsHeld:true}),
    run('held',150000,210000,{heldOverlap:true}),run('deleted',150000,200000,{deleted:1}),run('remote',200000,240000,{kind:'remote'})]
  const {today,byTask,dayByTask}=summarizeRuns(history,clock,day)
  assert.equal(today,fixture.expectedSeconds*1000)
  assert.equal(byTask.get('a'),today)
  assert.equal(dayByTask.get('a'),today)
  const corrected={...phone,intervals:phone.intervals.slice(0,1)}
  assert.equal(summarizeRuns([...history,corrected],clock,day).today,160000)
})

test('adjudicated overlap, duplicate interval ID, closed-only, and active monotonic clock',()=>{
  const manual=run('2',20000,160000,{task:'b',adjudicated:'manual'})
  const copy=run('3',200000,210000)
  copy.intervals[0].id=manual.intervals[0].id
  const active={kind:'active',id:'4',task:'a',intervals:[{id:'4-i',start:t+300000,work:true,elapsed:401000,boot:1,device:'phone'}]}
  const {today,byTask}=summarizeRuns([manual,run('1',0,120000),copy,active],{...clock,elapsed:clock.elapsed+0.75},day)
  assert.equal(today,259000)
  assert.equal(byTask.get('a'),219000)
  assert.equal(byTask.get('b'),40000)
})

test('cross-midnight work splits in the local calendar before seconds are displayed',()=>{
  const midnight=new Date(t).setHours(24,0,0,0)
  const history=[run('1',midnight-t-3500,midnight-t+4100)]
  assert.equal(summarizeRuns(history,clock,day).today,3500)
  assert.equal(summarizeRuns(history,clock,localDay(midnight)).today,4100)
})
