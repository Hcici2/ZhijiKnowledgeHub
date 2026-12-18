import {execFileSync} from 'node:child_process'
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

  page.setDefaultTimeout(4000)
  await page.addInitScript(()=>{
    window.androidBridge={}
    const status={peer:location.search?'':'192.168.1.3',auto:false,autoReconnect:true,wifiOnlyAttachments:true,pending:2,conflictCount:1,peerOnline:true,last:Date.now(),history:[]}
    window.Capacitor={PluginHeaders:[{name:'KnowledgeStore',methods:['read','desk','lockSetting','lan'].map(name=>({name,rtype:'promise'}))}],
      nativePromise:async(_,name,data)=>{
        if(name==='read')return {migrated:true,version:'0.1.7-test',build:8,notes:[]}
        if(name==='lockSetting')return {enabled:false}
        if(name==='desk')return {rows:[],wall:Date.now()}
        if(data.op==='settings')Object.assign(status,data)
        if(data.op==='exchange')status.pending=window.malformedCount ? ' ' : '0'
        if(data.op==='conflicts')return data.id?{kind:'note',id:'x',current:{body:'电脑上的旧版本'},incoming:{body:'来自手机的长段落'.repeat(80)}}:{items:['x']}
        return {...status}
      }}
  })
  await page.goto('http://127.0.0.1:'+server.address().port)
  await page.getByText('设置',{exact:true}).click()
  await page.getByText('设备与同步',{exact:false}).first().click()
  await page.getByRole('switch').nth(1).click()
  assert.equal(await page.getByRole('switch').nth(1).isChecked(),false)
  for(const mode of ['light','dark']){
    await page.emulateMedia({colorScheme:mode})
    await page.screenshot({path:resolve(process.env.ZHIJI_SCREENSHOTS,'sync-'+mode+'.png')})
  }
  await page.getByText('立即同步',{exact:true}).click()
  await page.getByText('本轮同步完成').waitFor()
  await page.evaluate(()=>{window.malformedCount=true})
  await page.getByText('立即同步',{exact:true}).click()
  await page.getByText('暂时无法确认本机待发送数量').waitFor()
  await page.getByText('查看本机冲突').click()
  await page.getByText('比较修改 1').click()
  await page.getByText(/来自手机的长段落/).first().waitFor()
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
  await page.evaluate(()=>window.zhijiBack())
  assert.equal(await page.getByText('电脑当前版本').count(),0)
  await page.goto('http://127.0.0.1:'+server.address().port+'/?unpaired')
  await page.getByText('设置',{exact:true}).click()
  await page.getByText('设备与同步',{exact:false}).first().click()
  const gallery=page.locator('input[type=file]:not([capture])').first()
  await gallery.dispatchEvent('cancel')
  await page.getByText(/已取消选择/).waitFor()
  const invite='ZH1|192.168.1.32|38463|'+'a'.repeat(64)+'|'+'b'.repeat(32)
  const matrix=JSON.parse(execFileSync('python',['-c',
    "import sys,json;sys.path.insert(0,'../preview-backend');from qr_local import encode_matrix;print(json.dumps(encode_matrix(sys.argv[1])))",invite]))
  for (const good of [false,true]){
    const data=await page.evaluate(({matrix,good})=>{
      const c=document.createElement('canvas')
      c.width=c.height=(matrix.length+8)*6
      const ctx=c.getContext('2d')
      ctx.fillStyle='white';ctx.fillRect(0,0,c.width,c.height);ctx.fillStyle='black'
      if(good)matrix.forEach((row,y)=>row.forEach((v,x)=>{if(v)ctx.fillRect((x+4)*6,(y+4)*6,6,6)}))
      return c.toDataURL().split(',')[1]
    },{matrix,good})
    await gallery.setInputFiles({name:'sample.png',mimeType:'image/png',buffer:Buffer.from(data,'base64')})
    await page.getByText(good?/已识别，请核对/:/未识别到知己/).waitFor()
  }
  assert.equal(await page.locator('.sync-center textarea').first().inputValue(),invite)
  console.log('PASS local gallery cancel, blank image rejection and Windows QR decode before confirmation')
  console.log('PASS mobile sync preferences, manual sync, conflict, back and width')
}finally{await browser?.close();server.close()}
