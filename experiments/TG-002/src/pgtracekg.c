/* Minimal, lab-only phase observer for the f03a0f8 20devel kit.
 * Uses normal PostgreSQL hooks; no SQL text, arguments, or pointer addresses.
 * Not a production extension; only completed spans are emitted.
 */
#include "postgres.h"
#include "fmgr.h"
#include "miscadmin.h"
#include "executor/executor.h"
#include "executor/instrument.h"
#include "optimizer/planner.h"
#include <time.h>
PG_MODULE_MAGIC;
static planner_hook_type prev_planner;
static ExecutorStart_hook_type prev_start;
static ExecutorRun_hook_type prev_run;
static ExecutorFinish_hook_type prev_finish;
static ExecutorEnd_hook_type prev_end;
static uint64 seqno, active;
static bool clock_ok = true;
typedef struct Span {
    uint64 id, parent;
    int64 qid, start_ns, cpu_ns;
    BufferUsage buf;
    WalUsage wal;
} Span;
static int64 now_ns(clockid_t clock_id) {
    struct timespec ts;
    if (clock_gettime(clock_id, &ts) != 0) { clock_ok = false; return 0; }
    return (int64)ts.tv_sec * INT64CONST(1000000000) + ts.tv_nsec;
}
static Span begin_span(int64 qid) {
    Span s;
    s.id = ++seqno; s.parent = active; s.qid = qid;
    s.buf = pgBufferUsage; s.wal = pgWalUsage;
    s.cpu_ns = now_ns(CLOCK_PROCESS_CPUTIME_ID);
    s.start_ns = now_ns(CLOCK_MONOTONIC);
    active = s.id;
    return s;
}
static void end_span(const Span *s, const char *phase, int64 rows) {
    int64 t = now_ns(CLOCK_MONOTONIC), c = now_ns(CLOCK_PROCESS_CPUTIME_ID);
    elog(LOG, "PGTRACEKG {\"span_id\":" UINT64_FORMAT ",\"parent_id\":" UINT64_FORMAT
         ",\"backend_pid\":%d,\"query_id\":" INT64_FORMAT ",\"phase\":\"%s\",\"start_ns\":" INT64_FORMAT
         ",\"end_ns\":" INT64_FORMAT ",\"cpu_ns\":" INT64_FORMAT ",\"clock_ok\":%s,\"rows\":" INT64_FORMAT
         ",\"shared_hits\":" INT64_FORMAT ",\"shared_reads\":" INT64_FORMAT
         ",\"shared_dirtied\":" INT64_FORMAT ",\"shared_written\":" INT64_FORMAT
         ",\"temp_reads\":" INT64_FORMAT ",\"temp_writes\":" INT64_FORMAT
         ",\"wal_records\":" INT64_FORMAT ",\"wal_fpi\":" INT64_FORMAT ",\"wal_bytes\":" UINT64_FORMAT "}",
         s->id,s->parent,MyProcPid,s->qid,phase,s->start_ns,t,c-s->cpu_ns,clock_ok?"true":"false",rows,
         pgBufferUsage.shared_blks_hit-s->buf.shared_blks_hit,
         pgBufferUsage.shared_blks_read-s->buf.shared_blks_read,
         pgBufferUsage.shared_blks_dirtied-s->buf.shared_blks_dirtied,
         pgBufferUsage.shared_blks_written-s->buf.shared_blks_written,
         pgBufferUsage.temp_blks_read-s->buf.temp_blks_read,
         pgBufferUsage.temp_blks_written-s->buf.temp_blks_written,
         pgWalUsage.wal_records-s->wal.wal_records,pgWalUsage.wal_fpi-s->wal.wal_fpi,
         pgWalUsage.wal_bytes-s->wal.wal_bytes);
}
static PlannedStmt *trace_planner(Query *q,const char *sql,int opts,ParamListInfo params,ExplainState *es) {
    Span s=begin_span(q->queryId);
    PlannedStmt *r=NULL;
    PG_TRY(); { r=prev_planner?prev_planner(q,sql,opts,params,es):standard_planner(q,sql,opts,params,es); }
    PG_FINALLY(); { active=s.parent; } PG_END_TRY();
    end_span(&s,"planner",-1); return r;
}
static void trace_start(QueryDesc *q,int flags) {
    Span s=begin_span(q->plannedstmt->queryId);
    PG_TRY(); { if(prev_start)prev_start(q,flags);else standard_ExecutorStart(q,flags); }
    PG_FINALLY(); { active=s.parent; } PG_END_TRY();
    end_span(&s,"executor_start",-1);
}
static void trace_run(QueryDesc *q,ScanDirection direction,uint64 count) {
    Span s=begin_span(q->plannedstmt->queryId);
    PG_TRY(); { if(prev_run)prev_run(q,direction,count);else standard_ExecutorRun(q,direction,count); }
    PG_FINALLY(); { active=s.parent; } PG_END_TRY();
    end_span(&s,"executor_run",q->estate?(int64)q->estate->es_processed:-1);
}
static void trace_finish(QueryDesc *q) {
    Span s=begin_span(q->plannedstmt->queryId);
    PG_TRY(); { if(prev_finish)prev_finish(q);else standard_ExecutorFinish(q); }
    PG_FINALLY(); { active=s.parent; } PG_END_TRY();
    end_span(&s,"executor_finish",-1);
}
static void trace_end(QueryDesc *q) {
    Span s=begin_span(q->plannedstmt->queryId);
    PG_TRY(); { if(prev_end)prev_end(q);else standard_ExecutorEnd(q); }
    PG_FINALLY(); { active=s.parent; } PG_END_TRY();
    end_span(&s,"executor_end",-1);
}
void _PG_init(void);
void _PG_init(void) {
    prev_planner=planner_hook;planner_hook=trace_planner;
    prev_start=ExecutorStart_hook;ExecutorStart_hook=trace_start;
    prev_run=ExecutorRun_hook;ExecutorRun_hook=trace_run;
    prev_finish=ExecutorFinish_hook;ExecutorFinish_hook=trace_finish;
    prev_end=ExecutorEnd_hook;ExecutorEnd_hook=trace_end;
}
