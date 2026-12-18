import { test, before, after } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'

// Compile the actual App setup without mounting browser UI or contacting a backend.
const root = fileURLToPath(new URL('..', import.meta.url))
let App, server
before(async () => {
  server = await createServer({
    root, configFile: false, appType: 'custom', logLevel: 'error',
    server: { middlewareMode: true, hmr: false, watch: null },
    optimizeDeps: { noDiscovery: true },
    plugins: [{
      name: 'inspect-sync-loaders',
      transform(code, id) {
        if (id.endsWith('/src/App.vue')) return code.replace('</script>',
          'defineExpose({authState,activeView,libraryMode,linkedRecord,detailOpen,loadLinkRecord,loadDailyReview,loadTasks,loadRecords,allTasks,records,dailyReviewSaved,selectedDay,readerRemoteDeleted,applySilentSyncRefresh,syncWatcher})\n</script>')
      }
    }, vue()]
  })
  App = (await server.ssrLoadModule('/src/App.vue')).default
})
after(async () => { await server?.close() })

async function setup() {
  let state
  const app = createSSRApp({
    setup(props, ctx) {
      App.setup(props, { ...ctx, expose: value => { state = value } })
      return () => null
    }
  })
  await renderToString(app)
  state.authState.value = 'ready'
  return state
}


const record = { id: 1, title: '标题', content: '合成正文', category: '测试', created_at: '2026-12-18' }
const responses = {
  '/api/tasks': {tasks: ['任务']},
  '/api/records/search': {success: true, records: [record], page: 1, total: 1},
  '/api/records/1/links': {record, links: []},
  '/api/categories': {categories: []},
  '/api/attachments': {attachments: []},
  '/api/settings/overview': {},
  '/api/records/calendar': {days: {}},
}
const tick = () => new Promise(resolve => setImmediate(resolve))

for (const [name, load, check] of [
  ['任务', s => s.loadTasks(true), s => s.allTasks.value[0] === '任务'],
  ['笔记', s => s.loadRecords(undefined, true), s => s.records.value[0]?.id === 1],
  ['详情', s => s.loadLinkRecord(1, true, true), s => s.linkedRecord.value?.id === 1],
  ['回顾', s => s.loadDailyReview(s.selectedDay.value, true), s => s.dailyReviewSaved.value[s.selectedDay.value] === '新回顾']
]) {
  test(name + '仅在读取失败时通知同步协调器重试', async t => {
    const s = await setup()
    let offline = true
    t.mock.method(globalThis, 'fetch', async url => {
      if (offline) throw Error('offline')
      const body = url.startsWith('/api/daily-reviews/') ? {content: '新回顾'} : responses[url.split('?')[0]]
      return Response.json(body)
    })
    assert.equal(await load(s), false)
    offline = false
    assert.notEqual(await load(s), false)
    assert.ok(check(s))
  })
}

test('详情远端删除是有效刷新，保留本地可见内容并显示删除提示', async t => {
  const s = await setup()
  s.linkedRecord.value = record
  t.mock.method(globalThis, 'fetch', async () => Response.json({}, {status: 404}))
  assert.notEqual(await s.loadLinkRecord(1, true, true), false)
  assert.equal(s.readerRemoteDeleted.value, true)
  assert.equal(s.linkedRecord.value.id, 1)
})

for (const transient of [false, true]) {
  test('真实 App 静默刷新在' + (transient ? '失败重试后' : '首次成功后') + '不重复请求', async t => {
    const s = await setup()
    s.activeView.value = 'tasks'
    let calls = 0
    const status = {enabled: true, running: true, data_version: 0}
    t.mock.method(globalThis, 'fetch', async url => {
      if (url === '/api/sync/status') return Response.json(status)
      assert.equal(url, '/api/tasks')
      if (++calls === 1 && transient) throw Error('offline')
      return Response.json(responses[url])
    })
    const w = s.syncWatcher
    try {
      w.start()
      await tick()
      for (let i = 0; i < 5; i++) {
        w.ingestStatus({...status, data_version: 1})
        await tick()
      }
      assert.equal(calls, transient ? 2 : 1)
      assert.equal(w.getState().deferredVersion, null)
      assert.equal(s.allTasks.value[0], '任务')
    } finally {
      w.stop()
    }
  })
}

test('迟到的失败响应不改变最新任务与成功状态', async t => {
  const s = await setup()
  const late = Promise.withResolvers()
  let n = 0
  t.mock.method(globalThis, 'fetch', async () => ++n === 1 ? late.promise : Response.json(responses['/api/tasks']))
  const first = s.loadTasks(true)
  assert.notEqual(await s.loadTasks(true), false)
  late.reject(Error('stale'))
  assert.notEqual(await first, false)
  assert.equal(s.allTasks.value[0], '任务')
})

for (const [name, key] of [['日历统计', '/api/records/calendar'], ['笔记关联附件', '/api/attachments']]) {
  test(name + '静默读取出错不会误报成功', async t => {
    const s = await setup()
    s.activeView.value = 'library'
    s.libraryMode.value = 'calendar'
    s.linkedRecord.value = record
    s.detailOpen.value = true
    let fail = true
    t.mock.method(globalThis, 'fetch', async url => {
      const path = url.split('?')[0]
      if (fail && path === key) throw Error('offline')
      const data = url.startsWith('/api/daily-reviews/') ? {content: '新回顾'} : responses[path]
      return Response.json(data)
    })
    await assert.rejects(s.applySilentSyncRefresh(), /自动重试/)
    fail = false
    await s.applySilentSyncRefresh()
  })
}
