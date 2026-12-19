/* Generated from dict_xsyn.trf. See COPYRIGHT. */

/* %_module: */
#include "postgres.h"
#include <ctype.h>
#include "catalog/pg_collation_d.h"
#include "commands/defrem.h"
#include "tsearch/ts_locale.h"
#include "tsearch/ts_public.h"
#include "utils/formatting.h"
PG_MODULE_MAGIC_EXT(
                    .name = "dict_xsyn",
                    .version = PG_VERSION
);
typedef struct
{
    char       *key;
    char       *value;
} Syn;
typedef struct
{
    int         len;
    Syn        *syn;
    bool        matchorig;
    bool        keeporig;
    bool        matchsynonyms;
    bool        keepsynonyms;
} DictSyn;
PG_FUNCTION_INFO_V1(dxsyn_init);
PG_FUNCTION_INFO_V1(dxsyn_lexize);

/* %_scan: */
static char *
find_word(char *in, char **end)
{
    char       *start;
    *end = NULL;
#ifdef XSYN_TRACE
    elog(DEBUG1, "TREFOR + _scan_skip");
#endif
    while (*in && isspace((unsigned char) *in))
        in += pg_mblen_cstr(in);
#ifdef XSYN_TRACE
    elog(DEBUG1, "TREFOR - _scan_skip");
#endif
    if (!*in || *in == '#')
        return NULL;
#ifdef XSYN_TRACE
    elog(DEBUG1, "TREFOR + _scan_span");
#endif
    start = in;
    while (*in && !isspace((unsigned char) *in))
        in += pg_mblen_cstr(in);
    *end = in;
#ifdef XSYN_TRACE
    elog(DEBUG1, "TREFOR - _scan_span");
#endif
    return start;
}

/* %_order: */
static int
compare_syn(const void *a, const void *b)
{
    return strcmp(((const Syn *) a)->key, ((const Syn *) b)->key);
}

/* %_load: */
static void
read_dictionary(DictSyn *d, const char *filename)
{
    char       *real_filename =
        get_tsearch_config_filename(filename, "rules");
    tsearch_readline_state trst;
    char       *line;
    int         cur = 0;
#ifdef XSYN_TRACE
    elog(DEBUG1, "TREFOR + _load_open");
#endif
    if (!tsearch_readline_begin(&trst, real_filename))
        ereport(ERROR,
                (errcode(ERRCODE_CONFIG_FILE_ERROR),
                 errmsg("could not open synonym file \"%s\": %m",
                        real_filename)));
#ifdef XSYN_TRACE
    elog(DEBUG1, "TREFOR - _load_open");
#endif
    while ((line = tsearch_readline(&trst)) != NULL)
    {
        char       *value;
        char       *key;
        char       *pos;
        char       *end;
        if (*line == '\0')
            continue;
#ifdef XSYN_TRACE
        elog(DEBUG1, "TREFOR + _load_fold");
#endif
        value = str_tolower(line, strlen(line), DEFAULT_COLLATION_OID);
        pfree(line);
#ifdef XSYN_TRACE
        elog(DEBUG1, "TREFOR - _load_fold");
#endif
#ifdef XSYN_TRACE
        elog(DEBUG1, "TREFOR + _load_index");
#endif
        pos = value;
        while ((key = find_word(pos, &end)) != NULL)
        {
#ifdef XSYN_TRACE
            elog(DEBUG1, "TREFOR + _load_index_room");
#endif
            if (cur == d->len)
            {
                d->len = (d->len > 0) ? 2 * d->len : 16;
                if (d->syn)
                    d->syn = repalloc_array(d->syn, Syn, d->len);
                else
                    d->syn = palloc_array(Syn, d->len);
            }
#ifdef XSYN_TRACE
            elog(DEBUG1, "TREFOR - _load_index_room");
#endif
            if (pos != value || d->matchorig)
            {
#ifdef XSYN_TRACE
                elog(DEBUG1, "TREFOR + _load_index_store");
#endif
                d->syn[cur].key = pnstrdup(key, end - key);
                d->syn[cur].value = pstrdup(value);
                cur++;
#ifdef XSYN_TRACE
                elog(DEBUG1, "TREFOR - _load_index_store");
#endif
            }
            pos = end;
            if (!d->matchsynonyms)
                break;
        }
#ifdef XSYN_TRACE
        elog(DEBUG1, "TREFOR - _load_index");
#endif
        pfree(value);
    }
    tsearch_readline_end(&trst);
    d->len = cur;
#ifdef XSYN_TRACE
    elog(DEBUG1, "TREFOR + _load_seal");
#endif
    if (cur > 1)
        qsort(d->syn, d->len, sizeof(Syn), compare_syn);
#ifdef XSYN_TRACE
    elog(DEBUG1, "TREFOR - _load_seal");
#endif
    pfree(real_filename);
}

/* %_init: */
Datum
dxsyn_init(PG_FUNCTION_ARGS)
{
    List       *dictoptions = (List *) PG_GETARG_POINTER(0);
    DictSyn    *d;
    ListCell   *l;
    char       *filename = NULL;
#ifdef XSYN_TRACE
    elog(DEBUG1, "TREFOR + _init_defaults");
#endif
    d = palloc0_object(DictSyn);
    d->len = 0;
    d->syn = NULL;
    d->matchorig = true;
    d->keeporig = true;
    d->matchsynonyms = false;
    d->keepsynonyms = true;
#ifdef XSYN_TRACE
    elog(DEBUG1, "TREFOR - _init_defaults");
#endif
#ifdef XSYN_TRACE
    elog(DEBUG1, "TREFOR + _init_options");
#endif
    foreach(l, dictoptions)
    {
        DefElem    *defel = (DefElem *) lfirst(l);
        if (strcmp(defel->defname, "matchorig") == 0)
        {
            d->matchorig = defGetBoolean(defel);
        }
        else if (strcmp(defel->defname, "keeporig") == 0)
        {
            d->keeporig = defGetBoolean(defel);
        }
        else if (strcmp(defel->defname, "matchsynonyms") == 0)
        {
            d->matchsynonyms = defGetBoolean(defel);
        }
        else if (strcmp(defel->defname, "keepsynonyms") == 0)
        {
            d->keepsynonyms = defGetBoolean(defel);
        }
        else if (strcmp(defel->defname, "rules") == 0)
        {
            filename = defGetString(defel);
        }
        else
        {
            ereport(ERROR,
                    (errcode(ERRCODE_INVALID_PARAMETER_VALUE),
                     errmsg("unrecognized xsyn parameter: \"%s\"",
                            defel->defname)));
        }
    }
#ifdef XSYN_TRACE
    elog(DEBUG1, "TREFOR - _init_options");
#endif
#ifdef XSYN_TRACE
    elog(DEBUG1, "TREFOR + _init_build");
#endif
    if (filename)
        read_dictionary(d, filename);
#ifdef XSYN_TRACE
    elog(DEBUG1, "TREFOR - _init_build");
#endif
    PG_RETURN_POINTER(d);
}

/* %_lex: */
Datum
dxsyn_lexize(PG_FUNCTION_ARGS)
{
    DictSyn    *d = (DictSyn *) PG_GETARG_POINTER(0);
    char       *in = (char *) PG_GETARG_POINTER(1);
    int         length = PG_GETARG_INT32(2);
    Syn         word;
    Syn        *found;
    TSLexeme   *res = NULL;
    if (!length || d->len == 0)
        PG_RETURN_POINTER(NULL);
#ifdef XSYN_TRACE
    elog(DEBUG1, "TREFOR + _lex_lookup");
#endif
    word.key = str_tolower(in, length, DEFAULT_COLLATION_OID);
    word.value = NULL;
    found = (Syn *) bsearch(&word, d->syn, d->len,
                            sizeof(Syn), compare_syn);
    pfree(word.key);
#ifdef XSYN_TRACE
    elog(DEBUG1, "TREFOR - _lex_lookup");
#endif
    if (!found)
        PG_RETURN_POINTER(NULL);
#ifdef XSYN_TRACE
    elog(DEBUG1, "TREFOR + _lex_emit");
#endif
    {
        char       *value = found->value;
        char       *syn;
        char       *pos;
        char       *end;
        int         nsyns = 0;
        res = palloc_object(TSLexeme);
        pos = value;
        while ((syn = find_word(pos, &end)) != NULL)
        {
            res = repalloc_array(res, TSLexeme, nsyns + 2);
            if (pos != value || d->keeporig)
            {
#ifdef XSYN_TRACE
                elog(DEBUG1, "TREFOR + _lex_emit_append");
#endif
                res[nsyns].lexeme = pnstrdup(syn, end - syn);
                res[nsyns].nvariant = 0;
                res[nsyns].flags = 0;
                nsyns++;
#ifdef XSYN_TRACE
                elog(DEBUG1, "TREFOR - _lex_emit_append");
#endif
            }
            pos = end;
            if (!d->keepsynonyms)
                break;
        }
#ifdef XSYN_TRACE
        elog(DEBUG1, "TREFOR + _lex_emit_finish");
#endif
        res[nsyns].lexeme = NULL;
#ifdef XSYN_TRACE
        elog(DEBUG1, "TREFOR - _lex_emit_finish");
#endif
    }
#ifdef XSYN_TRACE
    elog(DEBUG1, "TREFOR - _lex_emit");
#endif
    PG_RETURN_POINTER(res);
}
