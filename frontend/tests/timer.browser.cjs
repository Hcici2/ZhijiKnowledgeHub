// Run only against a separately provisioned synthetic test profile.
const { chromium } = require(process.env.ZHIJI_PW || 'playwright')
const assert = require('node:assert/strict')
const { randomUUID } = require('node:crypto')

async function run() {
  const origin = process.env.ZHIJI_TIMER_TEST_ORIGIN
  if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(origin || '') || !process.env.ZHIJI_TIMER_TEST_PASSWORD) {
    throw Error('Explicit isolated origin and test credentials required')
  }
  const browser = await chromium.launch({channel:'msedge'})
  try {
    const ctx = await browser.newContext({serviceWorkers:'block'})
    const external = []
    await ctx.route('**/*', route => {
      if (new URL(route.request().url()).origin === origin) return route.continue()
      external.push(route.request().url())
      return route.abort()
    })
    const p = await ctx.newPage()
    p.setDefaultTimeout(10000)
    const api = async(path, method='GET', data) => {
      const result = await p.request.fetch(origin+'/api/'+path,{method,data,headers:{Origin:origin}})
      assert.ok(result.ok(), await result.text())
      return result.json()
    }
    await api('auth/login','POST',{password:process.env.ZHIJI_TIMER_TEST_PASSWORD})
    const suffix = randomUUID().slice(0,8)
    const label = '时间回归 '+suffix
    const record = (await api('records','POST',{content:'计时来源 '+suffix})).record
    const task = await api('tasks','POST',{title:label,record_id:record.id})
    await p.goto(origin)
    await p.locator('.nav-item[aria-label="待办事项"]').click()
    const row = p.locator('.task-row').filter({has:p.getByText(label,{exact:true})})
    await row.getByRole('button',{name:'开始',exact:true}).click()
    const strip=p.locator('.focus-strip')
    await strip.getByText(label,{exact:true}).waitFor()
    for (const width of [1440, 1280, 768, 390]) {
      await p.setViewportSize({width, height: 844})
      const pause = strip.getByRole('button', {name: '暂停', exact: true})
      await pause.click({trial: true})
    }
    await p.setViewportSize({width: 1280, height: 800})
    await p.reload()
    await p.route('**/api/timer/tasks/*/action', route => route.fulfill({
      status: 503, contentType: 'application/json', body: JSON.stringify({detail:'验收模拟暂不可用'})
    }), {times: 1})
    await strip.getByRole('button',{name:'暂停',exact:true}).click()
    await p.getByRole('status').filter({hasText:'验收模拟暂不可用'}).waitFor()
    assert.equal((await api('timer')).active.state, 'running')
    await strip.getByRole('button',{name:'暂停',exact:true}).click()
    await strip.getByRole('button',{name:'继续',exact:true}).click()
    await strip.getByText(label,{exact:true}).click()
    const d=p.locator('dialog.timer-sheet')
    await d.getByRole('button',{name:'结束计时',exact:true}).click()
    await d.getByRole('button',{name:'开始计时',exact:true}).waitFor()
    await d.getByText('计划与提醒',{exact:true}).click()
    await d.getByLabel('计划开始').fill('2026-12-05T09:00')
    await d.getByLabel('计划结束').fill('2026-12-05T09:30')
    await d.getByRole('button',{name:'保存计划'}).click()
    await d.getByText('计划已保存。').first().waitFor()
    const saved=await api('timer/tasks/'+task.id)
    assert.equal(saved.plan.end-saved.plan.start,1800)
    assert.equal(saved.runs.length,1)
    assert.deepEqual(saved.runs[0].intervals.map(i=>i.kind),['work','pause','work'])
    await d.getByRole('button',{name:'关闭',exact:true}).focus()
    await p.keyboard.press('Escape')
    await d.waitFor({state:'hidden'})
    await api('timer/tasks/'+task.id+'/action','POST',{action:'start',op_id:randomUUID(),seconds:4,policy:'complete'})
    await p.locator('.timer-notice').filter({hasText:'倒计时结束'}).waitFor()
    assert.ok((await api('tasks')).tasks.find(t=>t.id===task.id).completed_at)
    assert.deepEqual(external,[])
    console.log('PASS browser: local assets only, task entry, reload, pause/resume, plan, history, Escape, countdown notification and completion')
  } finally { await browser.close() }
}

run().catch(e=>{console.error(e);process.exitCode=1})
