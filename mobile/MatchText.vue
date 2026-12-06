<script setup>
import {computed} from 'vue'
const props=defineProps({text:String,query:String,excerpt:Boolean})
const pieces=computed(()=>{
  const text=props.text || ''
  const terms=(props.query||'').normalize('NFKC').toLowerCase().trim().split(/\s+/).filter(Boolean)
  if(!terms.length)return [{text,hit:false}]
  const chars=Array.from(text), map=[], hits=new Set()
  let normalized=''
  chars.forEach((c,i)=>{
    const part=c.normalize('NFKC').toLowerCase()
    normalized+=part
    for(let j=0;j<part.length;j++)map.push(i)
  })
  for(const t of terms){
    let start=0,index
    while((index=normalized.indexOf(t,start))>=0){
      for(let j=index;j<index+t.length;j++)hits.add(map[j])
      start=index+t.length
    }
  }
  const first=hits.values().next().value
  const start=props.excerpt && first!==undefined?Math.max(0,first-12):0
  const end=props.excerpt?start+180:chars.length
  const result=start?[{text:"…",hit:false}]:[]
  chars.slice(start,end).forEach((c,offset)=>{
    const i=start+offset
    const hit=hits.has(i),last=result.at(-1)
    if(last && last.hit===hit)last.text+=c
    else result.push({text:c,hit})
  })
  return result
})
</script>
<template><template v-for="(piece,i) in pieces" :key="i"><mark v-if="piece.hit">{{piece.text}}</mark><template v-else>{{piece.text}}</template></template></template>
