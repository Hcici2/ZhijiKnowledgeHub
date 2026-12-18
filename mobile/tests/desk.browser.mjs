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
  // Synthetic bridge responses exercise the real Vue templates; SQLite and transitions
  // have independent Android host tests. No desktop fallback is shipped in the APK.
  await page.addInitScript(()=>{
    window.androidBridge={}
    const now=Date.now(),day=new Date(now);day.setMinutes(day.getMinutes()-8)
    const task={id:'test-task',kind:'task',title:'整理本周阅读笔记',plan:+day,due:now+3600000,budget:1500000,note:'sample'}
    const run={id:'test-run',kind:'active',task:task.id,created:+day,target:1500000,intervals:[{start:+day,elapsed:100,boot:2,work:true}]}
    const rows=[task,run,{id:'second',kind:'task',title:'整理访谈提纲',due:now+7200000}]
    let review
    window.remoteReview=body=>{
      const d=new Date()
      const day=d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0')
      review={kind:'review',day,body}
      document.dispatchEvent(new Event('visibilitychange'))
    }
    const methods=['read','desk','lockSetting','write']
    window.Capacitor={PluginHeaders:[{name:'KnowledgeStore',methods:methods.map(name=>({name,rtype:'promise'}))}],
      nativePromise:async(_,name,data)=>{
        if(name==='read')return {migrated:true,shared:[
          {id:'a',kind:'setting',value:{name:'电脑多词',view:'library',keyword:'阅读 时间',tag:'研究',category:'学习'}},
          {id:'b',kind:'setting',value:{name:'单词',view:'library',keyword:'观察'}},
          {id:'c',kind:'setting',value:{name:'近一周',view:'recent'}}
        ],version:'0.1.4-test',build:5,notes:[{id:'sample',title:'本周阅读摘记',body:'关于时间的观察',tags:'研究',category:'学习',created:now,updated:now}]}
        if(name==='write'){await new Promise(resolve=>window.finishWrite=resolve);return {notes:data.notes}}
        if(name==='lockSetting')return {enabled:false}
        if(data.op==='review'){
          if(window.failReview)throw new Error('本次保存失败')
          if(window.delayReview)await new Promise(resolve=>window.resumeReview=resolve)
          if(data.expectedBody!==(review?.body||''))throw new Error('回顾已更新，请先比较再保存')
          review={kind:'review',day:data.day,body:data.body}
        }
        return {wall:Date.now(),elapsed:480100,boot:2,rows:review?[...rows,review]:rows,notifications:true}
      }}
  })
  await page.goto('http://127.0.0.1:'+server.address().port)
  await page.getByRole('button',{name:'任务',exact:true}).click()
  await page.getByRole('progressbar').waitFor()
  assert.equal(await page.getByRole('button',{name:'结束计时',exact:true}).count(),1)
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true)
  const snap=async name=>{if(process.env.ZHIJI_SCREENSHOTS)await page.screenshot({path:resolve(process.env.ZHIJI_SCREENSHOTS,name)})}
  await snap('tasks-390.png')
  await page.getByRole('button',{name:'每日回顾',exact:true}).click()
  page.setDefaultTimeout(4500)
  const review=page.getByLabel('回顾正文')
  await page.evaluate(()=>window.remoteReview('同日远端更新'))
  await page.getByRole('button',{name:/^\d{4}-\d{2}-\d{2}$/}).waitFor()
  assert.equal(await review.inputValue(),'同日远端更新')
  await review.fill('本机草稿')
  await page.evaluate(()=>window.remoteReview('远端再次更新'))
  await page.getByText('远端再次更新',{exact:true}).waitFor()
  assert.equal(await review.inputValue(),'本机草稿')
  assert.ok(await page.getByRole('button',{name:'保存回顾'}).isDisabled())
  page.once('dialog', d=>d.dismiss())
  await page.getByRole('button',{name:'知识库',exact:true}).click()
  assert.equal(await review.inputValue(),'本机草稿')
  await page.getByRole('button',{name:'合并到草稿'}).click()
  assert.equal(await review.inputValue(),'远端再次更新\n\n本机草稿')
  await page.getByLabel('回顾正文').fill('整理阅读时，我发现上午的专注时间更完整。明天继续按章节记录。')
  const saveReview=page.getByRole('button',{name:'保存回顾'})
  const original=await review.inputValue()
  await page.evaluate(()=>{window.failReview=true})
  await saveReview.click()
  await page.getByText('本次保存失败').waitFor()
  assert.equal(await review.inputValue(),original)
  assert.ok(await saveReview.isEnabled())
  await page.evaluate(()=>{window.failReview=false;window.delayReview=true})
  await saveReview.click()
  await page.waitForFunction(()=>!!window.resumeReview)
  assert.ok(await review.isDisabled())
  assert.ok(await page.getByLabel('回顾日期').isDisabled())
  assert.ok(await page.getByRole('button',{name:'插入模板'}).isDisabled())
  await page.evaluate(()=>{window.remoteReview('保存期间修改');window.resumeReview()})
  await page.getByText('保存期间修改',{exact:true}).waitFor()
  assert.equal(await review.inputValue(),original)
  page.once('dialog',d=>d.dismiss())
  await page.getByRole('button',{name:'载入同步版'}).click()
  assert.equal(await review.inputValue(),original)
  await page.evaluate(()=>{window.delayReview=false})
  await page.getByRole('button',{name:'合并到草稿'}).click()
  await saveReview.click()
  await page.waitForFunction(()=>!document.querySelector('textarea').disabled)
  assert.ok(await saveReview.isDisabled())
  assert.equal(await review.inputValue(),'保存期间修改\n\n'+original)
  const dateInput=page.getByLabel('回顾日期')
  const today=await dateInput.inputValue()
  await dateInput.fill('2001-02-03')
  assert.equal(await review.inputValue(),'')
  await dateInput.fill(today)
  assert.equal(await review.inputValue(),'保存期间修改\n\n'+original)
  console.log('PASS S15 clean refresh, dirty comparison, navigation cancel, failed save, remote write during save and merge')
  await snap('review-390.png')
  await page.getByRole('button',{name:'知识库',exact:true}).click()
  await page.getByRole('button',{name:/筛选与排序/}).click()
  const shared=page.getByLabel('已同步筛选')
  const search=page.getByLabel('搜索笔记')
  await page.getByLabel('排序',{exact:true}).selectOption('最早创建')
  await shared.selectOption('a')
  assert.equal(await search.inputValue(),'阅读 时间')
  assert.equal(await page.getByLabel('标签',{exact:true}).inputValue(),'研究')
  assert.equal(await page.locator('.entry').count(),1)
  await shared.selectOption('c')
  await page.getByText(/未更改/).waitFor()
  assert.equal(await search.inputValue(),'阅读 时间')
  assert.equal(await page.getByLabel('标签',{exact:true}).inputValue(),'研究')
  await shared.selectOption('b')
  assert.equal(await page.getByLabel('标签',{exact:true}).inputValue(),'')
  assert.equal(await page.getByLabel('分类',{exact:true}).inputValue(),'')
  assert.equal(await page.getByLabel('排序',{exact:true}).inputValue(),'最早创建')
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true)
  await snap('shared-search-390.png')
  await page.getByRole('button',{name:'清除关键词'}).click()
  await page.getByRole('button',{name:/筛选与排序/}).click()
  console.log('PASS S17 synced filters, unsupported view notice, cleared stale tag and local sorting')
  await page.getByRole('button',{name:'知识库',exact:true}).click()
  await page.getByRole('button',{name:'新建笔记'}).click()
  await page.getByLabel('正文',{exact:true}).fill('持久化期间保护这份草稿')
  await page.getByRole('button',{name:'保存笔记'}).click()
  assert.ok(await page.getByRole('button',{name:/选择分类/}).isDisabled())
  assert.ok(await page.getByRole('button',{name:/＋ 标签/}).isDisabled())
  assert.ok(await page.getByLabel('正文',{exact:true}).isDisabled())
  assert.ok(await page.getByRole('button',{name:'取消',exact:true}).isDisabled())
  await page.evaluate(()=>window.finishWrite())
  await page.getByRole('heading',{name:'阅读',exact:true}).waitFor()
  console.log('PASS draft controls frozen during delayed bridge write')
  console.log('PASS task controls, daily review editing, mobile viewport · synthetic bridge')
}finally{await browser?.close();server.close()}
