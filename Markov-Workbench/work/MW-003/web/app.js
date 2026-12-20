'use strict'
const $ = id => document.getElementById(id)
const pretty = v => JSON.stringify(v, null, 2)
const show = x => x === true ? 'Да' : x === false ? 'Нет' : x === null ? 'Нет источника' :
  Array.isArray(x) ? x[0]+'@'+x[1]+' · '+x[2]+'#'+x[3] : x
let catalog, view, step = 0, ticket = 0
async function api(op,args) {
  const res = await fetch('/api',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({op,args})})
  const data = await res.json()
  if(data.status==='MALFORMED') throw Error(data.reason)
  return data
}
function error(e) { $('error').textContent = e.message }
function el(type,text,cls) {
  const n=document.createElement(type)
  if(text!==undefined)n.textContent=text
  if(cls)n.className=cls
  return n
}
function fields(a) {
  $('a').value=a.H[0]; $('b').value=a.H[1]; $('mode').value=a.mode
  $('question').value=a.question; $('k').value=a.k; $('u').value=a.U
  $('case').value=catalog.cases.findIndex(x=>x.H.join('/')===a.H.join('/') && x.U===a.U)
}
function req() {
  const val=id=>$(id).value.toUpperCase().replace(/\s/g,'')
  return {H:[val('a'),val('b')],U:val('u'),mode:$('mode').value,k:Number($('k').value),
    question:$('question').value}
}
async function run(a, cursor=0) {
  const n=++ticket
  $('error').textContent=''; $('result').hidden=true
  const r=await api('project',a)
  if(n!==ticket)return
  view=r; fields(a); render(cursor)
}
function choose(i) {
  const c=catalog.cases[i]
  if(c)run({H:c.H,U:c.U,mode:$('mode').value,k:Number($('k').value),question:c.question}).catch(error)
}
function diagram(s) {
  const ns='http://www.w3.org/2000/svg', svg=document.createElementNS(ns,'svg')
  svg.setAttribute('viewBox','0 0 400 124')
  svg.setAttribute('aria-label','Ячейка, значение, источник и последняя запись')
  function text(x,y,label,cls) {
    const n=document.createElementNS(ns,'text')
    n.setAttribute('x',x); n.setAttribute('y',y); n.setAttribute('class',cls||'')
    n.textContent=label; svg.append(n)
  }
  text(12,21,'Ячейка'); text(98,21,'Бит'); text(150,21,'Источник'); text(276,21,'Запись')
  ;['r','s','t'].forEach((p,i)=>{
    const rec=s.live?.[p],y=50+29*i
    text(12,y,rec?p+'#'+rec.write:p); text(98,y,Number(s[p]))
    text(150,y,rec?show(rec.root):'—')
    text(276,y,rec?.via?rec.via+(rec.parent?' ← '+rec.parent.join('#'):''):'—')
  })
  return svg
}
function panel(f,j) {
  const node=el('article'), s=f.worker[j].state
  node.append(el('h2','История '+(j?'II':'I')))
  const values=el('div',undefined,'vals')
  for(const [name,v] of [['Анализатор',f.predicted[j]],['Полный журнал',f.truth[j]]]) {
    const box=el('div')
    box.append(el('small',name),el('b',show(v),v==='UNKNOWN'?'warn':''))
    values.append(box)
  }
  node.append(values)
  if(s.history!==undefined) node.append(el('pre',s.history||'∅'))
  else {
    node.append(el('small','A@'+s.av+' = '+Number(s.A)+'   ·   B@'+s.bv+' = '+Number(s.B)))
    node.append(diagram(s))
    if('tail' in s)node.append(el('p','Окно · '+(s.tail||'∅')))
    if('lastX' in s)node.append(el('p','Последняя X · '+(s.lastX?'A@'+s.lastX:'—')))
    if('check' in s)node.append(el('p','Проверка · '+s.check+'   /   Использование · '+s.use))
  }
  if(s.out!==undefined && s.out!==null)node.append(el('p','Выдана A · '+show(s.out)))
  node.append(el('small',f.update[j]?'Состояние совпало с пересчётом':'Состояние расходится с пересчётом',f.update[j]?'':'warn'))
  const facts=f.judge[j], detail=el('details')
  detail.append(el('summary','Свидетельство проверяющего'),el('pre',pretty({path:facts.paths.r,
    origin:facts.answers.origin,duties:facts.duties,out:facts.facts.out})))
  node.append(detail)
  return node
}
function render(i) {
  step=i
  const f=view.frames[i], end=view.frames.length-1, a=view.request
  $('summary').textContent=view.witness?'Доказана недостаточность для этого продолжения':
    view.frames[0].same?'На этой паре расхождения в конце нет':'Снимки различимы уже на срезе'
  $('bytes').textContent=a.mode+'   ·   '+view.bytes.join(' / ')+' Б'
  $('forecast').textContent='Прогноз из исходных снимков после '+a.U+'   ·   I — '+
    show(view.frames[end].predicted[0])+'   /   II — '+show(view.frames[end].predicted[1])
  $('basis').textContent='Первое различие при пробном решении · '+(view.firstDifferentNow??'нет')+
    '   /   Разрыв замкнутости · '+(view.closureBreak??'нет')
  $('steps').replaceChildren()
  view.frames.forEach((g,k)=>{
    const b=el('button',k?k+' · '+g.event:'0 · Срез',k===i?'current':'')
    b.onclick=()=>render(k); $('steps').append(b)
  })
  $('recut').disabled=i===0 || i===end
  $('prev').disabled=i===0; $('next').disabled=i===end
  $('now').textContent=(i?catalog.events[f.event]:'Точка остановки')+'  ·  '+catalog.questions[a.question]
  $('same').textContent=f.same?'Состояния S равны':'Состояния S различаются'
  $('pair').replaceChildren(panel(f,0),panel(f,1))
  $('why').textContent=(view.shortest?'Кратчайшее различающее продолжение для этой пары · '+view.shortest.U+
    ' → '+view.shortest.answers.map(show).join(' / ')+'.':'Среди продолжений длиной до 3 различий для этой пары нет.')+
    ' UNKNOWN означает, что правило анализатора не установило ответ. Для доказательства недостаточности нужны равные снимки и разные ответы на одно продолжение.'
  $('capsules').textContent=pretty(view.cuts); $('raw').textContent=pretty(f)
  $('result').hidden=false
}
function download(name,v) {
  const link=el('a')
  link.download=name
  link.href=URL.createObjectURL(new Blob([pretty(v)],{type:'application/json'}))
  link.click(); setTimeout(()=>URL.revokeObjectURL(link.href),1000)
}
async function save() {
  const v=await api('view.save',{cursor:step,request:view.request})
  download('mw003.json',v)
}
async function openFile(file) {
  const v=JSON.parse(await file.text())
  const r=await api('view.open',v)
  ticket++; view=r; fields(view.request); render(v.cursor); $('error').textContent=''
}
async function setup() {
  catalog=await api('catalog')
  for(const [key,text] of Object.entries(catalog.events))$('legend').append(el('span',key+' · '+text,'chip'))
  for(const [id,items] of [['mode',catalog.modes],['question',catalog.questions]]) {
    for(const [key,name] of Object.entries(items))$(id).add(new Option((id==='mode'?key+' · ':'')+name,key))
  }
  catalog.cases.forEach((item,i)=>$('case').add(new Option(item.label,i)))
  $('case').add(new Option('Свой опыт',-1))
  $('mode').value='M2'; $('case').onchange=()=>choose($('case').value)
  $('cut').onclick=()=>run(req()).catch(error)
  for(const id of ['question','mode','k'])$(id).onchange=()=>run(req(),step).catch(error)
  for(const id of ['a','b','u'])$(id).oninput=()=>{ticket++;$('case').value=-1; $('result').hidden=true; step=0}
  $('packet').onclick=()=>download('cuts.json',view.cuts)
  $('recut').onclick=()=>{
    const a=view.request
    run({...a,H:a.H.map(h=>h+a.U.slice(0,step)),U:a.U.slice(step)}).catch(error)
  }
  $('prev').onclick=()=>render(step-1); $('next').onclick=()=>render(step+1)
  $('save').onclick=()=>{if(!$('result').hidden)save().catch(error)}; $('load').onclick=()=>$('file').click()
  $('file').onchange=()=>{const file=$('file').files[0]; if(file)openFile(file).catch(error); $('file').value=''}
  choose(0)
}
setup().catch(error)
