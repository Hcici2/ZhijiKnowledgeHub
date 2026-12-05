import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import { readFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { extname, resolve, sep } from 'node:path'

const require = createRequire(import.meta.url)
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const root = resolve('dist')
const server = createServer(async (req, res) => {
  const pathname = new URL(req.url, 'http://localhost').pathname
  const file = resolve(root, '.' + (pathname === '/' ? '/index.html' : pathname))
  if (!file.startsWith(root + sep)) return res.writeHead(404).end()
  try {
    const body = await readFile(file)
    const mime = { '.js': 'text/javascript', '.css': 'text/css', '.html': 'text/html' }
    res.writeHead(200, { 'Content-Type': mime[extname(file)] }).end(body)
  } catch {
    res.writeHead(404).end()
  }
})
await new Promise(done => server.listen(0, '127.0.0.1', done))
let browser
try {
  browser = await chromium.launch({ channel: 'msedge' })
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } })
  await page.goto('http://127.0.0.1:' + server.address().port)
  await page.getByText('新建笔记').click()
  const body = page.getByLabel('正文')
  await body.fill('尚未保存的验收草稿')
  await page.reload()
  assert.equal(await body.inputValue(), '尚未保存的验收草稿')
  page.once('dialog', dialog => dialog.dismiss())
  await page.getByText('取消').click()
  assert.equal(await body.inputValue(), '尚未保存的验收草稿')
  await page.getByText('保存笔记').click()
  await page.reload()
  await page.getByRole('button', { name: /尚未保存的验收草稿/ }).waitFor()
  assert.equal(await body.count(), 0)
  console.log('PASS draft survives reload, cancel can be declined, save clears draft')
} finally {
  await browser?.close()
  server.close()
}
