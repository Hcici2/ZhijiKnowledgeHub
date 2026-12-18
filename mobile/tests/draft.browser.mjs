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
  page.setDefaultTimeout(4500)
  const key = 'zhiji-mobile:draft:v1'
  // Synthetic storage failures in the real mounted App + Writer. No user profile.
  await page.addInitScript(key => {
    for (const method of ['getItem','setItem','removeItem']) {
      const original = Storage.prototype[method]
      Storage.prototype[method] = function(k,...args) {
        if (k===key && (window.fault===method || (method==='getItem' && sessionStorage.failRead)))
          throw new DOMException('草稿存储已满', 'QuotaExceededError')
        if (k==='zhiji-browser-library-v1' && window.fault==='save' && method==='setItem')
          throw new Error('合成写入失败')
        return original.call(this,k,...args)
      }
    }
  },key)
  await page.goto('http://127.0.0.1:' + server.address().port)
  for(const mode of ['light','dark']){
    await page.emulateMedia({colorScheme:mode})
    const ratio=await page.getByRole('searchbox').evaluate(input=>{
      const hint=getComputedStyle(input,'::placeholder')
      const rgb=value=>value.match(/[.0-9]+/g).slice(0,3).map(Number)
      const luminance=color=>rgb(color).map(v=>v/255)
        .map(c=>c<=.04045 ? c/12.92 : ((c+.055)/1.055)**2.4)
        .reduce((sum,v,i)=>sum+v*[.2126,.7152,.0722][i],0)
      const fg=luminance(hint.color),bg=luminance(getComputedStyle(input.form).backgroundColor)
      return Number(hint.opacity)===1 ? (Math.max(fg,bg)+.05)/(Math.min(fg,bg)+.05) : 0
    })
    console.log('S25',mode,'search placeholder on wash',ratio.toFixed(2))
    assert.ok(ratio>=4.5)
  }
  await page.emulateMedia({colorScheme:'light'})
  await page.getByText('新建笔记').click()
  const body = page.getByLabel('正文')
  const save = page.getByRole('button',{name:'保存笔记'})
  const fault = value => page.evaluate(value => { window.fault=value },value)
  const back = accept => page.evaluate(accept => {
    let prompts=0
    const old=window.confirm
    window.confirm=()=>{prompts++;return accept}
    try { window.zhijiBack();return prompts } finally { window.confirm=old }
  },accept)
  // First keystroke fails. Declining the Android back action must keep the editor.
  await fault('setItem')
  await body.fill('只能保留在内存的修改')
  await page.getByText('暂存失败',{exact:true}).waitFor()
  assert.equal(await back(false),1)
  assert.equal(await body.inputValue(),'只能保留在内存的修改')
  await fault('save')
  await save.click()
  await page.getByText(/合成写入失败/).waitFor()
  assert.equal(await back(false),1)
  assert.equal(await body.inputValue(),'只能保留在内存的修改')
  await fault('')
  await body.fill('已暂存的版本')
  await fault('setItem')
  await body.fill('新修改未能暂存')
  assert.equal(await back(false),1)
  assert.equal(await body.inputValue(),'新修改未能暂存')
  await fault('getItem')
  assert.equal(await back(false),1)
  await fault('removeItem')
  assert.equal(await back(true),1)
  assert.equal(await body.inputValue(),'新修改未能暂存')
  await fault('')
  assert.equal(await back(true),1)
  await page.getByText('新建笔记').click()
  assert.equal(await back(false),0)
  await page.getByText('新建笔记').click()
  await body.fill('冷启动缓存读取故障')
  await page.evaluate(()=>{sessionStorage.failRead='1'})
  await page.reload()
  await page.getByText(/草稿读取失败/).waitFor()
  await page.evaluate(()=>{delete sessionStorage.failRead})
  await page.reload()
  assert.equal(await body.inputValue(),'冷启动缓存读取故障')
  await fault('removeItem')
  await save.click()
  await page.getByRole('heading',{name:'阅读',exact:true}).waitFor()
  await page.getByText(/笔记已保存.*草稿/).waitFor()
  await fault('')
  await page.reload()
  await page.getByRole('button',{name:/冷启动缓存读取故障/}).waitFor()
  assert.equal(await body.count(),0)
  await page.getByText('新建笔记').click()
  console.log('PASS first-write quota, cache read/remove, failed save, Android back callback, confirmed discard and stale cache recovery')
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
  const search = page.getByRole('searchbox')
  await search.fill('未知词')
  await page.getByText('没有匹配的笔记').waitFor()
  await search.evaluate(el => {
    el.dispatchEvent(new CompositionEvent('compositionstart', {bubbles:true}))
    el.value = '草稿'
    el.dispatchEvent(new InputEvent('input',{bubbles:true,isComposing:true}))
    el.dispatchEvent(new CompositionEvent('compositionend',{bubbles:true,data:'草稿'}))
  })
  await search.press('Enter')
  const item = page.getByRole('button',{name:/尚未保存的验收草稿/})
  await item.waitFor()
  assert.equal(await item.locator('mark').first().textContent(),'草稿')
  await page.getByRole('button',{name:'清除关键词'}).click()
  await item.click()
  await page.getByRole('heading',{name:'阅读',exact:true}).waitFor()
  page.once('dialog',d=>d.accept())
  await page.getByText('移入回收站').click()
  await page.getByRole('button',{name:'设置',exact:true}).click()
  await page.getByRole('button',{name:/回收站/}).click()
  await page.getByRole('button',{name:'恢复',exact:true}).click()
  await page.getByText('回收站为空').waitFor()
  await page.getByLabel('返回').click()
  const download=page.waitForEvent('download')
  await page.getByText('导出笔记备份').click()
  const path=await (await download).path()
  await page.locator('input[type=file]').setInputFiles(path)
  await page.getByText('此备份中的笔记均已存在').waitFor()
  await page.getByRole('button',{name:'知识库',exact:true}).click()
  if(process.env.ZHIJI_SCREENSHOTS){
    for(const [title,body,cat,tags] of [
      ['拆解一段舒服的步行路线','从树荫下穿过小巷，再沿河回家。下次想比较上午和傍晚的光线。','生活','散步，观察'],
      ['阅读中的三个问题','作者试图回答什么？哪一段改变了我的看法？有什么值得明天试一次？','学习','读书'],
      ['十二月的写作计划','每天留十分钟记录一件具体的小事，周末再挑一篇展开。','写作','计划']
    ]){
      await page.getByText('新建笔记',{exact:true}).click()
      for(const [label,value] of [['标题',title],['正文',body]])
        await page.getByLabel(label,{exact:true}).fill(value)
      await page.getByRole('button',{name:/选择分类/}).click()
      await page.getByLabel('搜索或新建分类').fill(cat)
      await page.getByLabel('搜索或新建分类').press('Enter')
      await page.getByRole('button',{name:'＋ 标签'}).click()
      await page.getByLabel('标签',{exact:true}).fill(tags)
      await page.getByLabel('标签',{exact:true}).press('Enter')
      if(cat==='写作'){
        await page.setViewportSize({width:390,height:430})
        const editor=page.getByLabel('正文')
        await editor.fill((body+'\n').repeat(25))
        await editor.press('Control+End')
        const box=await editor.boundingBox()
        const toolbar=await page.getByText('保存笔记').boundingBox()
        assert.ok(toolbar.y+toolbar.height<=box.y && box.y+box.height<=431)
        await page.screenshot({path:resolve(process.env.ZHIJI_SCREENSHOTS,'editor-short-viewport.png')})
        await page.setViewportSize({width:390,height:844})
        await page.getByRole('button',{name:/写作 ▾/}).click()
        await page.screenshot({path:resolve(process.env.ZHIJI_SCREENSHOTS,'category-panel.png')})
        await page.getByRole('dialog').getByRole('button',{name:'取消'}).click()
        await editor.fill(body)
      }
      await page.getByText('保存笔记').click()
      await page.getByRole('heading',{name:'阅读',exact:true}).waitFor()
      await page.getByLabel('返回').click()
    }
    await page.screenshot({path:resolve(process.env.ZHIJI_SCREENSHOTS,'library-390.png')})
    await page.getByRole('button',{name:/十二月的写作计划/}).click()
    await page.screenshot({path:resolve(process.env.ZHIJI_SCREENSHOTS,'reader-390.png')})
    await page.getByLabel('返回').click()
    await page.emulateMedia({colorScheme:'dark'})
    await page.screenshot({path:resolve(process.env.ZHIJI_SCREENSHOTS,'dark-390.png')})
  }
  const article='春'.repeat(5000)+'🌸ＡＢＣ本末'+ '冬'.repeat(500)
  await page.getByRole('button',{name:'新建笔记'}).click()
  await body.fill(article)
  await save.click()
  await page.getByRole('heading',{name:'阅读',exact:true}).waitFor()
  assert.equal(await page.locator('article .body').textContent(),article)
  await page.getByLabel('返回').click()
  const first=page.locator('.entry').first()
  for(const selector of ['span','strong']){
    const length=Array.from(await first.locator(selector).textContent()).length
    console.log('S18',selector,'Unicode code points in DOM:',length)
    assert.ok(length<=182)
  }
  await search.fill('abc 本末')
  assert.equal(await page.locator('.entry').count(),1)
  assert.equal(await first.locator('span mark').first().textContent(),'ＡＢＣ本末')
  assert.match(await first.locator('span').textContent(),/🌸ＡＢＣ本末/)
  assert.ok(Array.from(await first.locator('span').textContent()).length<=182)
  await first.click()
  assert.equal(await page.locator('article .body').textContent(),article)
  console.log('PASS S18 bounded DOM, normalized highlight near end and unchanged full article')
  console.log('PASS draft survives reload, cancel can be declined, save clears draft')
} finally {
  await browser?.close()
  server.close()
}
