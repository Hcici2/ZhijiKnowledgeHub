export type Note={id:string,title:string,body:string,created:number,updated:number,deleted:number,category:string,tags:string,files:never[]}
export type Edit={doc:Note,base:number,previous?:string,conflict?:string}
type Push=Edit & {op:string}
type Entry={seq:number,doc:Note}
export type Book={cp:number,queue:Push[],notes:Record<string,Entry>,conflicts:Push[],receipts:Record<string,number>,last:number}
export function blank():Book{return {cp:0,queue:[],notes:{},conflicts:[],receipts:{},last:0}}

// Apply acknowledgements and incoming changes in one durable local commit.
export function receive(book:Book,r:{receipt?:{op:string,seq:number,conflict:boolean},changes:Entry[]}){
  const ack=r.receipt
  if(ack){
    const first=book.queue.shift()
    if(!first||ack.op!==first.op)throw Error('unexpected receipt')
    const id=first.doc.id
    if(ack.conflict){
      book.conflicts.push(first,...book.queue.filter(p=>p.doc.id===id))
      book.queue=book.queue.filter(p=>p.doc.id!==id)
    }else{
      book.receipts[first.op]=ack.seq
      const follow=book.queue.find(p=>p.doc.id===id)
      if(follow)follow.base=ack.seq
    }
  }
  for(const entry of r.changes){
    if(entry.seq<=book.cp)throw Error('checkpoint')
    book.notes[entry.doc.id]=entry
    book.cp=entry.seq
  }
  book.last=Date.now()
}
