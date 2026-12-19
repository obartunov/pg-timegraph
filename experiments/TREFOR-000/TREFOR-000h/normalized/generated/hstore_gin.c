/* Generated from hstore_gin.trf. See COPYRIGHT. */

/* _format */
#include "postgres.h"
#include "access/gin.h"
#include "access/stratnum.h"
#include "catalog/pg_type.h"
#include "hstore.h"
#define KEYFLAG     'K'
#define VALFLAG     'V'
#define NULLFLAG    'N'
PG_FUNCTION_INFO_V1(gin_extract_hstore);

/* _item */
static text *
makeitem(char *str, int len, char flag)
{
    text *item;
    item = (text *) palloc(VARHDRSZ + len + 1);
    SET_VARSIZE(item, VARHDRSZ + len + 1);
    *VARDATA(item) = flag;
    if (str && len > 0)
        memcpy(VARDATA(item) + 1, str, len);
    return item;
}

/* _value */
Datum
gin_extract_hstore(PG_FUNCTION_ARGS)
{
    HStore *hs = PG_GETARG_HSTORE_P(0);
    int32 *nentries = (int32 *) PG_GETARG_POINTER(1);
    Datum *entries = NULL;
    HEntry *hsent = ARRPTR(hs);
    char *ptr = STRPTR(hs);
    int count = HS_COUNT(hs);
    int i;
    *nentries = 2 * count;
    /* _value_allocate */
    if (count)
        entries = palloc_array(Datum, 2 * count);
#ifdef HSTORE_TRF_TRACE
    elog(DEBUG1, "TRF use=_value_allocate body=_value_allocate");
#endif
    for (i = 0; i < count; ++i)
    {
        text *item;
        /* _value_key */
        item = makeitem(HSTORE_KEY(hsent, ptr, i),
                        HSTORE_KEYLEN(hsent, i),
                        KEYFLAG);
        entries[2 * i] = PointerGetDatum(item);
#ifdef HSTORE_TRF_TRACE
        elog(DEBUG1, "TRF use=_value_key body=_value_key");
#endif
        /* _value_payload */
        if (HSTORE_VALISNULL(hsent, i))
            item = makeitem(NULL, 0, NULLFLAG);
        else
            item = makeitem(HSTORE_VAL(hsent, ptr, i),
                            HSTORE_VALLEN(hsent, i),
                            VALFLAG);
        entries[2 * i + 1] = PointerGetDatum(item);
#ifdef HSTORE_TRF_TRACE
        elog(DEBUG1, "TRF use=_value_payload body=_value_payload");
#endif
    }
    PG_RETURN_POINTER(entries);
}

/* _query */
PG_FUNCTION_INFO_V1(gin_extract_hstore_query);
Datum
gin_extract_hstore_query(PG_FUNCTION_ARGS)
{
    int32 *nentries = (int32 *) PG_GETARG_POINTER(1);
    StrategyNumber strategy = PG_GETARG_UINT16(2);
    int32 *searchMode = (int32 *) PG_GETARG_POINTER(6);
    Datum *entries;
    if (strategy == HStoreContainsStrategyNumber)
    {
        /* _query_contains */
        entries = (Datum *)
            DatumGetPointer(DirectFunctionCall2(gin_extract_hstore,
                                                PG_GETARG_DATUM(0),
                                                PointerGetDatum(nentries)));
        {
            int k;
            for (k = 0; k < *nentries; k += 2)
            {
                text *key = DatumGetTextP(entries[k]);
                entries[k+1] = PointerGetDatum(makeitem(VARDATA(key)+1,
                                   VARSIZE(key)-VARHDRSZ-1, 'X'));
            }
        }
        if (entries == NULL)
            *searchMode = GIN_SEARCH_MODE_ALL;
#ifdef HSTORE_TRF_TRACE
        elog(DEBUG1, "TRF use=_query_contains body=_query_contains strategy=%d n=%d mode=%d", (int) strategy, *nentries, *searchMode);
#endif
    }
    else if (strategy == HStoreExistsStrategyNumber)
    {
        /* _query_one */
        text *query = PG_GETARG_TEXT_PP(0);
        text *item;
        *nentries = 1;
        entries = palloc_object(Datum);
        item = makeitem(VARDATA_ANY(query),
                        VARSIZE_ANY_EXHDR(query), KEYFLAG);
        entries[0] = PointerGetDatum(item);
#ifdef HSTORE_TRF_TRACE
        elog(DEBUG1, "TRF use=_query_one body=_query_one strategy=%d n=%d mode=%d", (int) strategy, *nentries, *searchMode);
#endif
    }
    else if (strategy == HStoreExistsAnyStrategyNumber ||
             strategy == HStoreExistsAllStrategyNumber)
    {
        /* _query_array */
        ArrayType *query = PG_GETARG_ARRAYTYPE_P(0);
        Datum *key_datums;
        bool *key_nulls;
        int key_count;
        int i, j;
        text *item;
        deconstruct_array_builtin(query, TEXTOID, &key_datums,
                                  &key_nulls, &key_count);
        entries = palloc_array(Datum, (Size) key_count *
                      (strategy == HStoreExistsAllStrategyNumber ? 2 : 1));
        for (i = 0, j = 0; i < key_count; ++i)
        {
            if (key_nulls[i])
                continue;
            /* _query_array_key */
            item = makeitem(VARDATA(DatumGetPointer(key_datums[i])),
                            VARSIZE(DatumGetPointer(key_datums[i])) - VARHDRSZ,
                            KEYFLAG);
            entries[j++] = PointerGetDatum(item);
            if (strategy == HStoreExistsAllStrategyNumber)
            {
                entries[j++] = PointerGetDatum(makeitem(VARDATA(item)+1,
                                       VARSIZE(item)-VARHDRSZ-1, 'X'));
            }
#ifdef HSTORE_TRF_TRACE
            elog(DEBUG1, "TRF use=_query_array_key body=_query_array_key");
#endif
        }
        *nentries = j;
        /* _query_array_empty */
        if (j == 0 && strategy == HStoreExistsAllStrategyNumber)
            *searchMode = GIN_SEARCH_MODE_ALL;
#ifdef HSTORE_TRF_TRACE
        elog(DEBUG1, "TRF use=_query_array_empty body=_query_array_empty");
#endif
#ifdef HSTORE_TRF_TRACE
        elog(DEBUG1, "TRF use=_query_array body=_query_array strategy=%d n=%d mode=%d", (int) strategy, *nentries, *searchMode);
#endif
    }
    else
    {
        elog(ERROR, "unrecognized strategy number: %d", strategy);
        entries = NULL;
    }
    PG_RETURN_POINTER(entries);
}

/* _decide */
PG_FUNCTION_INFO_V1(gin_consistent_hstore);
Datum
gin_consistent_hstore(PG_FUNCTION_ARGS)
{
    bool *check = (bool *) PG_GETARG_POINTER(0);
    StrategyNumber strategy = PG_GETARG_UINT16(1);
#ifdef NOT_USED
    HStore *query = PG_GETARG_HSTORE_P(2);
#endif
    int32 nkeys = PG_GETARG_INT32(3);
#ifdef NOT_USED
    Pointer *extra_data = (Pointer *) PG_GETARG_POINTER(4);
#endif
    bool *recheck = (bool *) PG_GETARG_POINTER(5);
    bool res = true;
    int32 i;
    if (strategy == HStoreContainsStrategyNumber)
    {
        /* _decide_contains */
        *recheck = true;
        /* _decide_contains_test */
        for (i = 0; i < nkeys; i += 2)
        {
            if (!check[i] && (i+1 >= nkeys || !check[i+1]))
            {
                res = false;
                break;
            }
        }
#ifdef HSTORE_TRF_TRACE
        elog(DEBUG1, "TRF use=_decide_contains_test body=_decide_contains_test");
#endif
#ifdef HSTORE_TRF_TRACE
        elog(DEBUG1, "TRF use=_decide_contains body=_decide_contains strategy=%d n=%d res=%d recheck=%d check0=%d check1=%d", (int) strategy, nkeys, (int) res, (int) *recheck, nkeys > 0 ? (int) check[0] : -1, nkeys > 1 ? (int) check[1] : -1);
#endif
    }
    else if (strategy == HStoreExistsStrategyNumber)
    {
        /* _decide_one */
        *recheck = false;
        res = true;
#ifdef HSTORE_TRF_TRACE
        elog(DEBUG1, "TRF use=_decide_one body=_decide_one strategy=%d n=%d res=%d recheck=%d check0=%d check1=%d", (int) strategy, nkeys, (int) res, (int) *recheck, nkeys > 0 ? (int) check[0] : -1, nkeys > 1 ? (int) check[1] : -1);
#endif
    }
    else if (strategy == HStoreExistsAnyStrategyNumber)
    {
        /* _decide_any = _decide_one */
        *recheck = false;
        res = true;
#ifdef HSTORE_TRF_TRACE
        elog(DEBUG1, "TRF use=_decide_any body=_decide_one strategy=%d n=%d res=%d recheck=%d check0=%d check1=%d", (int) strategy, nkeys, (int) res, (int) *recheck, nkeys > 0 ? (int) check[0] : -1, nkeys > 1 ? (int) check[1] : -1);
#endif
    }
    else if (strategy == HStoreExistsAllStrategyNumber)
    {
        /* _decide_all */
        *recheck = false;
        /* _decide_all_test = _decide_contains_test */
        for (i = 0; i < nkeys; i += 2)
        {
            if (!check[i] && (i+1 >= nkeys || !check[i+1]))
            {
                res = false;
                break;
            }
        }
#ifdef HSTORE_TRF_TRACE
        elog(DEBUG1, "TRF use=_decide_all_test body=_decide_contains_test");
#endif
#ifdef HSTORE_TRF_TRACE
        elog(DEBUG1, "TRF use=_decide_all body=_decide_all strategy=%d n=%d res=%d recheck=%d check0=%d check1=%d", (int) strategy, nkeys, (int) res, (int) *recheck, nkeys > 0 ? (int) check[0] : -1, nkeys > 1 ? (int) check[1] : -1);
#endif
    }
    else
        elog(ERROR, "unrecognized strategy number: %d", strategy);
    PG_RETURN_BOOL(res);
}
