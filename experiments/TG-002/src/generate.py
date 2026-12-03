from pathlib import Path
p=Path('/tmp/pg-dev-kit/src/src/backend/utils/adt/numeric.c')
s=p.read_text(); start=s.index('Datum\nint4_sum(PG_FUNCTION_ARGS)\n'); end=s.index('\n}\n',start)+3
original=s[start:end]
Path('int4_sum.original.c').write_text(original)
head='''#include "postgres.h"
#include "fmgr.h"
#include "common/int.h"
#include "utils/builtins.h"
#include "recorder.h"
PG_FUNCTION_INFO_V1(tg_step);
Datum tg_step_body(PG_FUNCTION_ARGS) __attribute__((noinline));
'''
body=original.replace('int4_sum(PG_FUNCTION_ARGS)','tg_step_body(PG_FUNCTION_ARGS)',1)
tail='''\nDatum tg_step(PG_FUNCTION_ARGS)
{
    Datum result = tg_step_body(fcinfo);
    tg_record_transition(fcinfo, result);
    return result;
}
'''
Path('good.c').write_text(head+body+tail)
assert body.count('PG_RETURN_ARG(0);')==1
# One semantic change: NULL must leave the transition state unchanged.
Path('mutant.c').write_text(head+body.replace('PG_RETURN_ARG(0);','PG_RETURN_INT64(0);',1)+tail)
