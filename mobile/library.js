export function openLibrary() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open('zhiji-mobile', 1)
    request.onupgradeneeded = () => request.result.createObjectStore('notes', { keyPath: 'id' })
    request.onerror = () => reject(request.error)
    request.onsuccess = () => resolve(request.result)
  })
}

function transact(db, mode, operation) {
  return new Promise((resolve, reject) => {
    const tx = db.transaction('notes', mode)
    const request = operation(tx.objectStore('notes'))
    tx.oncomplete = () => resolve(request.result)
    tx.onabort = () => reject(tx.error || new Error('资料未保存'))
  })
}

export const listNotes = db => transact(db, 'readonly', store => store.getAll())
export const saveNote = (db, note) => transact(db, 'readwrite', store => store.put({
  ...note, id: note.id || crypto.randomUUID(), updated: Date.now()
}))
