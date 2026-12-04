/* TG-009b gate A: local backend journal of executor-hook and xact observations.
 * Deliberately not a compiler recorder or statement/worker identity implementation. */
#include "postgres.h"
#include "fmgr.h"
#include "miscadmin.h"
#include "access/xact.h"
#include "executor/executor.h"
#include "utils/guc.h"
#include <fcntl.h>
#include <unistd.h>
#include <time.h>
#include <errno.h>
PG_MODULE_MAGIC;
#define CAP 16
#ifndef TG_JOURNAL_DIR
#error TG_JOURNAL_DIR must identify a private test directory
#endif
struct event { uint64 seq, ns; uint32 kind, reserved; };
struct frame { uint64 magic, start, tx, first, count, lost, clock_errors, terminal, pid, type; struct event e[CAP]; };
StaticAssertDecl(sizeof(struct event)==24,"event size");
StaticAssertDecl(offsetof(struct frame,e)==80,"header size");
static struct frame f;
static uint64 seq;
static int fd=-1;
static int configured_mode=2, mode;
static bool broken;
static ExecutorStart_hook_type prev_start;
static ExecutorRun_hook_type prev_run;
static ExecutorEnd_hook_type prev_end;
static uint64 stamp(void) { struct timespec t; if (clock_gettime(CLOCK_MONOTONIC,&t)) { f.clock_errors++; return 0; } return (uint64)t.tv_sec*UINT64CONST(1000000000)+t.tv_nsec; }
static void event(uint32 kind) { struct event *e; if (broken) return; ++seq; if (f.count==CAP) { f.lost++; return; } e=&f.e[f.count++]; e->seq=seq; e->ns=stamp(); e->kind=kind; e->reserved=0; }
static void start(QueryDesc *q,int flags) { event(1); if(prev_start) prev_start(q,flags); else standard_ExecutorStart(q,flags); event(2); }
static void run(QueryDesc *q,ScanDirection d,uint64 n) { event(3); if(prev_run) prev_run(q,d,n); else standard_ExecutorRun(q,d,n); event(4); }
static void end(QueryDesc *q) { event(5); if(prev_end) prev_end(q); else standard_ExecutorEnd(q); event(6); }
static void boundary(XactEvent x,void *arg) {
    const char *p; size_t left; int save=errno;
    if(x!=XACT_EVENT_COMMIT && x!=XACT_EVENT_ABORT && x!=XACT_EVENT_PREPARE) return;
    if(broken) return;
    f.terminal=(x==XACT_EVENT_COMMIT?1:x==XACT_EVENT_ABORT?2:3);
    p=(const char*)&f; left=offsetof(struct frame,e)+f.count*sizeof(struct event);
    while(mode==2 && left) { ssize_t n=write(fd,p,left); if(n<0 && errno==EINTR) continue; if(n<=0) {broken=true; break;} p+=n; left-=n; }
    if(broken) { /* Do not throw from commit/abort callback. The truncated/missing frame is not valid evidence. */
        close(fd); fd=-1; ereport(LOG,(errmsg("TG-009b journal write failed; recording disabled")));
    }
    f.tx++; f.first=seq+1; f.count=f.lost=f.clock_errors=0; errno=save;
}
void _PG_init(void);
void _PG_init(void) {
    char path[MAXPGPATH]; int n;
    if(!AmRegularBackendProcess()) return;
    DefineCustomIntVariable("tg009b.mode","TG-009b test mode fixed at LOAD",NULL,&configured_mode,2,0,2,PGC_USERSET,0,NULL,NULL,NULL);
    mode=configured_mode;
    if(mode==0) return;
    if(mode==2) {
    n=snprintf(path,sizeof(path),TG_JOURNAL_DIR "/%d-%lld.bin",MyProcPid,(long long)MyStartTimestamp);
    if(n<0||n>=sizeof(path)) ereport(ERROR,(errmsg("journal path too long")));
    fd=open(path,O_WRONLY|O_CREAT|O_EXCL|O_APPEND,0600);
    if(fd<0) ereport(ERROR,(errmsg("journal open failed: %m")));
    }
    f.magic=UINT64CONST(0x5447303039620001); f.start=MyStartTimestamp; f.pid=MyProcPid; f.type=MyBackendType; f.tx=1; f.first=1;
    prev_start=ExecutorStart_hook; ExecutorStart_hook=start;
    prev_run=ExecutorRun_hook; ExecutorRun_hook=run;
    prev_end=ExecutorEnd_hook; ExecutorEnd_hook=end;
    RegisterXactCallback(boundary,NULL);
}
