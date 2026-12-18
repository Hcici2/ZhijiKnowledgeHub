import { Capacitor, registerPlugin } from '@capacitor/core'
import { openLibrary, listNotes } from './library.js'

export const native = Capacitor.getPlatform() === 'android'
const bridge = registerPlugin('KnowledgeStore')
export const vault=bridge
const webKey = 'zhiji-browser-library-v1'
export const tagList = text => [...new Set(text.split(/[,，、;；\s]+/u).filter(Boolean))]
const fold = text => text.normalize('NFKC').toLocaleLowerCase().trim()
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
    if (!old) return true
    if (Object.keys({...old,...n}).some(key => old[key] !== n[key]))
      throw new Error('同一笔记已有不同版本，已取消整批导入，原资料保留。')
    return false
  })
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
