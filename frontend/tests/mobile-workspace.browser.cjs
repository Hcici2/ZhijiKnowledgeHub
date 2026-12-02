const assert = require('node:assert/strict')
const { chromium } = require(process.env.ZHIJI_PW || 'playwright')

async function run() {
  const origin = 'http://127.0.0.1:19488'
  const browser = await chromium.launch({ channel: 'msedge' })
  try {
    const page = await browser.newPage({ viewport: {width:390, height:844} })
    const login = await page.request.post(origin + '/api/auth/login', {headers:{Origin:origin}, data:{password:process.env.ZHIJI_TEST_PASSWORD}})
    assert.ok(login.ok())
    await page.goto(origin)
    const first = page.locator('.record-item').first()
    await first.waitFor()
    const rows = await page.locator('.record-item').evaluateAll(nodes => nodes.map(n=>n.getBoundingClientRect().toJSON()))
    const visible = rows.filter(r=>r.top>=0 && r.bottom<=844).length
    console.log('First note top:',rows[0].top,'complete notes:',visible)
    assert.ok(rows[0].top<=200 && visible>=3)
    const account = page.getByRole('button',{name:'账户菜单'})
    await account.click()
    await page.getByRole('button',{name:'修改密码',exact:true}).click()
    await page.getByLabel('当前密码').waitFor()
    await account.click()
    await page.getByRole('button',{name:'取消修改',exact:true}).click()
    await first.locator('.record-title-link').click()
    await page.getByRole('button',{name:'关闭笔记详情'}).click()
    await account.click()
    await page.getByRole('button',{name:'退出登录'}).click()
    await page.locator('.auth-screen').waitFor()
  } finally { await browser.close() }
}
run().catch(error=>{console.error(error);process.exitCode=1})
