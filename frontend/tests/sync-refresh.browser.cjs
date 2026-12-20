// Run after npm run build. Every URL is fulfilled locally, including simulated outages.
const { chromium } = require(process.env.ZHIJI_PW || 'playwright')
const assert = require('node:assert/strict')
const path = require('node:path')
const dist = path.resolve(__dirname, '../dist')
const origin = 'http://127.0.0.1:19977'

async function scenario(browser, outage) {
  const page = await browser.newPage({serviceWorkers: 'block'})
  const counts = {health: 0, status: 0, list: 0}
  const errors = []
  page.on('pageerror', error => errors.push(String(error)))
  const status = {
    enabled: true, running: true, protocol: 1, auto_sync: true, auto_reconnect: true,
    state: 'listening', devices: [], history: [], data_version: 0, available_addresses: []
  }
  await page.route('**/*', route => {
    const url = new URL(route.request().url())
    if (url.origin !== origin) return route.abort()
    const key = url.pathname
    if (key === '/' || /^\/assets\/[a-z0-9_.-]+$/i.test(key)) {
      return route.fulfill({ path: path.join(dist, key === '/' ? 'index.html' : key) })
    }
    const send = json => route.fulfill({json})
    if (key === '/api/auth/status') return send({ authenticated: true })
    if (key === '/api/health') {
      if (++counts.health === 1 && outage === 'health') return route.abort()
      return send({sync_integrated: true})
    }
    if (key === '/api/sync/check') {
      Object.assign(status, {running: true, state: 'connected', active_address: status.bind_address,
        devices: [
          {id:'synthetic-a', name:'新手机', online:true, last_seen:1700000500000, last_sync_at:0},
          {id:'synthetic-b', name:'旧手机', online:false, last_seen:1700000400000, last_sync_at:1700000100000}
        ],
        last_sync_at:1700000100000,
        available_addresses: [status.bind_address], active_port: 38999, last_error: ''})
      return send(status)
    }
    if (key === '/api/sync/status') {
      if (++counts.status === 1 && outage === 'status') return route.abort()
      return send(status)
    }
    if (key === '/api/records/search') {
      counts.list++
      return send({ success: true, records: [], page: 1, total: 0 })
    }
    return send({categories: [], searches: [], active: null, now: 100})
  })
  try {
    if (outage === 'manual') {
      Object.assign(status, {running: false, state: 'error', bind_address: '192.168.10.11',
        auto_reconnect: false, last_error: '自动重连已关闭，请点击重新连接。'})
      await page.goto(origin)
      await waitFor(() => counts.status, counts)
      const button = name => page.getByRole('button', {name, exact: true})
      await button('设置').first().click({timeout: 3000})
      await button('设备与同步').click({timeout: 3000})
      const address = page.getByLabel('监听网卡地址', {exact:true})
      assert.equal(await address.inputValue({timeout: 3000}), status.bind_address)
      await button('重新连接').click({timeout: 3000})
      await button('检查本机变更').waitFor({timeout: 3000})
      await page.locator('.sync-endpoint-chip').filter({hasText:'192.168.10.11:38999'}).waitFor({timeout: 3000})
      const first = page.locator('.sync-device-row').filter({hasText:'新手机'})
      const second = page.locator('.sync-device-row').filter({hasText:'旧手机'})
      assert.match(await first.innerText({timeout:3000}), /最近访问\s*\d{4}/)
      assert.match(await first.innerText(), /最近成功同步\s*尚未同步/)
      assert.match(await second.innerText(), /最近成功同步\s*\d{4}/)
      assert.doesNotMatch(await page.locator('.sync-center').innerText(), /已连接设备/)
      assert.deepEqual(errors, [])
      console.log('manual reconnect: retained pinned IP, disabled auto-reconnect, restored endpoint')
      return
    }
    await page.goto(origin)
    await waitFor(() => counts.list && counts.status >= (outage === 'status' ? 2 : 1), counts)
    assert.equal(counts.list, 1)
    status.data_version++
    await waitFor(() => counts.list > 1, counts)
    const checks = counts.status
    await waitFor(() => counts.status > checks, counts)
    assert.equal(counts.list, 2, 'unchanged version must not issue another reload')
    assert.deepEqual(errors, [])
    console.log(outage, counts)
  } finally {
    await page.close()
  }
}

async function waitFor(done, counts) {
  const deadline = Date.now() + 7500
  while (!done()) {
    assert.ok(Date.now() < deadline, JSON.stringify(counts))
    await new Promise(resolve => setTimeout(resolve, 100))
  }
}

;(async () => {
  const browser = await chromium.launch({channel: 'msedge'})
  try {
    await scenario(browser, 'manual')
    await scenario(browser, 'health')
    await scenario(browser, 'status')
  } finally { await browser.close() }
})().catch(error => { console.error(error); process.exitCode = 1 })
