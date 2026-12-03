#include "postgres.h"
#include "fmgr.h"
#include "miscadmin.h"
#include "recorder.h"
#include <time.h>
#include <dlfcn.h>
PG_MODULE_MAGIC;
PG_FUNCTION_INFO_V1(tg_flush);
extern Datum tg_step(PG_FUNCTION_ARGS);
extern Datum tg_step_body(PG_FUNCTION_ARGS);
#define CAP 4096
static struct event {
    int64 ns; const char *kind; const char *fn;
    void *site; bool s_null,i_null,r_null; int64 state,input,result;
} events[CAP];
static unsigned n, dropped;
static struct event *record(const char *kind, const char *fn)
{
    struct timespec t;
    struct event *e;
    if (n==CAP) {dropped++;return NULL;}
    e=&events[n++]; memset(e,0,sizeof(*e));
    e->kind=kind; e->fn=fn;
    e->ns=clock_gettime(CLOCK_MONOTONIC,&t)==0?(int64)t.tv_sec*INT64CONST(1000000000)+t.tv_nsec:-1;
    return e;
}
static const char *name(void *fn) {
    if(fn==(void*)tg_step) return "tg_step";
    if(fn==(void*)tg_step_body) return "tg_step_body";
    return NULL;
}
void __cyg_profile_func_enter(void *fn, void *site);
void __cyg_profile_func_exit(void *fn, void *site);
void __cyg_profile_func_enter(void *fn, void *site) {
    const char *f=name(fn); struct event *e;
    if(f && (e=record("enter",f))) e->site=site;
}
void __cyg_profile_func_exit(void *fn, void *site) {
    const char *f=name(fn); struct event *e;
    if(f && (e=record("exit",f))) e->site=site;
}
void tg_record_transition(FunctionCallInfo fcinfo, Datum result) {
    struct event *e=record("transition","tg_step");
    if(!e)return;
    e->s_null=PG_ARGISNULL(0);e->i_null=PG_ARGISNULL(1);e->r_null=fcinfo->isnull;
    e->state=e->s_null?0:PG_GETARG_INT64(0);
    e->input=e->i_null?0:PG_GETARG_INT32(1);
    e->result=e->r_null?0:DatumGetInt64(result);
}
Datum tg_flush(PG_FUNCTION_ARGS) {
    for(unsigned j=0;j<n;j++) {
        struct event *e=&events[j];
        if(strcmp(e->kind,"transition")==0) {
            elog(LOG,"TG_EVENT {\"pid\":%d,\"seq\":%u,\"ns\":" INT64_FORMAT ",\"kind\":\"transition\",\"function\":\"%s\",\"state_null\":%s,\"state\":" INT64_FORMAT ",\"input_null\":%s,\"input\":" INT64_FORMAT ",\"result_null\":%s,\"result\":" INT64_FORMAT "}",MyProcPid,j+1,e->ns,e->fn,e->s_null?"true":"false",e->state,e->i_null?"true":"false",e->input,e->r_null?"true":"false",e->result);
        } else {
            Dl_info info; bool ok=e->site && dladdr(e->site,&info) && info.dli_fbase;
            uint64 offset=ok?(uint64)((uintptr_t)e->site-(uintptr_t)info.dli_fbase):0;
            const char *mod=ok?strrchr(info.dli_fname,'/'):NULL;
            const char *sym=ok && info.dli_sname?info.dli_sname:"unknown";
            elog(LOG,"TG_EVENT {\"pid\":%d,\"seq\":%u,\"ns\":" INT64_FORMAT ",\"kind\":\"%s\",\"function\":\"%s\",\"caller_module\":\"%s\",\"caller_symbol\":\"%s\",\"caller_return_offset\":" UINT64_FORMAT "}",MyProcPid,j+1,e->ns,e->kind,e->fn,ok?(mod?mod+1:info.dli_fname):"unknown",sym,offset);
        }
    }
    elog(LOG,"TG_CAPTURE {\"pid\":%d,\"events\":%u,\"dropped\":%u}",MyProcPid,n,dropped);
    n=dropped=0;
    PG_RETURN_VOID();
}
