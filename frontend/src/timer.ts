export type Interval = {id:number;start:number;end:number|null;kind:'work'|'pause'}
export type Run = {id:string;task_id:number;title:string;state:'running'|'paused'|'ended';start:number;end:number|null;work:number;pause:number;seconds:number|null;intervals:Interval[];policy:string}
export type Stats = {day:number;week:number;month:number;items:{task_id:number;record_id:number;title:string;seconds:number}[];days:Record<string,number>}
export type Requester = (url:string, options?:RequestInit)=>Promise<Response>
export function duration(value:number) {
  const s=Math.max(0,Math.floor(value||0))
  return [Math.floor(s/3600),Math.floor(s/60)%60,s%60].map(v=>String(v).padStart(2,'0')).join(':')
}
export function localInput(t:number|null) {
  if(t==null)return ''
  const d=new Date(t*1000)
  return new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,19)
}
export async function timerRequest<T>(request:Requester,path:string,method='GET',data?:unknown):Promise<T>{
  const response=await request('/api/timer'+path,{method,headers:{'Content-Type':'application/json'},body:data===undefined?undefined:JSON.stringify(data)})
  const result=await response.json()
  if(!response.ok)throw Error(typeof result.detail==='string'?result.detail:'时间记录暂时无法读取或保存。')
  return result
}

export type TimerNotice = {id:number;message:string;at:number;written:number}
export function notificationFeedback(event:TimerNotice,now:number,initial:boolean) {
  const late=event.written-event.at>6 || now-event.at>8
  return {text:event.message+(late?'（补提醒 · '+localInput(event.at).replace('T',' ')+'）':''),sound:!initial&&!late}
}
export function correctionText(raw:string) {
  const e=JSON.parse(raw)
  return localInput(e.before.start)+' — '+localInput(e.before.end)+' → '+localInput(e.after.start)+' — '+localInput(e.after.end)+' · '+e.after.reason
}

/** Seconds originate from the server snapshot. The monotonic sample is only used
 * to interpolate a running interval between snapshots. All three views use this. */
export function timerDisplay(run: Run, extrapolated: number, now: number) {
  const target = run.seconds
  const interpolation = run.state === 'running' && Number.isFinite(extrapolated) ? Math.floor(extrapolated) : 0
  const measured = Math.max(0, run.work, interpolation)
  const work = target !== null && run.state === 'running' && run.policy !== 'continue'
    ? Math.min(measured, target) : measured
  const remaining = target === null ? null : Math.max(0, target - work)
  const overtime = target === null ? 0 : Math.max(0, work - target)
  const percent = target === null ? null : Math.min(100, Math.floor(100 * work / target))
  const eta = run.state === 'running' && remaining !== null && remaining > 0 ? now + remaining : null
  return {work, remaining, overtime, percent, eta}
}

export type TimerDisplay = ReturnType<typeof timerDisplay>
