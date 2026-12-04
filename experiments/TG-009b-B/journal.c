/* Gate B: preserve the TG-008 compiler recorder, export from the server.
 * Scope: regular backend, single outer executor lifetime, no subtransactions
 * or parallel workers. Nested executor activity is explicitly disqualified.
 * Journal frames are not transactional; terminal records are separate.
 */
#include "postgres.h"
#include "fmgr.h"
#include "miscadmin.h"
#include "access/xact.h"
#include "executor/executor.h"
#include "port/pg_crc32c.h"
#include "utils/guc.h"
#include <fcntl.h>
#include <unistd.h>
#include <errno.h>
PG_MODULE_MAGIC;
#ifndef TG_JOURNAL_DIR
#error define isolated journal directory
#endif
extern int tg008_begin(int,int);
extern void tg008_end(void);
extern const void *tg008_header(void);
extern const void *tg008_events(void);
/* 1=start, 2=normal end, 3=abort/open, 4=commit, 5=abort, 6=prepare.
 * flags: 1=nested/ambiguous, 2=subtransaction, 4=recorder start failed.
 * Frame checksum includes all header bytes except the final checksum field. */
struct frame { uint64 magic, frame_no, pid, start, tx, stmt, kind, flags, bytes, crc; };
StaticAssertDecl(sizeof(struct frame)==80,"frame size");
static int fd=-1,mode=2,configured_mode=2,configured_cap=65536,cap=65536;
static bool broken,recording;
static QueryDesc *outer;
static uint64 seq,tx=1,stmt,flags;
static ExecutorStart_hook_type prev_start;
static ExecutorEnd_hook_type prev_end;
static bool append_bytes(const void *ptr,size_t n) {
    const char *p=ptr;
    while(n) { ssize_t w=write(fd,p,n); if(w<0 && errno==EINTR) continue; if(w<=0) return false; p+=w; n-=w; }
    return true;
}
static void emit(uint64 kind,bool data) {
    struct frame h={0}; const uint64 *rh=NULL; const void *ev=NULL; pg_crc32c crc;
    if(mode!=2||broken) return;
    h.magic=UINT64CONST(0x5447303039420001); h.frame_no=++seq;
    h.pid=MyProcPid; h.start=MyStartTimestamp; h.tx=tx; h.stmt=stmt; h.kind=kind; h.flags=flags;
    if(data) { rh=tg008_header(); ev=tg008_events(); h.bytes=56+rh[1]*32; }
    INIT_CRC32C(crc); COMP_CRC32C(crc,&h,offsetof(struct frame,crc));
    if(data) { COMP_CRC32C(crc,rh,56); if(rh[1]) COMP_CRC32C(crc,ev,rh[1]*32); }
    FIN_CRC32C(crc); h.crc=crc;
    if(!append_bytes(&h,sizeof(h)) || (data && (!append_bytes(rh,56)||!append_bytes(ev,rh[1]*32)))) {
        broken=true; close(fd); fd=-1; ereport(LOG,(errmsg("TG-009b/B journal write failed; incomplete evidence")));
    }
}
static void start(QueryDesc *q,int eflags) {
    if(outer) flags|=1;
    else {
        outer=q; ++stmt; flags=GetCurrentTransactionNestLevel()>1?2:0;
        recording=tg008_begin(cap,1)==0;
        if(!recording) flags|=4;
        emit(1,false);
    }
    if(prev_start) prev_start(q,eflags); else standard_ExecutorStart(q,eflags);
}
static void end(QueryDesc *q) {
    if(prev_end) prev_end(q); else standard_ExecutorEnd(q);
    if(q==outer) {
        if(recording) tg008_end();
        emit(2,recording); recording=false; outer=NULL; flags=0;
    }
}
static void subboundary(SubXactEvent x,SubTransactionId a,SubTransactionId b,void *arg) {
    if(outer) flags|=2;
    if(x==SUBXACT_EVENT_ABORT_SUB && outer) {
        if(recording) tg008_end();
        emit(3,recording); recording=false; outer=NULL; flags=0;
    }
}
static void boundary(XactEvent x,void *arg) {
    int save=errno;
    if(x!=XACT_EVENT_COMMIT&&x!=XACT_EVENT_ABORT&&x!=XACT_EVENT_PREPARE) return;
    if(outer) { if(recording) tg008_end(); emit(3,recording); recording=false; outer=NULL; }
    emit(x==XACT_EVENT_COMMIT?4:x==XACT_EVENT_ABORT?5:6,false);
    ++tx; stmt=0; flags=0; errno=save;
}
void _PG_init(void);
void _PG_init(void) {
    char path[MAXPGPATH]; int n;
    if(!AmRegularBackendProcess()) return;
    DefineCustomIntVariable("tg009bb.mode","Fixed at LOAD; 0=disabled, 1=memory, 2=journal",NULL,&configured_mode,2,0,2,PGC_USERSET,0,NULL,NULL,NULL);
    DefineCustomIntVariable("tg009bb.cap","Fixed recorder capacity",NULL,&configured_cap,65536,1,65536,PGC_USERSET,0,NULL,NULL,NULL);
    mode=configured_mode; cap=configured_cap;
    if(!mode) return;
    if(mode==2) {
        n=snprintf(path,sizeof(path),TG_JOURNAL_DIR "/%d-%lld.bin",MyProcPid,(long long)MyStartTimestamp);
        if(n<0||n>=sizeof(path)) ereport(ERROR,(errmsg("journal path too long")));
        fd=open(path,O_WRONLY|O_CREAT|O_EXCL|O_APPEND,0600);
        if(fd<0) ereport(ERROR,(errmsg("journal open failed: %m")));
    }
    prev_start=ExecutorStart_hook; ExecutorStart_hook=start;
    prev_end=ExecutorEnd_hook; ExecutorEnd_hook=end;
    RegisterXactCallback(boundary,NULL); RegisterSubXactCallback(subboundary,NULL);
}
