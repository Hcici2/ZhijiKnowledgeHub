import test from 'node:test'
import assert from 'node:assert/strict'
import {localDay,duration,clockText} from '../deskTime.js'
test('midnight splits the actual work interval and excludes pauses',()=>{
 const start=new Date(2026,11,5,23,59).getTime()
 const run={intervals:[{start,duration:180000,work:true},{start:start+180000,work:false,duration:99999}]}
 assert.equal(duration(run,{},localDay(start)),60000)
 assert.equal(duration(run,{},localDay(start+180000)),120000)
 assert.equal(clockText(duration(run,{})),'00:03:00')
})
