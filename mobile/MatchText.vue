<script setup>
import {computed} from 'vue'
const props=defineProps({text:String,query:String,excerpt:Boolean})
const limit=180
function windowFor(text,terms) {
  // Search the whole body, but only build a Unicode offset map and highlighted
  // spans for the visible excerpt. Avoid allocating even a character array
  // proportional to the source when browsing without a query.
  if (text.length<=limit) return text
  let start=0
  if (terms.length) {
    const folded=text.normalize('NFKC').toLowerCase()
    const term=terms.find(t=>folded.includes(t))
    const target=term ? folded.indexOf(term) : -1
    if (target>12) {
      let index=target
      // Prefer direct UTF-16 offsets. NFKC can expand characters before
      // the match, so remap the prefix when the original offset disagrees.
      if (text.slice(index,index+term.length).normalize('NFKC').toLowerCase()!==term) {
        index=0
        let offset=0
        for (const c of text) {
          offset+=c.normalize('NFKC').toLowerCase().length
          if (offset>target) break
          index+=c.length
        }
      }
      // 24 UTF-16 code units contain at least 12 Unicode code points.
      start=index-Array.from(text.slice(Math.max(0,index-24),index)).slice(-12).join('').length
    }
  }
  let end=start
  for(let i=0;i<limit && end<text.length;i++) end+=text.codePointAt(end)>0xffff?2:1
  return (start?'…':'')+text.slice(start,end)+(end<text.length?'…':'')
}
const pieces=computed(()=>{
  const terms=(props.query||'').normalize('NFKC').toLowerCase().trim().split(/\s+/).filter(Boolean)
  const original=props.text || ''
  const text=props.excerpt?windowFor(original,terms):original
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
  const result=[]
  chars.forEach((c,i)=>{
    const hit=hits.has(i),last=result.at(-1)
    if(last && last.hit===hit)last.text+=c
    else result.push({text:c,hit})
  })
  return result
})
</script>
<template><template v-for="(piece,i) in pieces" :key="i"><mark v-if="piece.hit">{{piece.text}}</mark><template v-else>{{piece.text}}</template></template></template>
