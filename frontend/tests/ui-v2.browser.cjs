// Build frontend with VITE_ACCOUNT_LAB=1. Requires existing PY and ZHIJI_PW (Playwright) paths.
// No desktop profile, account endpoint or local credentials are copied. Everything lives in a new temp tree.
const {chromium}=require(process.env.ZHIJI_PW||'playwright');
const cp=require('node:child_process'),fs=require('node:fs'),assert=require('node:assert/strict'),path=require('node:path')
const z=fs.mkdtempSync(path.join(process.env.ZHIJI_ISOLATED_TMP||require('node:os').tmpdir(),'zhiji-v2-'))
const repo=path.resolve(__dirname,'../..'),port=19644,url='http://127.0.0.1:'+port
const envPY=process.env.PY
assert.ok(envPY&&path.isAbsolute(envPY),'PY should point to the existing backend python.exe')
for(const group of ['preview-backend','sync_lab']){
  const dest=path.join(z,'lab',group)
  fs.mkdirSync(dest,{recursive:true})
  for(const name of fs.readdirSync(path.join(repo,group)).filter(n=>n.endsWith('.py'))){
    fs.copyFileSync(path.join(repo,group,name),path.join(dest,name))
  }
}
fs.cpSync(path.join(repo,'frontend/dist'),path.join(z,'lab/frontend/dist'),{recursive:true})
cp.execFileSync(envPY,['-B',path.join(repo,'cloud/hub.py'),path.join(z,'hub'),'init','127.0.0.1'])
if(process.argv.includes('--sync'))cp.execFileSync(envPY,['-B',path.join(repo,'cloud/deploy.py'),'configure',path.join(z,'hub'),'--host','127.0.0.1','--port','39681'])
fs.copyFileSync(path.join(z,'hub/endpoint.json'),path.join(z,'lab/preview-backend/account-endpoint.json'))
let db=fs.mkdtempSync(z+'/check-'),b,p,s
const sleep=ms=>new Promise(r=>setTimeout(r,ms))
async function start(){
  assert.equal(await fetch(url+'/api/health').catch(()=>false),false)
  const env={...process.env,ZHIJI_DATA_DIR:db,ZH_TEST_PORT:String(port),ZHIJI_BACKUP_DIR:db+'/snapshots',PYTHONDONTWRITEBYTECODE:'1'}
  s=cp.spawn(env.PY,['-m','uvicorn','main:app','--port',String(port),'--host','127.0.0.1','--log-level','warning'],{env,windowsHide:true,cwd:z+'/lab/preview-backend',stdio:'inherit'})
  for(let i=0;i<50;i++){if(s.exitCode!==null)throw Error('service failed');if((await fetch(url+'/api/health').catch(()=>false)).ok)return;await sleep(150)}
  throw Error('health timeout')
}
async function stop(){if(s?.exitCode===null){await new Promise(r=>{s.once('exit',r);s.kill()})}}
const q=t=>p.locator(t).first(), tap=t=>q(t).click(), txt=t=>p.getByText(t,{exact:true}).first().click()
async function snap(name){await sleep(350);await p.screenshot({path:z+'/'+name+'.png'})}
async function nav(t){if(p.viewportSize().width<=960)await tap('.mobile-menu-btn');await p.locator('.zh-sidebar button').filter({hasText:t}).first().click();await sleep(250)}
const secret=require('crypto').randomBytes(16).toString('hex')
let errors=[]
async function login(){
  await p.goto(url)
  await p.waitForSelector('.hub-panel,.zh-topbar,.auth-card input')
  if(await p.getByText('仅在本机使用').isVisible()){await Promise.all([p.waitForEvent('load'),txt('仅在本机使用')])}
  await p.waitForSelector('.auth-card input,.zh-sidebar,.mobile-bottom-nav',{timeout:5000})
  for(const el of await p.locator('.auth-card input:visible').all())await el.fill(secret)
  if(await q('.auth-card button:has-text("设置密码并登录"),.auth-card button:text-is("登录")').isVisible())await tap('.auth-card button:has-text("设置密码并登录"),.auth-card button:text-is("登录")')
  await p.waitForSelector('.zh-topbar')
}
async function run(){
  console.log('Isolated run',z)
  if(process.argv.includes('--sync'))return syncCase()
  await start()
  b=await chromium.launch({channel:'chrome',headless:true})
  p=await b.newPage({viewport:{width:1440,height:900}})
  p.setDefaultTimeout(7500)
  p.on('pageerror',e=>{errors.push(e.message);console.log(e.message)})
  p.on('console',m=>{if(m.type()==='error')console.log(m.text().slice(0,140))})
  p.on('dialog',d=>d.accept())
  await login()
  await nav('我的知识库')
  await tap('.topbar-create-btn');await txt('新建知识笔记')
  await q('.document-compose .document-title-input').fill('阅读札记 · 时间的形状')
  await q('.document-compose [contenteditable]').fill('## 片刻的专注\n\n沿着湖岸散步，发现水面上有一道窄窄的金光。')
  await p.route('**/api/records',route=>route.fulfill({status:503,body:'{}'}),{times:1})
  await tap('.document-compose .submit-button')
  await p.getByText('保存失败，请检查本地服务后重试。',{exact:true}).first().waitFor()
  await p.reload()
  await p.waitForSelector('.zh-topbar')
  await tap('.topbar-create-btn');await txt('新建知识笔记')
  await p.waitForSelector('.document-compose [contenteditable]:visible')
  await p.getByText('已恢复草稿',{exact:true}).first().waitFor()
  assert.match(await q('.document-compose [contenteditable]:visible').innerText(),/沿着湖岸散步/)
  console.log('503/reload/draft recovery OK')
  await tap('.document-compose .submit-button')
  await p.waitForSelector('.record-item')
  console.log("created");await stop(); await start();await login();await nav('我的知识库')
  await q('.search-input-wrap input').fill('湖岸');await q('.search-input-wrap input').press('Enter')
  await tap('.record-title-link')
  await p.waitForSelector('.note-reader-main:visible')
  await snap('reading')
  await tap('.note-reader-tools:visible button:has-text("编辑")')
  await q('.edit-form .document-title-input').fill('阅读札记 · 湖畔风景')
  await tap('button:visible:has-text("保存修改")')
  await p.waitForSelector('.record-title-link:has-text("湖畔风景")')
  await sleep(350);assert.equal(await p.locator('.draft-continue-button').count(),0);console.log('persist search read edit, draft cleared')
  if(process.argv.includes('--organize'))return organize()
  await q('.record-item').hover();await tap('.record-item [title="更多操作"]');await tap('.menu-discard:visible')
  await p.waitForSelector('.record-item',{state:'detached'})
  await nav('回收站');await tap('.record-item button:has-text("恢复")');await p.waitForSelector('.record-item',{state:'detached'})
  await nav('我的知识库');await p.waitForSelector('.record-title-link:has-text("湖畔风景")')
  console.log('trash restore OK')
  await nav('待办与专注')
  await txt('新建待办');await q('[aria-label="待办名称"]').fill('整理湖边的手记')
  await q('[aria-label="来源笔记"] option:nth-child(2)').waitFor({state:'attached'})
  await q('[aria-label="来源笔记"]').selectOption({index:1});await txt('保存待办')
  await tap('.task-actions button:has-text("开始")');await p.waitForSelector('.meter');await snap('running')
  for(const label of ['暂停','继续','结束计时']){await tap('.focus-strip button:text-is("'+label+'")');await sleep(300)}
  await p.waitForSelector('.meter',{state:'detached'})
  await tap('.task-actions button:has-text("开始")');await tap('.focus-strip button:text-is("完成任务")');await p.waitForSelector('.meter',{state:'detached'})
  console.log('timer ok')
  await nav('个人复盘');await txt('今日复盘')
  const review='dialog[aria-labelledby=daily-review-heading]'
  await q(review+' [contenteditable]').fill('重新观察熟悉的风景\n整理湖边的手记，记录今天的收获。')
  await tap(review+' button:has-text("保存回顾")');await p.waitForSelector('.review-reading')
  await p.keyboard.press('Escape')
  await p.waitForSelector('.review-card');console.log('review OK')
  await nav('总览首页');await p.waitForSelector('.hero-grid')
  await snap('home')
  await nav('成长数据');await snap('analytics')

  const widths=[[1440,900],[1280,800],[390,844]]
  const metrics=[]
  const pages=['总览首页','我的知识库','网站与工具','附件管理','个人复盘','待办与专注','成长数据','回收站','设置中心','个人账号']
  for(const [width,height] of widths){
    await p.setViewportSize({width,height})
    for(const [idx,t] of pages.entries()){
      await nav(t)
      if(t==='设置中心')await txt('显示与阅读')
      if(t==='个人账号')await p.waitForSelector('.hub-panel')
      const dim=await p.evaluate(()=>[document.documentElement.scrollWidth,...Array.from(document.querySelectorAll('.content,.recent-card,.task-controls,.settings-panel,.hub-panel,.page-home,.main-area,.zh-topbar')).filter(e=>e.offsetWidth>0&&e.scrollWidth>e.clientWidth+2).map(e=>e.className+':'+e.clientWidth+'/'+e.scrollWidth)])
      assert.deepEqual(dim,[width],t)
      metrics.push({width,t,dim})
      await snap(width+'-'+idx)
      if(t==='个人账号') await p.keyboard.press('Escape')
    }
    await tap('button[aria-label="切换至深色模式"]')
    for(const t of ['总览首页','我的知识库','待办与专注','设置中心']){await nav(t);await snap(width+'-dark-'+pages.indexOf(t))}
    await tap('button[aria-label="切换至浅色模式"]')
  }
  fs.writeFileSync(z+'/metrics.json',JSON.stringify(metrics))
  await p.setViewportSize({width:1440,height:900})

  await nav('附件管理')
  await q('input[aria-label="上传独立附件"]').setInputFiles({name:'lake.txt',mimeType:'text/plain',buffer:Buffer.from('lake QA 123')})
  await p.getByText('lake.txt',{exact:false}).first().waitFor()
  await snap('files')
  await nav('设置中心');await txt('本地备份')
  const dl=p.waitForEvent('download')
  await txt('下载笔记与附件 ZIP');await (await dl).saveAs(z+'/qa.zip')
  console.log('real upload and backup')
  await txt('加密备份与解密')
  const pw=require('crypto').randomBytes(16).toString('hex')
  const key=q('[aria-label=备份口令]')
  await key.fill(pw);await q('[aria-label=确认备份口令]').fill(pw)
  const encrypted=p.waitForEvent('download');await txt('下载加密备份')
  const target=db+'/test.zhbk'
  await (await encrypted).saveAs(target)
  const bytes=fs.readFileSync(target)
  await key.fill(pw+'0');const input=q('[aria-label=选择电脑加密备份]')
  await input.setInputFiles(target)
  await txt('验证并解密为 ZIP');await p.getByText('解密失败',{exact:false}).first().waitFor()
  await key.fill(pw);const download=p.waitForEvent('download')
  await txt('验证并解密为 ZIP');await (await download).saveAs(db+'/validated.zip')
  const crypto=require('crypto')
  const secretKey=crypto.pbkdf2Sync(pw,bytes.subarray(5,21),600000,32,'sha256')
  const d=crypto.createDecipheriv('aes-256-gcm',secretKey,bytes.subarray(21,33))
  d.setAAD(bytes.subarray(0,5));d.setAuthTag(bytes.subarray(-16))
  assert.deepEqual(Buffer.concat([d.update(bytes.subarray(33,-16)),d.final()]),fs.readFileSync(db+'/validated.zip'))
  bytes[40]^=1
  await input.setInputFiles({name:'corrupt.zhbk',mimeType:'application/octet-stream',buffer:bytes})
  await key.fill(pw);await txt('验证并解密为 ZIP');await p.getByText('解密失败',{exact:false}).first().waitFor()
  console.log('backup OK: wrong key/tamper rejected, independent authenticated decryption verified')
  await stop()
  const restored=fs.mkdtempSync(z+'/cold-')
  cp.execFileSync(process.env.PY,['-B','-c',`
import sqlite3,sys,json,hashlib,pathlib,zipfile
out=pathlib.Path(sys.argv[2])
with zipfile.ZipFile(sys.argv[1]) as arc:
 assert not arc.testzip()
 for name in arc.namelist():
  assert (out/name).resolve().is_relative_to(out)
  arc.extract(name,out)
manifest=json.loads((out/'attachment-integrity.json').read_bytes())
assert len(manifest['sha256'])==1 and not manifest['missing']
assert list(manifest['sha256'].values())==[hashlib.sha256(b'lake QA 123').hexdigest()]
assert next((out/'attachments').glob('lake*')).read_bytes()==b'lake QA 123'
db=sqlite3.connect(out/'zhiji.db')
assert db.execute('pragma integrity_check').fetchone()[0]=='ok' and not db.execute('pragma foreign_key_check').fetchall()
for key,n in dict(records=1,record_versions=1,note_tasks=1,timer_run=2,daily_reviews=1,attachments=1).items():
 assert db.execute('select count(*) from '+key).fetchone()[0]==n
print('db, attachments, integrity and counts OK')
`,db+'/validated.zip',restored],{stdio:'inherit'})
  db=restored
  await start();await login();await nav('我的知识库');await p.waitForSelector('.record-title-link:has-text("湖畔风景")')
  console.log('cold restore and password login OK')
  await nav('设置中心');await txt('关于知己');await txt('切换到经典界面')
  await p.waitForSelector('.sidebar:visible,.nav-button:visible,.workspace:visible')
  await sleep(500)
  assert.equal(await p.locator('html.v2').count(),0)
  await tap('.sidebar .view-button[aria-label="设置"]')
  await txt('关于知己');await txt('切换到 UI V2')
  await p.waitForSelector('.hero-grid')
  console.log('V2 / classic / V2 OK')
  assert.deepEqual(errors,[])
}
async function organize(){
  const menu=async label=>{await q('.record-item').hover();await tap('.record-item [title="更多操作"]');await tap('.record-more-actions:visible button:text-is("'+label+'")')}
  await menu('历史版本')
  await p.waitForSelector('.history-preview')
  await snap('history')
  await txt('恢复此版本')
  await sleep(500);await p.keyboard.press('Escape')
  await p.waitForSelector('.record-title-link:has-text("时间的形状")')
  console.log('history recovered')
  await menu('置顶');await sleep(300)
  await tap('.slices button:has-text("已置顶")')
  await p.waitForSelector('.record-title-link:has-text("时间的形状")')
  await menu('取消置顶');await p.waitForSelector('.record-item',{state:'detached'})
  await txt('全部知识')
  await p.waitForSelector('.record-item')
  await tap('button[title=卡片浏览]');await p.waitForSelector('.cardsV2 .record-item')
  await snap('cards');await tap('button[title=分栏阅读]')
  await tap('button[title=批量管理]');await txt('全选本页');await tap('.batch-organize summary')
  await q('.batch-organize select').selectOption({label:'学习笔记'});await q('.batch-organize input').fill('观察')
  await txt('应用整理');await p.getByText('已整理 1 条笔记。').waitFor()
  await tap('button[title=退出批量管理]')
  await q('[aria-label=筛选分类]').selectOption({label:'学习笔记'})
  await p.waitForSelector('.record-item:has-text("观察")')
  console.log('pin/unpin, cards, category, tag and batch ok')
  await tap('.range-trigger');await tap('.range-panel [aria-label=上个月]')
  await tap('.range-panel .calendar-day')
  await snap('date');await p.keyboard.press('Escape')
  assert.equal(await p.locator('.range-trigger.applied').count(),0)
  await tap('.slices button:has-text("日历")')
  await p.waitForSelector('.workspace-month .calendar-day small')
  await snap('calendar');console.log('calendar cells',await p.locator('.workspace-month :is(.calendar-day,.outside-month)').count())
  await nav('附件管理')
  await q('input[aria-label="上传独立附件"]').setInputFiles({name:'lake.txt',mimeType:'text/plain',buffer:Buffer.from('original')})
  await p.waitForSelector('.file-actions a[download]')
  const dl=p.waitForEvent('download')
  await tap('.file-actions a[download]');assert.equal(fs.readFileSync(await (await dl).path(),'utf8'),'original')
  await txt('关联到笔记')
  await q('[aria-label=搜索要关联的笔记]').fill('时间的形状');await txt('搜索笔记')
  await tap('button:has-text("时间的形状")')
  await p.waitForSelector('.file-actions button:has-text("来源笔记")')
  await snap('linked');console.log('attachment download and linking passed')
  await txt('来源笔记')
  await tap('.note-attachment-section button:has-text("解除关联")')
  await p.getByText('已解除关联，文件仍可在附件库找到。').first().waitFor()
  await p.keyboard.press('Escape')
  await nav('附件管理')
  await p.getByText('只看未关联',{exact:false}).first().click()
  await p.waitForSelector('.file-actions button:has-text("关联到笔记")')
  await txt('切换为网格')
  await snap('unlinked')
  console.log('detach and filter OK')
  assert.deepEqual(errors,[])
}
async function syncCase(){
  let s2;const port2=19645,url2='http://127.0.0.1:'+port2
  async function start2(){
    assert.equal(await fetch(url2+'/api/health').catch(()=>false),false)
    const env={...process.env,ZHIJI_DATA_DIR:root,ZH_TEST_PORT:String(port2),ZHIJI_BACKUP_DIR:root+'/snapshots',PYTHONDONTWRITEBYTECODE:'1'}
    s2=cp.spawn(env.PY,['-m','uvicorn','main:app','--port',String(port2),'--host','127.0.0.1','--log-level','warning'],{env,windowsHide:true,cwd:z+'/lab/preview-backend',stdio:'inherit'})
    for(let i=0;i<50;i++){if(s2.exitCode!==null)throw Error('service failed');if((await fetch(url2+'/api/health').catch(()=>false)).ok)return;await sleep(150)}
    throw Error('health timeout')
  }
  async function stop2(){if(s2?.exitCode===null){await new Promise(r=>{s2.once('exit',r);s2.kill()})}}

  let hub
  const root=fs.mkdtempSync(z+'/replica-')
  const pass=cp.execFileSync(process.env.PY,['-B','-c',"import sys;sys.path.insert(0,str(__import__('pathlib').Path(sys.argv[2])/'sync_lab'));from service import _dpapi;import pathlib,json;print(json.loads(_dpapi(pathlib.Path(sys.argv[1]).read_bytes(),protect=False))['demo-a'])",z+'/hub/qa.dpapi',repo],{encoding:'utf8'}).trim()
  async function launch(){
    hub=cp.spawn(process.env.PY,['-B',path.join(repo,'cloud/hub.py'),z+'/hub','serve'],{windowsHide:true,stdio:['ignore','pipe','ignore']})
    await Promise.race([new Promise((res,rej)=>{hub.stdout.once('data',res);hub.once('exit',()=>rej(Error('hub stopped')))}),sleep(5500).then(()=>{throw Error("hub timeout")})])
  }
  async function halt(){if(hub?.exitCode===null)await new Promise(r=>{hub.once('exit',r);hub.kill()})}
  async function auth(address=url){
    p=await b.newPage({viewport:{width:1440,height:900}})
    p.setDefaultTimeout(8000)
    p.on('pageerror',e=>errors.push(e.message))
    await p.goto(address)
    await q('.hub-panel input').fill('demo-a')
    await q('.hub-panel input[type=password]').fill(pass)
    await tap('.hub-panel .primary');await p.waitForSelector('.zh-topbar')
    await nav('我的知识库')
  }
  const status=t=>p.locator('.zh-sidebar').getByText(t,{exact:false}).first().waitFor({timeout:18000})
  const mark='合成记录 '+Date.now().toString().slice(-6)
  async function record(title){
    await tap('.topbar-create-btn');await txt('新建知识笔记')
    await q('.document-compose .document-title-input').fill(title)
    await q('.document-compose [contenteditable]').fill('没有网络时也可以在本地继续记录。')
    await tap('.document-compose .submit-button')
    await p.getByText(title,{exact:true}).first().waitFor()
  }
  async function testSync(){
    await launch();await start()
    b=await chromium.launch({channel:'chrome',headless:true})
    await auth()
    await status('已同步')
    console.log('TLS auth and initial sync ok')
    const one=p
    await start2();await auth(url2)
    const two=p
    await status('已同步')
    p=one
    const t0=Date.now()
    await record(mark)
    await status('已同步')
    p=two;await p.getByText(mark,{exact:true}).first().waitFor()
    console.log('automatic delivery incl. UI ms',Date.now()-t0)
    await halt()
    await record(mark+' 离线')
    await status('失败')
    console.log('server down, saved, retry visible')
    await launch()
    await status('已同步')
    p=one;await p.getByText(mark+' 离线',{exact:true}).first().waitFor({timeout:22000})
    await tap('.profile-card');await p.waitForSelector('.device')
    await snap('synchronized')
    console.log('automatic replay delivered to other db')
    await txt('返回')
    for(const [client,side] of [[one,'甲'],[two,'乙']]){
      p=client;await p.getByText(mark,{exact:true}).first().click()
      await tap('.note-reader-tools:visible button:has-text("编辑")')
      await q('.edit-form .document-title-input').fill(mark+side)
      await q('.edit-form [contenteditable]').fill('并发编辑'+side)
    }
    await halt()
    for(const client of [one,two]){
      p=client;await tap('button:visible:has-text("保存修改")')
      await status('失败')
    }
    await launch()
    p=await Promise.any([one,two].map(async page=>{await page.locator('.profile-sub').getByText('存在冲突',{exact:false}).or(page.locator('.profile-sub:has-text("存在冲突")')).first().waitFor({timeout:19000});return page}))
    await tap('.profile-card')
    await tap('.hub-panel button:has-text("比较版本")')
    await p.waitForSelector('[aria-label=合并内容]')
    await snap('conflict')
    const details=await q('.hub-panel').innerText()
    assert.ok(details.includes('并发编辑甲')&&details.includes('并发编辑乙'))
    console.log('both versions in conflict view')
    await q('[aria-label=合并内容]').fill('已确认合并：并发编辑甲 + 并发编辑乙')
    await txt('采用合并内容')
    await p.waitForSelector('[aria-label=合并内容]',{state:'detached'})
    await status('已同步')
    console.log('resolved')
    await txt('退出账号');await p.waitForSelector('.hub-panel input')
    assert.deepEqual(errors,[]);console.log('sign out OK')
  }

  try{await testSync()}finally{await halt();await stop2()}
}
run().catch(async e=>{console.log(e.message.slice(0,850),e.stack.split('\n').slice(-2));if(p&& !p.isClosed())await snap('error');process.exitCode=1}).finally(async()=>{if(b)await b.close();await stop()})
