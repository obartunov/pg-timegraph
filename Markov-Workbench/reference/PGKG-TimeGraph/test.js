const fs=require('fs'),vm=require('vm'),s=fs.readFileSync('PGKG-TimeGraph.html','utf8'),t=[...s.matchAll(/<script[^>]*>([\s\S]*?)<\/script>/g)].map(i=>i[1]);
const el={data:{textContent:t[0]},app:{},nav:{}},F={};let context=vm.createContext({document:{getElementById:x=>el[x],addEventListener:(k,fn)=>F[k]=fn},console,fs,assert:require('node:assert')})
vm.runInContext(t.slice(1).join('\n')+`
assert(snapshot().B.missing.includes(11001));fs.writeFileSync('B02.svg',matrix());action('key');assert(!snapshot().B.missing.length);action('lost');action('flip');assert.equal(a,3);action('flip');action('filter');assert.equal(st[3].rows.filter(r=>r[2].length).length,132);action('filter');
for(q=0;q<318;q++){for(let i=0;i<7;i++){let r=extract(st[i]);assert.equal(r.result.length+r.removed,r.candidates)}assert(graph().includes('Обязательство'));matrix()}
q=316;for(b=0;b<7;b++){plans();observations(extract(st[a]),extract(st[b]))}
b=3;action('t');fs.writeFileSync('T03.svg',timeline());assert.equal(snapshot().site.split(':')[1],569);action('fourteen');assert.equal(snapshot().site.split(':')[1],1249);assert.equal(context().tid,'(0,1)');
for(let k of Object.keys(D.trace)){trace=k;for(pos=0;pos<tr().events.length;pos++){let v=t03();assert(!v.includes('undefined'));snapshot()}}
pos=0;action('b');action('lost');action('pg');let init=bookmark();fs.writeFileSync('PGKG.svg',picture());for(let i=0;i<vertices.length;i++){action('node'+i);assert(picture().includes(vertices[i]));let sel=snapshot().bookmark;action('t');restore(sel);assert.equal(center,vertices[i]);assert.equal(mode,'b')}restore(init);assert.throws(()=>restore({...init,commit:'other'}));assert.throws(()=>restore({...init,pos:123456}));assert.throws(()=>restore({...init,q:-1}));for(let file of ['B02.svg','PGKG.svg','T03.svg']){
 let original=fs.readFileSync(file,'utf8');
 let saved=JSON.parse(original.split('<metadata id="timegraph">')[1].split('</metadata>')[0].replaceAll('&quot;','"'));
 restore(saved);assert.equal(picture(),original);
 restore(JSON.parse(JSON.stringify(snapshot())).bookmark);assert.equal(picture(),original)
}
console.log('PASS restored three figures from metadata and JSON');console.log('PASS nodes',vertices.length);
console.log('PASS 318 queries x 7 stages, four trace sets, 133 events');`,context)
