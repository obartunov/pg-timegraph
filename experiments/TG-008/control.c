#include "postgres.h"
#include "fmgr.h"
#include "varatt.h"
#include "utils/builtins.h"
#include <stdint.h>
PG_MODULE_MAGIC;
extern int tg008_begin(int, int);
extern void tg008_end(void);
extern const void *tg008_header(void);
extern const void *tg008_events(void);
PG_FUNCTION_INFO_V1(tg008_start);
PG_FUNCTION_INFO_V1(tg008_stop);
Datum tg008_start(PG_FUNCTION_ARGS)
{
    if (tg008_begin(PG_GETARG_INT32(0), PG_GETARG_INT32(1)))
        ereport(ERROR,(errmsg("invalid recorder state or parameters")));
    PG_RETURN_VOID();
}
Datum tg008_stop(PG_FUNCTION_ARGS)
{
    uint64_t h[7];
    Size len;
    bytea *out;
    tg008_end();
    memcpy(h,tg008_header(),sizeof(h));
    len=sizeof(h)+h[1]*32;
    out=(bytea *)palloc(VARHDRSZ+len);
    SET_VARSIZE(out,VARHDRSZ+len);
    memcpy(VARDATA(out),h,sizeof(h));
    memcpy(VARDATA(out)+sizeof(h),tg008_events(),h[1]*32);
    PG_RETURN_BYTEA_P(out);
}
