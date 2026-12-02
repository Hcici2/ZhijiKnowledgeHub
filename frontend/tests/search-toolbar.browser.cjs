const { chromium } = require(process.env.ZHIJI_PW || 'playwright')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

async function run() {
  const [stage, output] = process.argv.slice(2)
  assert.ok(['before', 'after'].includes(stage))
  fs.mkdirSync(output, { recursive: true })
  const origin = 'http://127.0.0.1:19486'
  const browser = await chromium.launch({ channel: 'msedge' })
  try {
    const page = await browser.newPage()
    const login = await page.request.post(origin + '/api/auth/login', {
      headers: { Origin: origin }, data: { password: process.env.ZHIJI_TEST_PASSWORD },
    })
    assert.ok(login.ok())
    const divider = page.getByRole('separator', { name: '调整笔记列表宽度' })
    const search = page.getByRole('searchbox', { name: '搜索知识库' })
    for (const width of [1440, 1280]) {
      await page.setViewportSize({ width, height: width === 1440 ? 900 : 800 })
      await page.goto(origin)
      await page.locator('.library-scroll-region[aria-busy=false] .record-item').first().waitFor()
      for (const target of [280, 350, 540]) {
        await divider.hover()
        const start = await divider.boundingBox()
        const left = await divider.evaluate(el => el.parentElement.getBoundingClientRect().left)
        await page.mouse.move(start.x + start.width / 2, start.y + 20)
        await page.mouse.down()
        await page.mouse.move(left + target, start.y + 20, { steps: 4 })
        await page.mouse.up()
        const actual = Number(await divider.getAttribute('aria-valuenow'))
        const available = await divider.evaluate(el => el.parentElement.getBoundingClientRect().width)
        assert.equal(actual, Math.min(target, Math.floor(available * .47)))
        for (const query of ['', '阅读']) {
          await search.fill(query)
          const result = await page.locator('.query-line').evaluate(form => {
            const submit = form.querySelector('button[type=submit]')
            const range = document.createRange()
            range.selectNodeContents(submit)
            const box = form.getBoundingClientRect()
            const controls = [...form.querySelectorAll('input,button')].map(el => el.getBoundingClientRect())
            return { lines: range.getClientRects().length, fits: controls.every((r,i) => r.left >= box.left && r.right <= box.right && r.width > 0 && (!i || r.left >= controls[i-1].right - 1)) }
          })
          console.log(width, target, actual, Boolean(query), JSON.stringify(result))
          if (stage === 'after') {
            assert.equal(result.lines, 1)
            assert.ok(result.fits)
          }
        }
        await page.screenshot({path:path.join(output, stage + '-' + width + '-' + actual + '.png')})
        await page.getByRole('button',{name:'清除搜索',exact:true}).click()
      }
    }
    if (stage === 'before') return
    await search.fill('阅读')
    await search.press('Enter')
    await page.locator('.record-item').first().waitFor()
    const toggle = page.locator('.query-options > button[aria-pressed]')
    await toggle.click()
    await page.locator('.record-item').first().click()
    await page.locator('.batch-controls input[type=date]').fill('2026-12-03')
    let release
    const blocked = new Promise(resolve => { release = resolve })
    await page.route('**/api/records/move-date', async route => {
      await blocked
      await route.fulfill({ status: 503, json: { detail: '验收模拟失败' } })
    })
    await page.getByRole('button',{name:'移动 1 条',exact:true}).click()
    await page.waitForSelector('.query-options > button[aria-pressed]:disabled')
    assert.equal(await toggle.evaluate(el => getComputedStyle(el).cursor),'wait')
    await page.screenshot({path:path.join(output,'after-busy.png')})
    release()
    await page.waitForSelector('.query-options > button[aria-pressed]:enabled')
    await toggle.click()
    assert.equal(await toggle.getAttribute('aria-pressed'),'false')
    assert.equal(await search.inputValue(),'阅读')
    await toggle.click()
    assert.equal(await page.locator('.record-item input:checked').count(),0)
    console.log('PASS busy feedback, recovery, selection reset and search retention')
  } finally { await browser.close() }
}
run().catch(error => { console.error(error); process.exitCode = 1 })
