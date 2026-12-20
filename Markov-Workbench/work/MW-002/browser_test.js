const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const [url,dir]=process.argv.slice(2)
const file=n=>path.join(dir,n)
const read=n=>JSON.parse(fs.readFileSync(file(n),'utf8'))
const expected=read('python.json')
const tour=read('tour.json')
const errors=[]
async function main(){
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM || '/usr/bin/chromium'})
  try{
    const page=await browser.newPage({viewport:{width:1380,height:940}})
    page.setDefaultTimeout(7500)
    page.on('pageerror',e=>errors.push(String(e)))
    const loc=s=>page.locator(s)
    const result=async()=>JSON.parse(await loc('#report').textContent())
    const wait=async n=>page.waitForFunction(t=>document.querySelector('#counter').textContent===t,n+' / 22')
    const act=async fn=>{
      const cur=await loc('#counter').textContent()
      await fn()
      await page.waitForFunction(c=>document.querySelector('#counter').textContent!==c,cur)
      return result()
    }
    const select=(k,v)=>act(()=>loc('#'+k).selectOption(v))
    const click=k=>act(()=>loc('#'+k).click())
    const capture=async (id,name)=>{
      const got=page.waitForEvent('download')
      await loc('#'+id).click()
      await (await got).saveAs(file(name))
    }
    await page.goto(url)
    await loc('#answer strong').waitFor()
    await loc('#tour').click()
    const answers=[]
    for(let i=0;i<expected.length;i++){
      if(i)await loc('#next').click()
      await wait(i+1)
      const r=await result()
      assert.deepEqual(r,expected[i])
      answers.push(r)
      assert.equal(await loc('#error').isVisible(),false)
      if(i===11){
        await loc('#matrix').click()
        await loc('#table table').waitFor()
        await page.screenshot({path:file('gate.png'),fullPage:true})
        await loc('#table .uncertain').first().click()
        assert((await loc('#example pre').textContent()).includes('witnesses'))
        await page.evaluate(()=>window.scrollTo(0,0))
        await capture('save','view.json')
        await capture('svg','view.svg')
        await loc('#reveal').click()
        await loc('#truth pre').waitFor()
        assert.deepEqual(await result(),r)
      }
      if(i===18){
        await loc('#difference').waitFor()
        await page.screenshot({path:file('revision.png'),fullPage:true})
      }
    }
    fs.writeFileSync(file('web.json'),JSON.stringify(answers,null,2))
    for(const f of ['view.json','view.svg']){
      await page.reload()
      await loc('#answer strong').waitFor()
      await loc('#file').setInputFiles(file(f))
      await wait(12)
      assert.deepEqual(await result(),expected[11])
      await loc('#prev').click()
      await wait(11)
      assert.deepEqual(await result(),expected[10])
      await loc('#next').click()
      await wait(12)
      assert.deepEqual(await result(),expected[11])
    }
    assert.equal((await click('col-flip')).answer,true)
    assert.equal((await select('variant','1')).answer,false)
    assert.equal((await select('question','read')).answer,true)
    await select('case','route')
    const unchanged=(await result()).basis.projection
    const newer=await select('knowledge','s2')
    assert.equal(newer.status,'UNKNOWN')
    assert.equal(newer.basis.projection,unchanged)
    assert.equal((await select('level','flow')).answer,false)
    await page.setViewportSize({width:390,height:844})
    await page.evaluate(()=>window.scrollTo(0,0))
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    await page.screenshot({path:file('mobile.png')})
    assert.deepEqual(errors,[])
    console.log('PASS Chromium '+browser.version()+' · 22 answers, view.json, view.svg, selectors, matrix, mobile width')
  }finally{await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1})
