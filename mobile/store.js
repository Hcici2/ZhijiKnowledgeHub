import { Capacitor, registerPlugin } from '@capacitor/core'
import { openLibrary, listNotes } from './library.js'

export const native = Capacitor.getPlatform() === 'android'
const bridge = registerPlugin('KnowledgeStore')
export const vault=bridge
const webKey = 'zhiji-browser-library-v1'
export const tagList = text => [...new Set(text.split(/[,，、;；\s]+/u).filter(Boolean))]
const fold = text => text.normalize('NFKC').toLocaleLowerCase().trim()
// The Windows saved_searches schema stores keyword, not the old mobile query.
// Date, view-specific predicates and desktop sort keys have no mobile equivalent.
export function sharedFilter(value) {
  const { keyword, query, category = '', tag = '' } = value
  const term = keyword ?? query ?? ''
  if ((value.view && value.view !== 'library') || value.date_from || value.date_to || value.order ||
      [term,category,tag].some(field => typeof field !== 'string') ||
      (tag && tagList(tag)[0] !== tag))
    throw new Error('此筛选含手机不支持的条件，请在电脑查看。当前筛选未更改。')
  return {query:term, category:category === '全部' ? '' : category, tag}
}
export function selectNotes(notes, query, category, tag, order) {
  const terms = fold(query).split(/\s+/).filter(Boolean)
  return notes.filter(n => !n.deleted && (!category || category === n.category) &&
    (!tag || tagList(n.tags).includes(tag)) &&
    terms.every(term => [n.title,n.body,n.category,n.tags].some(value => fold(value).includes(term))))
    .sort((a,b) => order === '标题' ? a.title.localeCompare(b.title, 'zh') :
      order === '最早创建' ? a.created - b.created : b.updated - a.updated)
}
export function validate(rows, legacy = false) {
  if (!Array.isArray(rows)) throw new Error('缺少笔记列表')
  const ids = new Set()
  return rows.map(row => {
    const n = { ...row }
    if (legacy) { n.created = n.updated; n.createdEstimated = true; n.deleted = 0 }
    if (!/^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i.test(n.id) || ids.has(n.id) ||
      ['title','body','category','tags'].some(key => typeof n[key] !== 'string') ||
      ['created','updated','deleted'].some(key => !Number.isSafeInteger(n[key]) || n[key] < 0))
      throw new Error('笔记标识、字段或日期异常，已停止写入')
    ids.add(n.id)
    return n
  })
}
export function sameData(a, b) {
  if (a === b) return true
  if (!a || !b || typeof a !== 'object' || typeof b !== 'object' || Array.isArray(a) !== Array.isArray(b)) return false
  const keys = Object.keys(a)
  return keys.length === Object.keys(b).length && keys.every(k =>
    Object.prototype.hasOwnProperty.call(b,k) && sameData(a[k], b[k]))
}
export function importNew(current, incoming) {
  const byId = new Map(current.map(n => [n.id,n]))
  return validate(incoming).filter(n => {
    const old = byId.get(n.id)
    if (!old) {
      // Native Vault.checkFiles verifies every referenced original in the write
      // transaction. A browser preview cannot restore files from metadata alone.
      if ('files' in n && (!Array.isArray(n.files) || n.files.some(f => !native ||
        typeof f?.name !== 'string' || !f.name || typeof f.hash !== 'string' || !/^[0-9a-f]{64}$/.test(f.hash))))
        throw new Error('附件引用无法核验，请使用手机完整备份恢复。')
      return true
    }
    if (!sameData(old,n))
      throw new Error('同一笔记已有不同版本，已取消整批导入，原资料保留。')
    return false
  })
}
// Stable keyset pages keep note bodies out of account save responses.
export async function accountPages(uid,since=-1,keep='',search='',valid=()=>true) {
  const rows=[]
  let after=''
  for(;;){
    const page=await bridge.page({uid,after,since})
    if(!valid())return []
    for(const n of page.notes){
      if(search){
        if(selectNotes([n],search,'','','').length)rows.push(n.id)
      }else if(n.id!==keep && n.body.length>180){
        rows.push({...n,body:Array.from(n.body).slice(0,160).join(''),files:[],_brief:true})
      }else rows.push(n)
    }
    if(page.notes.length<64)return rows
    if(page.after<=after)throw Error('分页游标无效')
    after=page.after
  }
}
export async function openStore() {
  if (native) {
    const state = await bridge.read()
    if (state.migrated) return state
  } else if (localStorage.getItem(webKey)) return webRead()
  const db = await openLibrary()
  let legacy
  try { legacy = await listNotes(db) } finally { db.close() }
  const notes = validate(legacy, true)
  if (native) return bridge.write({ migrate:true, backup:JSON.stringify(legacy), notes })
  localStorage.setItem(webKey, JSON.stringify(notes))
  return webRead()
}
function webRead() {
  return { notes:JSON.parse(localStorage.getItem(webKey)), version:'浏览器预览', build:null }
}
export async function writeNotes(rows, expectedNote) {
  if(rows.some(n=>n._brief))throw Error('请重新读取完整笔记')
  const notes = validate(rows)
  const bases = Array.isArray(expectedNote) ? expectedNote : [expectedNote]
  if (bases.length !== notes.length || bases.some((base,i) => base !== null && base?.id !== notes[i].id))
    throw new Error('缺少要保存的笔记基线，已保留原资料。')
  if (native) return bridge.write(Array.isArray(expectedNote) ? { notes, expectedNotes:bases } : { notes, expectedNote })
  const all = new Map(webRead().notes.map(n => [n.id,n]))
  if (notes.some((n,i) => !sameData(all.get(n.id) ?? null, bases[i])))
    throw new Error('笔记已更新，请保留草稿并另存副本')
  notes.forEach(n => all.set(n.id,n))
  localStorage.setItem(webKey,JSON.stringify([...all.values()]))
  return webRead()
}
export async function exportNotes(notes) {
  const text = JSON.stringify({ format:'zhiji-mobile', schema:1, notes }, null, 2)
  if (native) return bridge.exportFile({ text })
  const url = URL.createObjectURL(new Blob([text],{type:'application/json'}))
  const link = Object.assign(document.createElement('a'),{href:url,download:'知己笔记备份.json'})
  link.click()
  setTimeout(() => URL.revokeObjectURL(url),1000)
}
