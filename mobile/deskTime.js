export function localDay(time) {
  const d=new Date(time)
  return [d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-')
}
export function intervalLength(s,clock) {
  if(s.duration!=null)return s.duration
  return Math.max(0,clock.boot>=0 && s.boot===clock.boot && s.device===clock.device?clock.elapsed-s.elapsed:clock.wall-s.start)
}
export function duration(run,clock,day) {
  const start=day?new Date(day+'T00:00:00'):null
  const end=start?new Date(start):null
  if(end)end.setDate(end.getDate()+1)
  return run.intervals.reduce((sum,s)=>{
    if(!s.work)return sum
    const length=intervalLength(s,clock)
    return sum+(day?Math.max(0,Math.min(+end,s.start+length)-Math.max(+start,s.start)):length)
  },0)
}
export function clockText(ms) {
  const sec=Math.floor(Math.max(0,ms)/1000)
  return [Math.floor(sec/3600),Math.floor(sec/60)%60,sec%60].map(v=>String(v).padStart(2,'0')).join(':')
}
// Show the changed passage with its surrounding lines removed, preserving newlines.
export function changedLines(before,after){
 const a=before.split('\n'),b=after.split('\n')
 let first=0,left=a.length,right=b.length
 while(first<left&&first<right&&a[first]===b[first])first++
 while(left>first&&right>first&&a[left-1]===b[right-1]){left--;right--}
 const changes=[]
 if(left>first)changes.push({label:'旧版变更片段',text:a.slice(first,left).join('\n')})
 if(right>first)changes.push({label:'当前变更片段',text:b.slice(first,right).join('\n')})
 return changes.length?changes:[{label:'正文相同',text:''}]
}
