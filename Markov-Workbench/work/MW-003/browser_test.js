'use strict'
const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const [url,dir]=process.argv.slice(2)
const file=n=>path.join(dir,n)
const read=n=>JSON.parse(fs.readFileSync(file(n),'utf8'))
const expected=read('python.json')
const errors=[]
async function main(){
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM || '/usr/bin/chromium'})
  try{
    const page=await browser.newPage({viewport:{width:1360,height:940}})
    page.setDefaultTimeout(9000)
    page.on('pageerror',e=>errors.push(String(e)))
    const loc=s=>page.locator(s)
    const result=async()=>JSON.parse(await loc('#raw').textContent())
    async function waitProject(fn){
      const response=page.waitForResponse(r=>r.url().endsWith('/api') &&
        ['project','view.open'].includes(r.request().postDataJSON().op))
      await fn()
      const v=await (await response).json()
      await page.waitForFunction(args=>{
        const el=document.querySelector('#raw')
        return el.textContent && !document.querySelector('#result').hidden &&
           document.querySelector('#mode').value===args.mode &&
           document.querySelector('#a').value===args.H[0]
      },v.request)
      return v
    }
    const start=await waitProject(()=>page.goto(url))
    assert.deepEqual(start,expected[0])
    assert.match(await loc('#forecast').textContent(),/I — UNKNOWN.*II — UNKNOWN/)
    assert.deepEqual(await result(),start.frames[0])
    await loc('#next').click()
    assert.deepEqual(await result(),start.frames[1])
    await loc('#next').click()
    await page.screenshot({path:file('decision.png'),fullPage:true})
    assert.deepEqual(await result(),start.frames[2])
    await loc('#prev').click()
    const dl=page.waitForEvent('download')
    await loc('#save').click()
    await (await dl).saveAs(file('view.json'))
    assert.equal(read('view.json').cursor,1)
    const split=await waitProject(()=>loc('#recut').click())
    assert.equal(split.request.U,'D')
    assert.deepEqual(split.frames[0].truth,[true,false])
    const opened=await waitProject(()=>loc('#file').setInputFiles(file('view.json')))
    assert.deepEqual(opened,start)
    await page.waitForFunction(()=>document.querySelector('#steps .current').textContent.startsWith('1'))
    assert.deepEqual(await result(),start.frames[1])
    const linked=await waitProject(()=>loc('#mode').selectOption('M3'))
    assert.deepEqual(linked,expected[1])
    assert.match(await loc('#forecast').textContent(),/I — Да.*II — Нет/)
    assert.deepEqual(await result(),linked.frames[1])
    await page.screenshot({path:file('sources.png'),fullPage:true})
    const cutFile=page.waitForEvent('download')
    await loc('#packet').click()
    await (await cutFile).saveAs(file('cuts.json'))
    assert.deepEqual(read('cuts.json'),linked.cuts)
    await waitProject(()=>loc('#case').selectOption('1'))
    await waitProject(()=>loc('#question').selectOption('origin'))
    await waitProject(()=>loc('#mode').selectOption('M1'))
    await loc('#k').fill('0')
    await waitProject(()=>loc('#k').press('Tab'))
    await loc('#a').fill('CN')
    await loc('#b').fill('YCN')
    await loc('#u').fill('YRD')
    const custom=await waitProject(()=>loc('#cut').click())
    assert.equal(custom.shortest.U.length,3)
    await page.setViewportSize({width:390,height:844})
    await page.screenshot({path:file('mobile.png'),fullPage:true})
    assert(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth))
    const web=[]
    for(const row of expected){
      const reply=await page.evaluate(async args=>(await fetch('/api',{method:'POST',
        headers:{'Content-Type':'application/json'},body:JSON.stringify({op:'project',args})})).json(),row.request)
      assert.deepEqual(reply,row)
      web.push(reply)
    }
    fs.writeFileSync(file('web.json'),JSON.stringify(web,null,2))
    assert.deepEqual(errors,[])
    console.log('PASS Chromium',browser.version(),web.length,'requests, navigate, recut, export, restore, mobile')
  }finally{await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1})
