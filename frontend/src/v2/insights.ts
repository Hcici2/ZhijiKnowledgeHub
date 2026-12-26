import {getLocalTodayStr} from './utils/date'
import type {Requester,Stats} from '../timer'
export type Insights = {
  days:Record<string,number>
  categories:{category:string,total:number}[]
  reviews:{day:string,excerpt:string,size:number}[]
  more:boolean
  featured:string
  total:number
  tasks:{title:string,due_date:string|null}[]
  taskCount:number
  done:number
  stats:Stats
  library:{active:number,inbox:number,pinned:number,trash:number}
}
export async function snapshot(request:Requester, day:string,page:number,q:string,signal:AbortSignal):Promise<Insights>{
  const get=async(url:string)=>{
    const response=await request('/api/'+url,{signal})
    if(!response.ok)throw Error('资料读取失败')
    return response.json()
  }
  const [data,library,stats]=await Promise.all([
    get('ui/insights?'+new URLSearchParams({day,page:String(page),q})),
    get('settings/overview'), get('timer/stats?day='+getLocalTodayStr())
  ])
  return {...data,library,stats}
}
