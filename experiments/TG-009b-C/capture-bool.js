// Local dedicated PostgreSQL laboratory only. Capture only registered code symbols,
// no query parameters, arbitrary memory contents or network traffic.
const main = Process.mainModule;
const libc = Process.getModuleByName('libc.so.6');
const clock = new NativeFunction(libc.getExportByName('clock_gettime'), 'int', ['int','pointer']);
const ts = Memory.alloc(16);
function stamp() {
  if (clock(1, ts) !== 0) throw new Error('CLOCK_MONOTONIC failed');
  return [ts.readS64().toNumber(), ts.add(8).readS64().toNumber()];
}
let origin = stamp(), active = false, seq = 0, lost = 0, clockErrors = 0, rows = [];
let cap = 60000;
const handles = [];
function time() { const t=stamp(); return (t[0]-origin[0])*1000000000+t[1]-origin[1]; }
function retloc(a) {
  if (a.compare(main.base)>=0 && a.compare(main.base.add(main.size))<0) return ['postgres',a.sub(main.base).toString()];
  return ['other',null];
}
function add(kind, id, pair, ret, tid, outcome = null) {
  const n=++seq;
  if(rows.length>=cap) {lost++; return n;}
  try { rows.push([n,time(),kind,id,pair,ret,tid,outcome]); } catch(e) { clockErrors++; }
  return n;
}
rpc.exports = {
  setup(hooks) {
    const installed=[], failed=[];
    for (const h of hooks) {
      try {
        const address=main.base.add(ptr(h.offset));
        handles.push(Interceptor.attach(address, {
          onEnter(args) {
            this.capture=active;
            if(!this.capture)return;
            this.entry=add('enter',h.id,null,retloc(this.returnAddress),this.threadId);
          },
          onLeave(retval) {
            if(this.capture && active) {
              const booleanResult = h.name === 'HeapTupleSatisfiesMVCC' || h.name === 'XidInMVCCSnapshot' || h.name === 'TransactionIdDidCommit';
              add('exit',h.id,this.entry,null,this.threadId,booleanResult ? (retval.toInt32() & 0xff) : null);
            }
          }
        }));
        installed.push(h.id);
      } catch(e) { failed.push({id:h.id,error:String(e)}); }
    }
    return {installed,failed,base:main.base.toString(),size:main.size,path:main.path,pid:Process.id};
  },
  start(limit) { cap=limit; origin=stamp(); seq=0; lost=0; clockErrors=0; rows=[]; active=true; return origin; },
  stop() { active=false; return {origin,seq,lost,clock_errors:clockErrors,rows}; },
  cleanup() { active=false; for(const h of handles) h.detach(); }
};
