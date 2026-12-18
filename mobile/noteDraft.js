import { computed, ref, watch } from 'vue'
import { sameData } from './store.js'

export const draftKey = 'zhiji-mobile:draft:v1'

// Keep the top-level id and body readable by the existing Android backup reader.
// The edit baseline is local-only. It is never written into the note or sent to peers.
export function useNoteDraft({ message, storage = () => localStorage }) {
  const draft = ref(null)
  const dirty = ref(false)
  const cached = ref('')
  const saveState = ref('')
  const draftState = computed(() => saveState.value || cached.value)
  let ownedRaw = null
  let base
  let conflicted = false
  let change = 0

  function begin(note = null) {
    if (draft.value) return false
    const now = Date.now()
    conflicted = false
    base = note && JSON.parse(JSON.stringify(note))
    draft.value = note ? { ...note } : {
      id: crypto.randomUUID(), created: now, updated: now, deleted: 0,
      title: '', body: '', category: '', tags: ''
    }
    dirty.value = false
    cached.value = saveState.value = ''
    ownedRaw = null
    return true
  }

  function stash() {
    try {
      const store = storage()
      if (store.getItem(draftKey) !== ownedRaw) throw new Error('另一份草稿尚未处理')
      const next = JSON.stringify({ ...draft.value, _draftBase: base })
      store.setItem(draftKey, next)
      ownedRaw = next
      cached.value = '草稿已暂存'
      if (message.value === cacheFailure) message.value = ''
    } catch {
      cached.value = '暂存失败'
      message.value = cacheFailure
    }
  }
  const cacheFailure = '草稿未能暂存，请先保存笔记或复制正文再退出。'
  watch(draft, (v, old) => {
    if (!v || v !== old) return
    change++
    dirty.value = true
    saveState.value = ''
    stash()
  }, { deep: true, flush: 'sync' })

  function clearOwned() {
    if (ownedRaw === null) return true
    try {
      const store = storage()
      const raw = store.getItem(draftKey)
      if (raw !== null && raw !== ownedRaw) return false
      if (raw !== null) store.removeItem(draftKey)
      ownedRaw = null
      return true
    } catch { return false }
  }

  function recover(raw, notes) {
    if (!raw || draft.value) return false
    const { _draftBase, ...n } = JSON.parse(raw)
    if (typeof n.body !== 'string') throw new Error('草稿正文无效')
    const old = notes.find(row => row.id === n.id)
    ownedRaw = raw
    // A previous save may have committed before cache cleanup failed.
    if (old && sameData({ ...n, updated: old.updated }, old)) {
      if (!clearOwned()) message.value = '笔记已保存，但旧草稿未能清理。'
      return false
    }
    conflicted = false
    base = _draftBase === undefined && !old ? null : _draftBase
    const now = Date.now()
    draft.value = {
      title: '', tags: '', category: '', created: now, updated: now, deleted: 0,
      ...n, id: n.id || crypto.randomUUID()
    }
    dirty.value = true
    cached.value = '草稿已暂存'
    saveState.value = ''
    message.value = '已恢复上次草稿'
    return true
  }

  function discard() {
    if (!draft.value) return true
    if (saveState.value === '正在保存') return false
    if (dirty.value && !confirm('放弃未保存的修改？')) return false
    if (!clearOwned()) {
      message.value = '暂存草稿未能清理，已保留编辑内容。请重试或先保存笔记。'
      return false
    }
    draft.value = null
    dirty.value = false
    return true
  }

  async function commit(persist, notes) {
    if (!draft.value || saveState.value === '正在保存') return null
    const snapshot = { ...draft.value, updated: Date.now() }
    const observed = notes.find(n => n.id === snapshot.id) ?? null
    const before = change
    let expected = base
    if (expected === undefined || !sameData(expected, observed) || conflicted) {
      if (!confirm('原笔记已变化或无法核实旧版本。保留原笔记，将草稿另存为新笔记？')) {
        message.value = '草稿仍在编辑中，原笔记未改动。'
        return null
      }
      Object.assign(snapshot, { id: crypto.randomUUID(), created: snapshot.updated, deleted: 0 })
      expected = null
    }
    saveState.value = '正在保存'
    try {
      await persist([snapshot], expected)
    } catch (error) {
      if (error?.message?.includes('笔记已更新')) conflicted = true
      saveState.value = conflicted ? '版本有变化' : '保存失败'
      throw error
    }
    if (before !== change) {
      base = snapshot
      conflicted = false
      draft.value.id = snapshot.id
      draft.value.created = snapshot.created
      stash()
      message.value = '前一版已保存，新输入仍在编辑中。'
      return null
    }
    saveState.value = '已保存'
    dirty.value = false
    draft.value = null
    const cleaned = clearOwned()
    return { note: snapshot, cleaned }
  }

  return { draft, dirty, draftState, begin, recover, discard, commit }
}
