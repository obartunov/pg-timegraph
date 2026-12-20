'use strict'
const $=id=>document.getElementById(id)
const json=x=>JSON.stringify(x,null,2)
const canonical=x=>JSON.stringify(x,(_,v)=>v && typeof v==='object' && !Array.isArray(v)
  ?Object.fromEntries(Object.keys(v).sort().map(k=>[k,v[k]])):v)
const el=(tag,text,cls='')=>{
  const e=document.createElement(tag)
  if(text!==undefined)e.textContent=text
  e.className=cls
  return e
}
const options=(id,map,value)=>{
  $(id).replaceChildren(...Object.entries(map).map(([k,v])=>new Option(v,k)))
  $(id).value=value
}
const call=async(op,args)=>{
  const response=await fetch('/api',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({op,args})})
  if(!response.ok)throw Error(response.statusText)
  const data=await response.json()
  if(['MALFORMED','UNAVAILABLE'].includes(data.status))throw Error(data.status+' · '+data.reason)
  return data
}
const download=(name,s,type='application/json')=>{
  const url=URL.createObjectURL(new Blob([s],{type}))
  const a=el('a')
  a.href=url
  a.download=name
  a.click()
  setTimeout(()=>URL.revokeObjectURL(url),2000)
}
let cat,menu,h=[],cursor=-1,serial=0,result
const now=()=>h[cursor]
const value=r=>(r.conditional?'условно ':'')+(Object.hasOwn(r,'answer')?String(r.answer):r.status)
const cols=a=>a.map(k=>cat.measures[k]).join(' + ')
const error=e=>{$('error').hidden=false;$('error').textContent=e.message}
window.addEventListener('unhandledrejection',e=>error(e.reason))

async function push(s,q,p){
  const n=++serial
  const req={slice:p||await call('observe',s),question:q}
  try{
    const r=await call('project',req)
    if(n!==serial)return
    h=h.slice(0,cursor+1)
    h.push({s,req})
    if(h.length>80)h.shift()
    cursor=h.length-1
    render(r)
  }catch(e){
    if(n===serial&&result){
      const raw=$('raw').value
      render(result)
      $('raw').value=raw
    }
    error(e)
  }
}
async function go(i){
  const n=++serial
  const r=await call('project',h[i].req)
  if(n===serial){cursor=i;render(r)}
}
const ask=q=>push(now().s,q,now().req.slice)
function change(fn){
  const s=structuredClone(now().s)
  fn(s)
  return push(s,now().req.question)
}
function scene(k){return push(structuredClone(menu.initial[k]),menu.first[k])}
async function saved(){
  const data=await call('view.save',{history:h.map(x=>x.req),cursor})
  return {saved:data,selectors:h.map(x=>x.s)}
}
async function restore({saved,selectors}){
  const n=++serial
  const data=await call('view.open',saved)
  const next=[]
  for(const [i,req] of data.history.entries()){
    const s=selectors[i]
    if(s&&canonical(await call('observe',s))!==canonical(req.slice))throw Error('Селектор расходится с запросом')
    next.push({s,req})
  }
  if(n!==serial)return
  h=next
  cursor=data.cursor
  render(data.result)
}
function render(r){
  result=r
  const {s,req}=now()
  const p=req.slice
  const k=p.case
  const route=k===menu.revision
  const q=req.question
  $('error').hidden=true
  $('counter').textContent=(cursor+1)+' / '+h.length
  $('prev').disabled=cursor===0
  $('next').disabled=cursor===h.length-1
  options('case',cat.cases,k)
  options('knowledge',route?Object.fromEntries(Object.entries(cat.knowledge).map(([a,b])=>[a,b.title])):{fixed:'Фиксированная область'},p.knowledge)
  $('knowledge').disabled=!route
  $('selector').hidden=!s
  $('scope').textContent=cat.domains[k]+' '+r.basis.coverage
  $('raw').value=json(p)
  if(s){
    options('variant',menu.variants[k],s.n)
    options('level',{...Object.fromEntries(Object.entries(cat.levels).map(([name,[label]])=>[name,label])),custom:'Свой набор'},
      s.level||Object.keys(cat.levels).find(x=>json(cat.levels[x][1].filter(a=>cat.available[k].includes(a)))===json(s.columns))||'custom')
    $('columns').replaceChildren(...cat.available[k].map(a=>{
      const row=el('label',undefined,'tick')
      const box=el('input')
      box.type='checkbox'
      box.id='col-'+a
      box.checked=s.columns.includes(a)
      box.onchange=()=>change(z=>{
        z.level='custom'
        z.columns=cat.available[k].filter(key=>$('col-'+key).checked)
      })
      row.append(box,cat.measures[a])
      return row
    }))
  }
  options('question',Object.fromEntries(cat.by_case[k].map(a=>[a,cat.questions[a][0]])),q)
  $('answer').className=r.status==='UNKNOWN'?'unknown':''
  $('answer').replaceChildren(el('b',r.status+' · совместимых историй '+r.basis.compatible+' из '+r.basis.worlds),
    el('strong',(r.conditional_on?'Условно · ':'')+(r.alternatives?r.alternatives.join(' / '):value(r))),
    el('div',r.conditional_on||r.reason||'Единственный ответ в данном срезе'))
  $('why').textContent=r.basis.rule+(r.without_assumption?' Без подтверждения охвата ответ UNKNOWN.':'')
  const ref=r.refinement
  $('need').replaceChildren()
  if(ref.cost){
    $('need').append(el('h3','Уточнить · минимальная цена '+ref.cost),
      ...ref.minimum_sets.map(a=>el('span',cols(a),'chip')))
  }else{
    $('need').append(el('h3','Достаточные основания'),
      ...r.support.map(a=>el('span',cols(a)||'События и условия области','chip')))
  }
  $('need').append(el('p',r.determinacy.determines?'Во всех классах проекции ответ однозначен.':
    'Неоднородных классов проекции · '+r.determinacy.mixed+' из '+r.determinacy.classes))
  $('pair').hidden=!r.witnesses
  $('worlds').replaceChildren(...(r.witnesses||[]).map(w=>el('pre',json(w))))
  $('report').textContent=json(r)
  $('duties').replaceChildren(...r.obligations.map(d=>{
    const item=el('div',undefined,'duty')
    const b=el('button',cat.questions[d.question][0])
    b.onclick=()=>ask(d.question)
    b.append(el('b',(d.conditional?'Условно · ':'')+d.before_deadline+' → '+d.at_deadline,
      d.at_deadline==='VIOLATED'?'violation':d.at_deadline==='UNKNOWN'?'warn':''))
    const detail=el('details')
    detail.append(el('summary',d.deadline),...[d.object,d.owner,d.trigger,d.condition,d.scope,d.release].map(a=>el('p',a)))
    item.append(b,detail)
    return item
  }))
  $('overview').replaceChildren(...Object.entries(r.overview).map(([name,v])=>{
    const b=el('button',cat.questions[name][0])
    b.append(el('b',value(v)))
    b.onclick=()=>ask(name)
    return b
  }))
  $('reveal').hidden=!s
  $('reveal').textContent='Открыть историю симуляции'
  $('truth').hidden=true
  $('truth').replaceChildren()
  $('events').textContent=json(p)
  $('example').hidden=true
  $('table').replaceChildren()
  $('difference').hidden=true
  $('version').textContent=cat.version.rule+' · '+cat.version.engine.slice(0,12)+' · Без запуска PostgreSQL'
  draw(r.basis.diagram)
  const kg=r.basis.pgkg
  drawCode(kg)
  $('note').textContent=kg.note
  $('code').textContent=json({pgkg:kg,knowledge:r.basis.knowledge})
  if(route)difference(p)
}
function svg(tag,attrs={},text){
  const x=document.createElementNS('http://www.w3.org/2000/svg',tag)
  for(const [k,v] of Object.entries(attrs))x.setAttribute(k,v)
  if(text!==undefined)x.textContent=text
  return x
}
const label=(x,y,text,size=14,fill='#143b44')=>svg('text',{x,y,fill,'font-size':size,'font-family':'monospace','text-anchor':'middle'},text)
function draw(d){
  const n=d.nodes.length
  const width=Math.max(500,n*79)
  const root=svg('svg',{viewBox:'0 0 '+width+' 124',role:'img','aria-label':'Наблюдаемые события'})
  const pos=i=>(i+.5)*width/n
  d.nodes.forEach(([id,kind],i)=>{
    const x=pos(i)
    root.append(svg('rect',{x:x-38,y:48,width:76,height:60,rx:9,fill:'#e5f2ee'}),label(x,72,id,14),label(x,94,kind,12))
  })
  if(d.relation){
    const [a,b]=d.relation.map(id=>pos(d.nodes.findIndex(row=>row[0]===id)))
    root.append(svg('path',{d:'M'+a+' 48 V23 H'+b+' V45',fill:'none',stroke:'#0b7466','stroke-width':2}),
      svg('path',{d:'M'+(b-6)+' 38 l6 10 6 -10',fill:'#0b7466'}),label((a+b)/2,15,'раньше',13))
  }
  $('strip').replaceChildren(root)
  $('legend').textContent=d.legend
  $('facts').replaceChildren(...d.structure.map(([path,kind])=>el('p',path+' · '+kind)),
    ...d.facts.map(v=>{
      const row=el('div',undefined,'line')
      row.append(el('span',v.title),el('code',JSON.stringify(v.value)))
      return row
    }))
}
function drawCode(g){
  const root=svg('svg',{viewBox:'0 0 1240 124',role:'img','aria-label':'Выбранный фрагмент PGKG'})
  g.nodes.forEach((v,i)=>{
    const x=124+i*248
    root.append(svg('rect',{x:x-106,y:40,width:212,height:56,rx:8,fill:'#e7f2ef'}),
      label(x,63,v.name,14),label(x,84,v.path.split('/').pop()+':'+v.line,12))
    if(i){
      const edge=g.edges[i-1]
      const color=edge.type==='DIRECT'?'#08705d':'#934418'
      root.append(label(x-124,24,edge.type,13,color),label(x-124,76,edge.type==='DIRECT'?'→':'?',25,color))
    }
  })
  $('graph').replaceChildren(root)
}
async function difference(p){
  const dest=menu.comparisons[p.knowledge]
  if(!dest)return
  const v=await call('compare',{slice:p,to:dest})
  if(p!==now().req.slice)return
  const box=$('difference')
  box.hidden=false
  box.replaceChildren(el('h2',v.before.title+' → '+v.after.title),el('p',v.interpretation),
    el('p','Проекция '+v.log.slice(0,12)+' · '+v.delta.join(' · ')))
  for(const [name,row] of Object.entries(v.questions)){
    box.append(el('p',cat.questions[name][0]+' '+value(row.old)+' → '+value(row.new)+' · '+
      (row.recheck.length?'пересчитать':row.proof_recheck.length?'обновить основания':'сохранить')))
  }
  const details=el('details')
  details.append(el('summary','Сверка с полным пересчётом'),el('pre',json(v)))
  box.append(details)
}
async function matrix(){
  const p=now().req.slice
  const data=await call('matrix',p)
  if(p!==now().req.slice)return
  const t=el('table')
  const header=el('tr')
  header.append(el('th','Вопрос'),...data.rows.map(x=>el('th',cat.levels[x.level][0])))
  t.append(header)
  for(const q of cat.by_case[p.case]){
    const row=el('tr')
    row.append(el('th',cat.questions[q][0]))
    for(const level of data.rows){
      const a=level.results[q]
      const td=el('td')
      const b=el('button',a.determines?'ДА':'НЕТ',a.determines?'ok':'uncertain')
      b.onclick=()=>{
        $('example').hidden=false
        $('example').open=true
        $('example').querySelector('pre').textContent=json({question:q,facts:level.columns,proof:a,
          witnesses:a.pair?.map(i=>data.witnesses[i])})
      }
      td.append(b)
      row.append(td)
    }
    t.append(row)
  }
  $('table').replaceChildren(t)
}
async function start(){
  ;[cat,menu]=await Promise.all([call('catalog'),call('menu')])
  $('case').onchange=()=>scene($('case').value)
  $('level').onchange=()=>change(s=>{
    s.level=$('level').value
    if(s.level!=='custom')s.columns=cat.levels[s.level][1].filter(k=>cat.available[s.case].includes(k))
  })
  $('variant').onchange=()=>change(s=>s.n=Number($('variant').value))
  $('question').onchange=()=>ask($('question').value)
  $('knowledge').onchange=async()=>{
    const {s,req}=now()
    const p={...req.slice,knowledge:$('knowledge').value}
    const other=s?{...s,knowledge:p.knowledge}:null
    if(other && canonical(await call('observe',other))!==canonical(p)){
      other.n=1
      if(canonical(await call('observe',other))!==canonical(p))return push(null,req.question,p)
    }
    return push(other,req.question,p)
  }
  $('prev').onclick=()=>go(cursor-1)
  $('next').onclick=()=>go(cursor+1)
  $('apply').onclick=async()=>push(null,now().req.question,JSON.parse($('raw').value))
  $('save').onclick=async()=>download('experiment.json',json(await saved()))
  $('load').onclick=()=>$('file').click()
  $('file').onchange=async()=>{
    const f=$('file').files[0]
    $('file').value=''
    if(!f)return
    let txt=await f.text()
    if(txt.trimStart().startsWith('<'))txt=new DOMParser().parseFromString(txt,'image/svg+xml').querySelector('metadata').textContent
    return restore(JSON.parse(txt))
  }
  $('download').onclick=()=>download('answer.json',json(result))
  $('svg').onclick=async()=>{
    const picture=$('strip').firstChild.cloneNode(true)
    picture.prepend(svg('metadata',{},json(await saved())))
    download('events.svg',new XMLSerializer().serializeToString(picture),'image/svg+xml')
  }
  $('tour').onclick=async()=>restore(await call('tour'))
  $('matrix').onclick=matrix
  $('reveal').onclick=async()=>{
    const item=now()
    const r=await call('reveal',item.s)
    if(item!==now())return
    $('truth').hidden=!$('truth').hidden
    $('reveal').textContent=$('truth').hidden?'Открыть историю симуляции':'Скрыть историю'
    $('truth').replaceChildren(el('p','Отдельное раскрытие. В срез не добавлено.'),el('pre',json(r)))
  }
  await scene(Object.keys(cat.cases)[0])
}
start().catch(error)
