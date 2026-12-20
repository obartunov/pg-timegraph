'use strict'
const $=id=>document.getElementById(id)
function el(tag,text){
  const n=document.createElement(tag)
  if(text!==undefined)n.textContent=text
  return n
}
const pretty=v=>JSON.stringify(v,null,2)
const word=h=>h||'ε'
const names=x=>x.length?x.join(' · '):'достаточно M0'
const show=v=>v===null?'∅':v===true?'да':v===false?'нет':Array.isArray(v)?v.join('·'):v
const base=b=>'A@'+b[0]+' = '+Number(b[1])+' · B@1 = 1 · rst = '+b.slice(2).map(Number).join('')
async function api(op,args){
  const res=await fetch('/api',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({op,args})})
  const v=await res.json()
  if(v.status==='MALFORMED')throw Error(v.reason)
  return v
}
let catalog, current, tick=0, pick=null
function selection(){
  return [...document.querySelectorAll('#questions input:checked')].map(e=>e.value).join('')
}
function request(){
  const val=id=>$(id).value.toUpperCase().replace(/\s/g,'')
  return {q:selection(),H:[val('a'),val('b')],U:val('u')}
}
function error(e){$('error').textContent=e.message}
function bar(n,total){
  const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg')
  for(const [w,color] of [[100,'#dbe6e4'],[n/total*100,'#0c846c']]){
    const rect=document.createElementNS(ns,'rect')
    rect.setAttribute('width',w+'%');rect.setAttribute('height','7');rect.setAttribute('rx','3')
    rect.setAttribute('fill',color);svg.append(rect)
  }
  return svg
}
function pairText(w){
  if(!w)return 'Эквивалентны при любом продолжении'
  const diff=Object.keys(w.answers[0]).filter(k=>pretty(w.answers[0][k])!==pretty(w.answers[1][k]))
  return 'Кратчайшее различие · '+w.U+' · '+diff.map(k=>'Q'+k+'  '+w.answers.map(v=>show(v[k])).join(' / ')).join(', ')
}
function columns(parent,values,tag='td'){
  const tr=el('tr')
  values.forEach(v=>{
    const cell=el(tag)
    if(v instanceof Node)cell.append(v)
    else cell.textContent=v
    tr.append(cell)
  })
  parent.append(tr)
  return tr
}
function describe(mem){
  if('code' in mem)return mem.code
  return [mem.checked===null?'':Number(mem.checked),...mem.roots.map(show),...mem.calls].join(' ')
}
function render(v){
  current=v; pick=null
  $('a').value=v.H[0]; $('b').value=v.H[1]; $('u').value=v.U
  $('case').value=catalog.cases.findIndex(c=>c.H.join('/')===v.H.join('/')&&c.U===v.U)
  for(const key of Object.keys(catalog.questions))$('q'+key).checked=v.q.includes(key)
  for(const id of ['peak','classes','bits','globalBits'])$(id).textContent=v.stats[id]??'без границы'
  $('selected').textContent=v.q?'Q'+v.q:'∅'
  $('memory').textContent=names(v.needs)
  $('drop').replaceChildren()
  for(const d of v.deletions){
    const button=el('button','− Q'+d.remove+'    →    '+d.classes+' классов    (−'+d.merged+')')
    button.append(bar(d.classes,v.stats.classes),el('small',names(d.needs)))
    button.dataset.drop=d.remove
    button.onclick=()=>load({...request(),q:d.remaining})
    $('drop').append(button)
  }
  $('base').textContent=base(v.M0)
  $('witness').textContent=pairText(v.shortest)
  $('answers').replaceChildren()
  for(const q of v.q)columns($('answers'),['Q'+q,...v.answers.map(x=>show(x[q]))])
  $('inspect').textContent=pretty({memory:v.memory,reference:v.reference,controls:v.relations})
  $('family').textContent=base(v.family.base)
  $('domain').textContent=v.family.domain
  $('head').replaceChildren(); $('rows').replaceChildren()
  columns($('head'),['H','Память',...catalog.probes],'th')
  for(const row of v.family.rows){
    const b=el('button',word(row.H))
    const tr=columns($('rows'),[b,describe(row.memory),...row.probes.map(a=>Object.values(a).map(show).join(' / '))])
    b.onclick=()=>{
      if(pick===null){pick=row.H;tr.className='chosen'}
      else load({q:v.q,H:[pick,row.H],U:v.U})
    }
  }
  $('results').hidden=false
  $('results').dataset.ready=v.q+':'+v.H.join('/')+':'+v.U
}
async function load(a,op='project'){
  const n=++tick
  $('error').textContent=''
  $('results').removeAttribute('data-ready')
  try{
    if(op==='project' && current && current.H.join('/')===a.H.join('/') &&
        a.q.length<current.q.length && [...a.q].every(i=>current.q.includes(i))){
      a={...a,from:current.cuts}
    }
    const v=await api(op,a)
    if(n===tick)render(v)
  }catch(e){if(n===tick)error(e)}
}
async function setup(){
  catalog=await api('catalog')
  for(const [key,name] of Object.entries(catalog.questions)){
    const label=el('label'),c=el('input')
    c.type='checkbox';c.value=key;c.id='q'+key
    c.onchange=()=>load(request())
    label.className='pick';label.append(c,el('b','Q'+key),el('span',name));$('questions').append(label)
  }
  $('events').textContent=Object.entries(catalog.events).map(([k,v])=>k+' — '+v).join(' · ')
  catalog.cases.forEach((v,i)=>$('case').add(new Option(v.label,i)))
  $('case').add(new Option('Своя пара',-1))
  $('case').onchange=()=>{
    const c=catalog.cases[$('case').value]
    if(c)load({q:selection(),H:c.H,U:c.U})
  }
  $('compare').onclick=()=>load(request())
  $('save').onclick=async()=>{
    try{
      const data=await api('view.save',request())
      const link=el('a')
      link.href=URL.createObjectURL(new Blob([pretty(data)],{type:'application/json'}))
      link.download='mw003a.json'; link.click(); setTimeout(()=>URL.revokeObjectURL(link.href),1000)
    }catch(e){error(e)}
  }
  $('open').onclick=()=>$('file').click()
  $('file').onchange=async()=>{
    try{await load(JSON.parse(await $('file').files[0].text()),'view.open')}
    catch(e){error(e)}
    $('file').value=''
  }
  await load({q:'123',H:catalog.cases[0].H,U:catalog.cases[0].U})
}
setup().catch(error)
