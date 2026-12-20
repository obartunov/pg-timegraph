'use strict'
const $ = id => document.getElementById(id)
const json = x => JSON.stringify(x,null,2)
const el = (tag,text,cls='') => {
  const x = document.createElement(tag)
  x.className = cls
  if(text!==undefined)x.textContent = text
  return x
}
const options = (node,obj,v) => {
  node.replaceChildren(...Object.entries(obj).map(([k,s])=>new Option(s,k)))
  if(v!==undefined)node.value=String(v)
}
const show = x => Array.isArray(x)? (x.length?'{' + x.join(', ') + '}':'∅') : String(x)
const val = r => Object.hasOwn(r,'answer') ? show(r.answer) : (r.alternatives?.map(show).join(' / ') || r.reason)
const download = (name,data,type='application/json') => {
  const url=URL.createObjectURL(new Blob([data],{type}))
  const a=el('a')
  a.href=url
  a.download=name
  a.click()
  setTimeout(()=>URL.revokeObjectURL(url),2000)
}
const call = async (op,args) => {
  const response=await fetch('/api',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({op,args})})
  if(!response.ok)throw Error(response.statusText)
  return response.json()
}
const checked = async (...a) => {
  const x=await call(...a)
  if(x.status)throw Error(x.status+' · '+x.reason)
  return x
}
let cat,menu,h=[],cursor=-1,result,serial=0
const current=()=>h[cursor]
const report=err=>{$('error').hidden=false;$('error').textContent=err.message}
window.addEventListener('unhandledrejection',e=>report(e.reason))

function pair(parent,label,id,choices,fn){
  const line=el('label',label,'pair')
  const s=el('select')
  s.id=id
  options(s,choices)
  line.append(s)
  parent.append(line)
  s.onchange=()=>change(fn.bind(null,s.value))
}
function question(name,p,existing={}){
  const q={name}
  if(cat.per_row.includes(name)){
    const labels=p.index.visible_labels
    q.id=labels.includes(existing.id)?existing.id:labels[0]
  }
  if(cat.lifecycle.includes(name))q.metric=existing.metric||'state'
  return q
}
async function push(c,q,p){
  const n=++serial
  if(!p)p=await checked('demo.observe',c)
  const req={projection:p,question:question(q.name,p,q)}
  const data=await call('project',req)
  if(n!==serial)return
  if(data.status==='MALFORMED'||!data.basis)throw Error(data.status+' · '+data.reason)
  h=h.slice(0,cursor+1)
  h.push({c,req})
  if(h.length>100)h.shift()
  cursor=h.length-1
  render(data)
}
async function move(to){
  const n=++serial
  const data=await call('project',h[to].req)
  if(n===serial){cursor=to;render(data)}
}
function change(fn){
  const c=structuredClone(current().c)
  fn(c)
  return push(c,current().req.question)
}
function ask(q){
  const {c,req}=current()
  return push(c,{...req.question,...q},req.projection)
}
function render(data){
  result=data
  const {c,req:{question:q,projection:p}}=current()
  $('error').hidden=true
  $('origin').textContent=p.source+' · '+p.scope_id
  $('query').textContent=p.index.operator+'  '+JSON.stringify(p.index.query)
  $('back').disabled=cursor===0
  $('forward').disabled=cursor===h.length-1
  $('scene').value=c?c.scene:'custom'
  $('timeline').replaceChildren(...cat.points.map((title,i)=>{
    const b=el('button',undefined,i===p.point?'active':'')
    b.append(el('b','0'+i),title)
    b.disabled=!c
    b.onclick=()=>change(x=>x.point=i)
    return b
  }))
  $('controls').hidden=!c
  if(!c)$('editor').open=true
  $('truth').hidden=!c
  $('actual').hidden=true
  $('actual').replaceChildren()
  $('truth').textContent='Открыть историю симуляции'
  if(c){
    for(const [k,v] of Object.entries(c.coverage)){
      $('log'+k).value=c.omit_receipt && k===menu.masked_log && v==='full'?'partial':v
      $('log'+k).disabled=p.point<cat.stages[k] && !p.streaming
    }
    for(const k of ['show_end','verdicts','omit_receipt'])$(k).checked=c[k]
    c.reveal.forEach((v,i)=>$('row'+i).value=v)
  }
  $('raw').value=json(p)
  $('question').value=q.name
  $('focus').hidden=!Object.hasOwn(q,'id')
  $('metric').hidden=!q.metric
  options($('focus'),Object.fromEntries(p.index.visible_labels.map(i=>[i,'Метка '+i])),q.id)
  $('metric').value=q.metric||''
  const ans=$('answer')
  ans.className=data.status==='UNKNOWN'?'unknown':data.answer==='VIOLATED'?'bad':''
  ans.replaceChildren(el('b',data.status+' · '+'совместимых историй: '+data.world_count),
    el('strong',val(data)),el('div',data.reason||'Единственный исход во всех историях'))
  $('why').textContent=data.basis.rule
  $('readings').replaceChildren(...data.basis.readings.map(r=>{
    const row=el('div',undefined,'pair')
    row.append(el('span',r.label),el('code',Array.isArray(r.value)?show(r.value):JSON.stringify(r.value)))
    return row
  }))
  $('need').replaceChildren()
  if(data.next){
    const fmt=m=>m.kind+' '+(m.id??'')+(m.key!==undefined?' · '+m.key:'')
    const cost=data.minimality.cost
    $('need').append(el('h3','Узнать дальше · '+fmt(data.next)),
       el('p','Минимальная стоимость '+cost+' · все равные по цене наборы'))
    for(const s of data.minimality.sets)$('need').append(el('span',s.map(fmt).join(' + '),'reading'))
    $('need').append(el('p','Наборов меньшей цены исключено: '+Object.values(data.minimality.smaller_rejected).reduce((a,b)=>a+b,0)))
  }
  $('witness').hidden=!data.witnesses
  $('worlds').replaceChildren(...(data.witnesses||[]).map(w=>el('pre',json(w))))
  $('result').textContent=json(data)
  $('moment').textContent=cat.points[p.point]+' · '+p.end+(p.streaming?' · выдача продолжается':'')
  $('duties').replaceChildren(...data.obligations.map(d=>{
    const box=el('div',undefined,'duty')
    const b=el('button',cat.questions[d.kind]+' · '+d.object)
    b.onclick=()=>ask({name:d.kind,id:d.object,metric:'state'})
    const x=d.knowledge
    b.append(el('b',x.status==='UNKNOWN'?'UNKNOWN · '+val(x):val(x),x.answer==='VIOLATED'?'violation':x.status==='UNKNOWN'||x.answer==='OPEN'?'warn':''))
    const details=el('details')
    details.append(el('summary','Условия'),...[d.owner,d.trigger,'Срок · '+cat.points[d.deadline],d.success,d.release,d.scope].map(s=>el('p',s)))
    box.append(b,details)
    return box
  }))
  $('overview').replaceChildren(...Object.entries(data.overview).map(([name,v])=>{
    const b=el('button',cat.questions[name])
    b.append(el('b',v.status==='UNKNOWN'?'UNKNOWN':val(v)))
    b.onclick=()=>ask({name})
    return b
  }))
  draw(data.basis.graph)
}

function draw(g){
  const svg=(tag,attrs,text)=>{
    const e=document.createElementNS('http://www.w3.org/2000/svg',tag)
    for(const [k,v] of Object.entries(attrs))e.setAttribute(k,v)
    if(text)e.textContent=text
    return e
  }
  const root=svg('svg',{viewBox:'0 0 1240 142',role:'img','aria-label':'Прямые связи и ручная привязка'})
  const label=(x,y,t,fill='#143b44',size=14)=>root.append(svg('text',{x,y,fill,'font-size':size,'font-family':'monospace','text-anchor':'middle'},t))
  const ids=[...new Set(g.edges.flatMap(e=>[e.src,e.dst]))]
  const pos=i=>125+ids.indexOf(i)*247
  for(const edge of g.edges){
    const a=pos(edge.src),b=pos(edge.dst),manual=edge.kind==='MANUAL'
    const stroke=manual?'#99500a':'#007764'
    root.append(svg('path',{d:'M'+(a+106)+' 70 H'+(b-106),stroke,'stroke-width':2,'stroke-dasharray':manual?'5 3':'none'}))
    label(b-111,75,'›',stroke,18)
    label((a+b)/2,25,manual?edge.site.callee+' · '+edge.site.site_id:'прямая связь',stroke)
    if(manual)label((a+b)/2,127,'ручная гипотеза',stroke)
  }
  for(const i of ids){
    const n=g.nodes.find(x=>x.id===i)
    root.append(svg('rect',{x:pos(i)-106,y:45,width:212,height:52,rx:9,fill:'#e5f2ee'}))
    label(pos(i),66,n.name)
    label(pos(i),85,n.file.split('/').pop()+':'+n.line,'#53696a',12)
  }
  $('drawing').replaceChildren(root)
  $('gap').textContent=g.edges.filter(e=>e.condition).map(e=>e.condition).join(' · ')+' · '+g.rule+'. '+g.gap
  $('graph').textContent=json(g)
  $('revision').textContent=g.revision
}
async function saved(){
  return checked('view.save',{history:h.map(x=>x.req),cursor})
}
async function restore(file){
  const text=await file.text()
  const {view,selectors}=text.trimStart().startsWith('<')?
      {view:JSON.parse(new DOMParser().parseFromString(text,'image/svg+xml').querySelector('metadata').textContent)}:JSON.parse(text)
  const restored=await checked('view.open',view)
  const next=[]
  for(const [i,req] of restored.history.entries()){
    const c=selectors?.[i]||null
    if(c && json(await checked('demo.observe',c))!==json(req.projection))throw Error('Сценарий изменён')
    next.push({req,c})
  }
  ++serial
  h=next
  cursor=restored.cursor
  render(restored.result)
}
async function start(){
  [cat,menu]=await Promise.all([checked('catalog'),checked('demo.menu')])
  options($('scene'),{...menu.scenes,custom:'Свой вход JSON'})
  options($('question'),cat.questions)
  options($('metric'),cat.metrics)
  for(const [k,s] of Object.entries(menu.logs))pair($('sources'),s,'log'+k,menu.modes,(v,c)=>{c.coverage[k]=v;if(k===menu.masked_log && v==='full')c.omit_receipt=false})
  menu.rows.forEach((id,i)=>pair($('rows'),'Метка '+id,'row'+i,menu.reveals,(v,c)=>c.reveal[i]=v))
  for(const k of ['show_end','omit_receipt','verdicts'])$(k).onchange=()=>change(c=>c[k]=$(k).checked)
  $('scope').append(...cat.assumptions.map(x=>el('p',x)))
  $('scene').onchange=()=>{
    const scene=$('scene').value
    if(scene==='custom'){
      $('editor').open=true
      $('raw').focus()
      return
    }
    const c=structuredClone(menu.initial)
    c.scene=scene
    c.point=scene===menu.stream_scene?menu.stream_point:current().req.projection.point
    c.omit_receipt=scene===menu.masked
    return push(c,current().req.question)
  }
  $('apply').onclick=async()=>push(null,current().req.question,JSON.parse($('raw').value))
  $('question').onchange=()=>ask({name:$('question').value})
  $('focus').onchange=()=>ask({id:Number($('focus').value)})
  $('metric').onchange=()=>ask({metric:$('metric').value})
  $('back').onclick=()=>move(cursor-1)
  $('forward').onclick=()=>move(cursor+1)
  $('save').onclick=async()=>download('research.json',json({view:await saved(),selectors:h.map(x=>x.c)}))
  $('load').onclick=()=>$('file').click()
  $('file').onchange=()=>{const f=$('file').files[0];$('file').value='';if(f)return restore(f)}
  $('export').onclick=()=>download('answer.json',json(result))
  $('svg').onclick=async()=>{
    const svg=$('drawing').firstChild.cloneNode(true)
    const md=document.createElementNS(svg.namespaceURI,'metadata')
    md.textContent=json(await saved())
    svg.prepend(md)
    download('research.svg',new XMLSerializer().serializeToString(svg),'image/svg+xml')
  }
  $('truth').onclick=async()=>{
    const {c}=current()
    const sim=await checked('demo.reveal',c)
    if(current().c!==c)return
    $('actual').hidden=!$('actual').hidden
    $('truth').textContent=$('actual').hidden?'Открыть историю симуляции':'Скрыть историю'
    $('actual').replaceChildren(el('p','Отдельное раскрытие. В прогноз не передано.'),el('pre',json(sim)))
  }
  $('version').textContent=cat.version.rule+' · '+cat.version.engine.slice(0,12)
  $('omitlabel').textContent=menu.omit_label
  await push(menu.initial,{name:menu.default_question})
}
start().catch(report)
