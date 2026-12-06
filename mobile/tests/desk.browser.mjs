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
    const methods=['read','desk','lockSetting','write']
    window.Capacitor={PluginHeaders:[{name:'KnowledgeStore',methods:methods.map(name=>({name,rtype:'promise'}))}],
      nativePromise:async(_,name,data)=>{
        if(name==='read')return {migrated:true,version:'0.1.4-test',build:5,notes:[{id:'sample',title:'本周阅读摘记',body:'关于时间的观察',tags:'',category:'学习',created:now,updated:now}]}
        if(name==='write'){await new Promise(resolve=>window.finishWrite=resolve);return {notes:data.notes}}
        if(name==='lockSetting')return {enabled:false}
        if(data.op==='review')rows.push({kind:'review',day:data.day,body:data.body})
        return {wall:Date.now(),elapsed:480100,boot:2,rows,notifications:true}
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
  await page.getByLabel('回顾正文').fill('整理阅读时，我发现上午的专注时间更完整。明天继续按章节记录。')
  await page.getByRole('button',{name:'保存回顾'}).click()
  await page.getByRole('button',{name:'保存回顾',disabled:true}).waitFor()
  await snap('review-390.png')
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
