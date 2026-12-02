const { chromium } = require(process.env.ZHIJI_PW || 'playwright')
const assert = require('node:assert/strict')

async function main() {
  const origin = 'http://127.0.0.1:19488'
  const browser = await chromium.launch({ channel: 'msedge' })
  try {
    const page = await browser.newPage()
    const login = await page.request.post(origin + '/api/auth/login', {
      headers: { Origin: origin }, data: { password: process.env.ZHIJI_TEST_PASSWORD }
    })
    assert.ok(login.ok())
    await page.goto(origin)
    await page.locator('.nav-item[aria-label="设置"]').click()
    const nav = page.getByRole('navigation', { name: '设置分类' })
    for (const group of await nav.getByRole('button').all()) {
      await group.click()
      assert.equal(await group.getAttribute('aria-current'), 'page')
      assert.equal(await page.locator('.settings-panel > section:visible').count(), 1)
    }
    await nav.getByRole('button', { name: '知识分类' }).click()
    const name = page.getByRole('textbox', { name: '分类名称' })
    await name.fill('未提交的分类')
    await nav.getByRole('button', { name: '本地备份' }).click()
    await nav.getByRole('button', { name: '知识分类' }).click()
    assert.equal(await name.inputValue(), '未提交的分类')
    await page.setViewportSize({ width: 390, height: 844 })
    await nav.getByRole('button', { name: '回收站策略' }).click()
    assert.ok(await page.getByRole('checkbox', { name: '30 天后自动清理' }).isVisible())
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0)
    console.log('PASS all eight settings groups, one active panel, retained input and narrow navigation')
  } finally { await browser.close() }
}
main().catch(error => { console.error(error); process.exitCode = 1 })
