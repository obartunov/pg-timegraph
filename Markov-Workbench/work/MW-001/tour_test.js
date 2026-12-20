const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const fs=require('node:fs')
const [url,filename]=process.argv.slice(2)
;(async()=>{
 const b=await chromium.launch({executablePath:process.env.CHROMIUM || '/usr/bin/chromium'})
 try{
  const p=await b.newPage()
  p.setDefaultTimeout(7000)
  await p.goto(url)
  await p.waitForSelector('#answer strong')
  await p.locator('#file').setInputFiles(filename)
  const {history}=JSON.parse(fs.readFileSync(filename)).view.view
  for(const [i,req] of history.entries()){
    if(i)await p.click('#forward')
    await p.waitForFunction(req=>{
      const s=document.querySelector('#result').textContent
      if(!s)return false
      const x=JSON.parse(s)
      return JSON.stringify([x.basis.observations,x.question])===JSON.stringify([req.projection,req.question])
    },req)
    const result=JSON.parse(await p.locator('#result').textContent())
    const ref=await p.request.post(url+'/api',{data:{op:'project',args:req}})
    assert.deepEqual(result,await ref.json())
    assert.equal(await p.locator('#error').isVisible(),false)
    console.log(i+1,req.question.name,result.status,JSON.stringify(result.answer??result.alternatives),JSON.stringify(result.next||null))
  }
  assert(await p.locator('#forward').isDisabled())
  console.log('PASS 20 restored steps')
 }finally{await b.close()}
})().catch(err=>{console.error(err);process.exitCode=1})
