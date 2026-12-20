const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const path=require('node:path')
async function check(){
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM || '/usr/bin/chromium'})
  try{
    const page=await browser.newPage()
    page.setDefaultTimeout(7500)
    await page.goto(process.argv[2])
    await page.waitForSelector('#raw',{state:'attached'})
    await page.waitForFunction(()=>document.querySelector('#raw').textContent.length>0)
    for(const name of ['window','erased']){
      const file=path.join(__dirname,name+'.json')
      const data=require(file)
      const done=page.waitForResponse(r=>r.url().endsWith('/api') && r.request().postDataJSON().op==='view.open')
      await page.locator('#file').setInputFiles(file)
      const result=await (await done).json()
      assert.deepEqual(result.request,data.request)
      assert(result.witness)
      await page.waitForFunction(a=>document.querySelector('#a').value===a,data.request.H[0])
      assert.deepEqual(JSON.parse(await page.locator('#raw').textContent()),result.frames[0])
      await page.locator('#steps button').last().click()
      assert.deepEqual(JSON.parse(await page.locator('#raw').textContent()),result.frames.at(-1))
      console.log('PASS',name,'opened, initial and final frames',result.shortest.U)
    }
  }finally{await browser.close()}
}
check().catch(e=>{console.error(e);process.exitCode=1})
